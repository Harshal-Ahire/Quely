
## What's new

- **Try with sample docs** loads a made-up shop (ShopFlow) in seconds, no upload or API call needed for the map.
- **Streaming answers**, with a thin caret at the end of the text while it writes.
- **Connectors**: GitHub, Notion, Confluence and public Google Drive links. Tokens are used for one request and never stored or logged. Google folders and private files need OAuth and are not supported.
- **Share and export**: answers as Markdown or a link; maps as SVG, PNG, Mermaid, JSON or a link (links expire after 14 days).
- **Map editing**: add, rename, retype and delete components and links. Deleted or renamed items stay that way when documents are re-processed.
- **Inferred links**: relationships implied but not stated are drawn dashed, with the reason, and are never used for failure-impact analysis.
- **More readable files**: scanned PDFs, diagrams and images (read with Gemini vision, up to `MAX_VISION_PAGES` per file), `.pptx`, `.xlsx`.
- **Updates**: re-uploading a changed file creates a new version with a note of what changed; an identical file is skipped.
- **Parallel processing** (`INGEST_WORKERS`), per-IP rate limits and a daily question cap.
- **Monitoring**: JSON logs with request IDs, `/api/health`, `/api/stats`, optional Sentry (`SENTRY_DSN`).

## Accuracy

```bash
cd backend
python -m eval.run_eval      # needs DATABASE_URL and GEMINI_API_KEY
```

Runs 30 questions with known answers against the sample documents and writes `eval/results.json`. The Accuracy page shows that file, or "Not run yet". Commit the file after a run to publish the score.

## Tests

```bash
cd backend && pip install -r requirements-dev.txt && python -m pytest tests
cd frontend && npm test
```

`tests/test_api.py` needs Postgres with pgvector (`DATABASE_URL`); CI provides one.
