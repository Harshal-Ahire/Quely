"""Hosted model access. Swap providers by implementing LLMProvider."""
import logging
import math
import random
import threading
import time
from functools import lru_cache
from typing import Iterator, Protocol, TypeVar

from pydantic import BaseModel

from .. import config

log = logging.getLogger("quely.llm")
T = TypeVar("T", bound=BaseModel)

# All model calls share one small budget so parallel ingestion cannot flatten the free-tier quota.
_slots = threading.BoundedSemaphore(config.LLM_CONCURRENCY)


class LLMError(RuntimeError):
    """A failure with a message that is safe and useful to show to the person."""


class LLMProvider(Protocol):
    def generate(self, system: str, prompt: str, schema: type[T]) -> T: ...
    def stream(self, system: str, prompt: str, schema: type[T]) -> Iterator[str]: ...
    def embed(self, texts: list[str], *, is_query: bool = False) -> list[list[float]]: ...
    def describe_image(self, data: bytes, mime: str, instruction: str) -> str: ...


def explain_error(code: int | None, message: str) -> str:
    """Turn a provider failure into one clear sentence."""
    detail = " ".join((message or "").split())[:260]
    low = detail.lower()
    if "location is not supported" in low:
        return "The AI service isn't available from this server's region. Redeploy the service in a supported region (e.g. Oregon)."
    if code == 429 or "quota" in low or "rate limit" in low:
        return "The AI usage limit was reached (free-tier quota). Wait a minute and try again, or try again tomorrow."
    if "token" in low and ("exceed" in low or "limit" in low or "too long" in low):
        return "The question and documents are too large for the model's token limit. Ask a narrower question or use smaller documents."
    if code in (401, 403) or "api key" in low or "api_key" in low:
        return "The AI service rejected the API key. Check GEMINI_API_KEY in the server settings."
    if code == 404:
        return "The configured AI model wasn't found. Check LLM_MODEL / EMBEDDING_MODEL in the server settings."
    if code in (500, 502, 503, 504):
        return "The AI service is overloaded right now. Please try again in a moment."
    return f"The AI service rejected the request ({code}): {detail}"


NETWORK_MESSAGE = "Couldn't reach the AI service. Check the network connection and try again."


class GeminiProvider:
    def __init__(self) -> None:
        from google import genai

        if not config.GEMINI_API_KEY:
            raise LLMError("GEMINI_API_KEY is not set")
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)

    # -- plumbing ---------------------------------------------------------------------
    def _retry(self, call, attempts: int):
        from google.genai import errors

        for attempt in range(attempts):
            try:
                with _slots:
                    return call()
            except errors.APIError as exc:
                retryable = exc.code in (429, 500, 503)
                if not retryable or attempt == attempts - 1:
                    log.warning("model request failed", extra={"code": exc.code})
                    raise LLMError(explain_error(exc.code, str(getattr(exc, "message", None) or exc))) from exc
                time.sleep(min(2 ** attempt * 2, 30) + random.random())
            except LLMError:
                raise
            except Exception as exc:  # network, DNS, timeout
                if attempt == attempts - 1:
                    log.warning("model call failed: %r", exc)
                    raise LLMError(NETWORK_MESSAGE) from exc
                time.sleep(2 + random.random())
        raise LLMError(NETWORK_MESSAGE)

    @staticmethod
    def _config(system: str, schema):
        from google.genai import types

        return types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.1,
        )

    # -- text -------------------------------------------------------------------------
    def generate(self, system: str, prompt: str, schema: type[T]) -> T:
        response = self._retry(
            lambda: self.client.models.generate_content(
                model=config.LLM_MODEL, contents=prompt, config=self._config(system, schema)
            ),
            attempts=3,
        )
        try:
            return schema.model_validate_json(response.text or "")
        except ValueError as exc:
            raise LLMError(
                "The AI returned an answer Quely couldn't read. Please ask again, or try a narrower question."
            ) from exc

    def stream(self, system: str, prompt: str, schema: type[T]) -> Iterator[str]:
        """Yield the JSON answer as it is written. Failures before the first piece are retried."""
        from google.genai import errors

        for attempt in range(3):
            started = False
            try:
                with _slots:
                    for piece in self.client.models.generate_content_stream(
                        model=config.LLM_MODEL, contents=prompt, config=self._config(system, schema)
                    ):
                        text = getattr(piece, "text", None)
                        if text:
                            started = True
                            yield text
                return
            except errors.APIError as exc:
                if started or exc.code not in (429, 500, 503) or attempt == 2:
                    raise LLMError(explain_error(exc.code, str(getattr(exc, "message", None) or exc))) from exc
                time.sleep(min(2 ** attempt * 2, 20) + random.random())
            except Exception as exc:
                if started or attempt == 2:
                    log.warning("model stream failed: %r", exc)
                    raise LLMError(NETWORK_MESSAGE) from exc
                time.sleep(2 + random.random())

    # -- vectors ----------------------------------------------------------------------
    def embed(self, texts: list[str], *, is_query: bool = False) -> list[list[float]]:
        from google.genai import types

        task = "RETRIEVAL_QUERY" if is_query else "RETRIEVAL_DOCUMENT"
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 20):
            batch = texts[start:start + 20]
            response = self._retry(
                lambda: self.client.models.embed_content(
                    model=config.EMBEDDING_MODEL,
                    contents=batch,
                    config=types.EmbedContentConfig(task_type=task, output_dimensionality=config.EMBEDDING_DIM),
                ),
                # Ingestion runs in the background, so it can wait out rate limits.
                attempts=3 if is_query else 6,
            )
            vectors.extend(_normalise(e.values) for e in response.embeddings)
        return vectors

    # -- images -----------------------------------------------------------------------
    def describe_image(self, data: bytes, mime: str, instruction: str) -> str:
        from google.genai import types

        response = self._retry(
            lambda: self.client.models.generate_content(
                model=config.LLM_MODEL,
                contents=[types.Part.from_bytes(data=data, mime_type=mime), instruction],
                config=types.GenerateContentConfig(temperature=0.0),
            ),
            attempts=3,
        )
        return (response.text or "").strip()


def _normalise(vector: list[float]) -> list[float]:
    length = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / length for v in vector]


def to_pgvector(vector: list[float]) -> str:
    return "[" + ",".join(f"{v:.7f}" for v in vector) + "]"


_override: LLMProvider | None = None


def set_provider(provider: LLMProvider | None) -> None:
    """Tests (and offline demos) can swap the model."""
    global _override
    _override = provider


@lru_cache(maxsize=1)
def _gemini() -> LLMProvider:
    return GeminiProvider()


def get_provider() -> LLMProvider:
    return _override or _gemini()
