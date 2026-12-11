"""Run the accuracy test against the sample documents with your own Gemini key.

    cd backend && python -m eval.run_eval

Writes eval/results.json, which the app's Accuracy page shows. The score is whatever this run produced."""
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app import config, db
from app.api import chat
from app.schemas import ChatRequest
from app.services import llm, samples
from eval.scoring import score_one, summarise

HERE = Path(__file__).parent


def main() -> None:
    db.init()
    workspace_id = uuid.uuid4()
    try:
        samples.load(workspace_id)
        samples.embed_missing(workspace_id)  # wait for vectors so retrieval is the real thing
        questions = json.loads((HERE / "questions.json").read_text())
        results = []
        for i, q in enumerate(questions, start=1):
            request = ChatRequest(query=q["question"], history=[])
            try:
                found = chat._retrieve(request, workspace_id)
                result = llm.get_provider().generate(chat.SYSTEM, chat.build_prompt(request, found), chat.LLMAnswer)
                answer = chat.build_response(result, found).model_dump(mode="json")
                scored = score_one(q, answer)
                scored["answer"] = answer["summary"]["text"]
            except llm.LLMError as exc:
                scored = {"id": q["id"], "type": q["type"], "passed": False, "answer_ok": False,
                          "source_ok": False, "note": f"error: {exc}", "answer": ""}
            scored["question"] = q["question"]
            results.append(scored)
            print(f"{i:>2}/{len(questions)} {'PASS' if scored['passed'] else 'FAIL'}  {q['question']}")
            time.sleep(4)  # stay under free-tier rate limits
    finally:
        db.delete_workspace(str(workspace_id))
    report = {
        "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": config.LLM_MODEL,
        "embedding_model": config.EMBEDDING_MODEL,
        "documents": samples.FILES,
        **summarise(results),
        "results": results,
    }
    (HERE / "results.json").write_text(json.dumps(report, indent=1))
    print(f"\nScore: {report['score']}% ({report['passed']}/{report['questions']}), right source {report['right_source']}%")


if __name__ == "__main__":
    main()
