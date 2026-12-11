import json
from pathlib import Path

from fastapi import APIRouter

router = APIRouter(prefix="/eval", tags=["eval"])
RESULTS = Path(__file__).resolve().parents[2] / "eval" / "results.json"
QUESTIONS = RESULTS.with_name("questions.json")


@router.get("/latest")
def latest():
    """The last real run, or an honest 'not run yet'."""
    questions = json.loads(QUESTIONS.read_text()) if QUESTIONS.exists() else []
    if not RESULTS.exists():
        return {"ran": False, "questions": len(questions)}
    return {"ran": True, **json.loads(RESULTS.read_text())}
