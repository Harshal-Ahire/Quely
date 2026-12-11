"""Read JSON that is still being written.

The model streams its answer as JSON. This closes whatever is open (a string, a list, an object)
so the part written so far can be shown while the rest is still arriving.
"""
import json
from typing import Any


def _scan(text: str):
    """Walk the text outside strings. Returns (open brackets, inside a string, safe cut points)."""
    stack: list[str] = []
    in_string = False
    escaped = False
    cuts: list[tuple[int, list[str]]] = []
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]":
            if stack:
                stack.pop()
        elif char == ",":
            cuts.append((index, list(stack)))
    return stack, in_string, cuts


def _closers(stack: list[str]) -> str:
    return "".join(reversed(stack))


def parse(text: str) -> Any | None:
    """Best-effort parse of a JSON prefix. Returns None when nothing usable exists yet."""
    text = (text or "").lstrip()
    if not text or text[0] not in "{[":
        return None
    stack, in_string, cuts = _scan(text)

    candidate = text + ('"' if in_string else "")
    candidate = candidate.rstrip()
    # A dangling comma or key without a value cannot be closed; fall back to the last safe point.
    for attempt in (candidate + _closers(stack),):
        try:
            return json.loads(attempt)
        except ValueError:
            pass
    for index, open_stack in reversed(cuts):
        try:
            return json.loads(text[:index] + _closers(open_stack))
        except ValueError:
            continue
    return None
