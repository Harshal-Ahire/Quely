# Quely

**An AI that reads your messy engineering docs and draws your architecture. It shows the source behind every answer.**

Upload architecture docs and API specs. Add runbooks and slides or scans. Quely turns them into an interactive map of your system. Then you can ask a question like *"What breaks if the Payment Service goes down?"* Every claim in the answer links to the exact document and line it came from. If the documents don't say Quely tells you so instead of guessing.

**Live demo:** <https://quely.onrender.com/>
Click **Try with sample docs** to see it work in seconds with no upload needed.

## What it does

- **Maps your system.** It finds services and APIs and databases and queues and external systems. It shows how they depend on each other. Every link carries a word for word quote from the source with its file and line.
- **Answers with proof.** Vector search and full-text search and the graph all feed one structured answer. Citations are numbered and clickable. Answers stream in as they are written.
- **Separates facts from guesses.** When the documents only imply a link it is drawn dashed and the reason is shown. These guesses are never used for failure impact analysis.
- **Lets you correct the map.** You can add or rename or retype or delete components and links. Your corrections stay in place when documents are processed again.
- **Reads real-world documents.** It handles PDFs and scans and Word and PowerPoint and Excel. It also reads Markdown and OpenAPI files and images and diagrams (using Gemini vision) and `.zip` archives.
- **Tracks changes.** Uploading a changed file creates a new version with a note of what changed. An identical file is skipped.
- **Connects to where your docs live.** Import from GitHub and Notion and Confluence or from public Google Drive links. Tokens are used for one request and never stored or logged.
- **Shares and exports.** Answers can be a Markdown file or a link. Maps can be SVG or PNG or Mermaid or JSON or a link. Shared links expire after 14 days.

## Trust

- A relationship is kept only if its quote appears word for word in the document. Both components must also be named in that passage.
- Every answer cites its sources. A question the documents can't answer gets a plain "not documented".
- Sessions live in the browser's memory and workspaces are purged after six hours.
- Per-IP rate limits and a daily question cap protect the shared model quota.

## Accuracy

A fixed set of 30 questions with known answers runs against the sample documents. They cover facts and flows and failure impact and informal notes. Some questions have no answer in the documents on purpose. An answer passes only if it contains the expected facts and cites the right document. For the questions with no answer it passes only when Quely says so. Scoring is plain keyword matching so no model grades itself.

The **Accuracy** page shows the latest run or "Not run yet". No score is shown until a real run produces one.

## Tech stack
 
| Layer | Technology |
|---|---|
| Backend | Python and FastAPI |
| Database | PostgreSQL (Neon) with pgvector for vectors and tsvector for full-text search |
| Retrieval | Hybrid search that fuses vector and keyword and graph results with reciprocal rank fusion |
| AI | Gemini for answers and embeddings and vision through the google-genai SDK |
| Validation | Pydantic schemas and verbatim evidence checks on all model output |
| Document reading | PDF and Word and PowerPoint and Excel and HTML and image readers |
| Streaming | Server-sent events with partial JSON parsing |
| Frontend | React and Vite and Tailwind CSS |
| Testing | pytest and Node test runner and GitHub Actions CI with a pgvector service |
| Observability | JSON logs with request IDs and health and stats endpoints and optional Sentry |
| Hosting | Render and Neon |

## Limits

- Quely maps the parts of a system that the documents describe. It does not read source code or draw file-to-file diagrams.
- There are no user accounts yet. Each browser session is its own workspace.
- Google Drive folders and private files are not supported because they need Google sign-in.
