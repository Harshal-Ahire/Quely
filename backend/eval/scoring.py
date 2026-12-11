"""Deterministic scoring: no model judges the model."""
ABSTAIN = (
    "not documented", "isn't documented", "is not documented", "not covered", "doesn't say", "does not say",
    "not mentioned", "no information", "does not mention", "doesn't mention", "not specified", "not stated",
    "couldn't find", "could not find", "no evidence", "not described", "isn't described", "does not describe",
    "doesn't describe", "not provided", "documentation doesn't", "documentation does not",
)


def answer_text(answer: dict) -> str:
    """Everything a reader would see, lowercased."""
    parts = [answer["summary"]["text"]]
    for s in answer.get("sections", []):
        parts.append(s.get("title", ""))
        parts += [i["text"] for i in s.get("items", [])]
    for t in answer.get("tables", []):
        parts += t.get("columns", [])
        parts += [c for row in t.get("rows", []) for c in row]
    return " ".join(parts).lower()


def score_one(question: dict, answer: dict) -> dict:
    text = answer_text(answer)
    sources = {s["file"] for s in answer.get("sources", [])}
    missing = [g for g in question["must"] if not any(a.lower() in text for a in g)]
    if question.get("abstain"):
        abstained = any(p in text for p in ABSTAIN)
        invented = [f for f in question.get("forbid", []) if f.lower() in text]
        ok = abstained and not invented
        return {"id": question["id"], "type": question["type"], "passed": ok, "answer_ok": ok, "source_ok": True,
                "note": "" if ok else ("invented: " + ", ".join(invented) if invented else "did not say it is undocumented")}
    answer_ok = not missing
    source_ok = question["source"] in sources if question.get("source") else True
    note = []
    if missing:
        note.append("missing: " + " / ".join("|".join(g) for g in missing))
    if not source_ok:
        note.append(f"did not cite {question['source']}")
    return {"id": question["id"], "type": question["type"], "passed": answer_ok and source_ok,
            "answer_ok": answer_ok, "source_ok": source_ok, "note": "; ".join(note)}


def summarise(results: list[dict]) -> dict:
    by_type: dict[str, list[bool]] = {}
    for r in results:
        by_type.setdefault(r["type"], []).append(r["passed"])
    total = len(results) or 1
    return {
        "questions": len(results),
        "passed": sum(r["passed"] for r in results),
        "score": round(100 * sum(r["passed"] for r in results) / total),
        "right_source": round(100 * sum(r["source_ok"] for r in results) / total),
        "by_type": {k: {"passed": sum(v), "total": len(v)} for k, v in by_type.items()},
    }
