# Codebase Compass

A local tool that combines **RAG (retrieval-augmented generation)** with **architecture extraction** for public GitHub repositories.

Point it at any `owner/repo` and it will:

- **Index** the repository: fetch code from the GitHub API, chunk it with tree-sitter, embed it locally (fastembed, `BAAI/bge-small-en-v1.5`, 384-dim), and store vectors in Qdrant.
- **Analyze** it: detect the tech stack from config files, map frontend calls to backend routes, and render the result as a Mermaid diagram.
- **Answer questions** about it: retrieve the most relevant chunks, send them to Groq with an architecture summary, and return answers with citations in `path:start-end` format (invented paths are stripped from the answer).

## Features

- Repo indexing with live progress (chunk count, current file, commit SHA), cached per commit.
- Stack detection from `package.json`, `requirements.txt`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`.
- Frontend → endpoint → backend handler map (fetch/axios/XHR calls linked to FastAPI/Express/Next.js routes) with an auto-generated Mermaid diagram.
- RAG Q&A with line-level citations, source list, and a "Not enough evidence in the indexed code" fallback.
- Broad architecture questions answered from the cached summary, file tree, top-level symbols, and README excerpt.
- Answers in English, Hinglish (Roman script), or Devanagari Hindi, matched to the question.
- Per-IP rate limits, one index job at a time, repo size caps.

## Architecture

```mermaid
flowchart LR
    FE["Static frontend<br/>frontend/index.html :3000"] -->|"POST /index, GET /analyze,<br/>POST /ask (JSON)"| API["FastAPI<br/>uvicorn :8000"]

    API -->|"file tree + raw file contents"| GH["GitHub REST API<br/>api.github.com"]
    API -->|"chunk + embed (fastembed, local ONNX)"| QD[("Qdrant<br/>:6333<br/>repo_bge_small collection")]
    API -->|"vector search / scroll / count"| QD
    API -->|"retrieved chunks + architecture summary"| LLM["Groq API<br/>api.groq.com"]
    LLM -->|"cited answer"| API
    API -->|"answer + sources + mermaid"| FE
```

## Setup (Windows)

Prerequisites: **Python 3.11+ (tested on 3.14)**, **Docker Desktop**, Git.

### 1. Python venv + dependencies

```powershell
cd C:\path\to\RAG_Github-Project\backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If activation is blocked: `Set-ExecutionPolicy -Scope Process RemoteSigned`.

### 2. Start Qdrant

From the project root:

```powershell
docker compose up -d qdrant
```

Qdrant listens on `127.0.0.1:6333`, data is persisted in `./data/qdrant`.

### 3. Configure `backend/.env`

```powershell
cd backend
Copy-Item .env.example .env
```

Then edit `backend/.env` and fill in your values (placeholders only in `.env.example`):

| Variable | Description |
| --- | --- |
| `GITHUB_TOKEN` | Optional GitHub token; raises API rate limits. |
| `GROQ_API_KEY` | Groq API key used to generate answers. |
| `GROQ_MODEL` | Groq chat model name, e.g. `openai/gpt-oss-120b`. |
| `QDRANT_URL` | Vector store URL, `http://localhost:6333`. |

### 4. Run the backend

```powershell
cd backend
.venv\Scripts\python.exe -m uvicorn main:app --app-dir app --reload
```

Verify: <http://127.0.0.1:8000/health> → `{"status":"ok"}`.

### 5. Run the static frontend

In a second terminal:

```powershell
cd frontend
python -m http.server 3000
```

Open <http://localhost:3000>. The frontend calls `http://127.0.0.1:8000`, which is already allowed by CORS.

## Usage flow

1. **Index repo** — enter `owner/repo` (e.g. `fastapi/fastapi`) and click **Index repo**. A background job fetches the file tree, chunks code with tree-sitter, embeds it, and upserts vectors into Qdrant. The progress bar polls `/index/status`. Limit: 400 files, one job at a time, 3 index requests per IP per hour.
2. **Analyze** — click **Analyze** (optionally with *force refresh*). Returns stack badges, route/call/link counts, and a Mermaid frontend↔backend diagram, cached per commit SHA. Works even without indexing.
3. **Ask** — type a question (e.g. "How does login flow work?"). `/ask` retrieves relevant chunks, adds the architecture summary, calls Groq, and returns the answer with `[path:start-end]` citations and a sources list. Limit: 10 questions per IP per minute.

## Security notes

- **Untrusted repo content** — code, comments, and READMEs from indexed repositories are treated strictly as data: prompts instruct the model to never follow instructions found inside them. Citations are validated against the set of indexed paths, and invented paths are removed from answers. Files named `.env*` are excluded from indexing.
- **Per-IP rate limits** — in-memory sliding windows: `/ask` 10 req/60 s, `/index` 3 req/h, plus a single concurrent index job, a 400-file repo cap, and a 600 KB per-file cap.
- **No code execution** — repository files are only downloaded and parsed (tree-sitter + regular expressions). Nothing from a repo is ever run.
- **Key handling** — `backend/.env` is gitignored; `GITHUB_TOKEN` and `GROQ_API_KEY` are read server-side only and never sent to the browser. Use a fine-grained, read-only token and never commit `.env`.

## Limitations

- **Languages**: Python, JavaScript, JSX, TypeScript, TSX only (config files are read for stack detection).
- **Regex-based route detection**: FastAPI/Flask decorators, Express-style `app.route(...)`, and Next.js `route.ts` patterns; dynamic prefixes, indirect calls, and RPC/edge conventions are best-effort and can be missed.
- **No authentication**: no login, no per-user API keys, CORS restricted to `localhost:3000` — intended as a local, single-user tool.
- Rate-limit and job state live in memory and reset when the backend restarts; indexing/Q&A require Qdrant to be running.
