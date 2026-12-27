import os, re, time, threading
from collections import deque
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from qdrant_client.models import Filter, FieldCondition, MatchValue
from analyze import analyze_repo
from ask import ask
from indexer import index_repo
from ingest import get_tree, keep
from embeddings import COLLECTION
from qdrant_client_factory import get_client
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Repo Analyzer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

SLUG = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")

def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name) or default)
    except ValueError:
        return default

ASK_LIMIT, ASK_WINDOW = _env_int("ASK_LIMIT_PER_MIN", 10), 60.0
IDX_LIMIT, IDX_WINDOW = _env_int("INDEX_LIMIT_PER_HOUR", 3), 3600.0
MAX_FILES = 400
_hits = {}
_idx_hits = {}

def rate_limit(ip: str, table: dict, limit: int, window: float, message: str = "rate limit exceeded, retry in a minute"):
    now = time.time()
    q = table.setdefault(ip, deque())
    while q and now - q[0] >= window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(status_code=429, detail=message)
    q.append(now)

class AskBody(BaseModel):
    owner: str
    repo: str
    question: str

class IndexBody(BaseModel):
    owner: str
    repo: str

_job_lock = threading.Lock()
_state_lock = threading.Lock()
_status = {}

def _new_state(**kw):
    s = {"state": "idle", "done": 0, "total": 0, "current": "", "chunks": 0, "sha": "", "error": ""}
    s.update(kw)
    return s

def _indexed_chunks(owner, repo):
    try:
        r = get_client().count(
            COLLECTION,
            count_filter=Filter(must=[FieldCondition(key="repo", match=MatchValue(value=f"{owner}/{repo}"))]),
            exact=True,
        )
        return r.count
    except Exception:
        return 0

def _run_index(owner, repo, total):
    slug = f"{owner}/{repo}"

    def progress(done, done_total, path):
        with _state_lock:
            s = _status.get(slug)
            if s:
                s.update(state="running", done=done, total=done_total, current=path)

    try:
        result = index_repo(owner, repo, progress=progress)
        with _state_lock:
            s = _status.setdefault(slug, _new_state())
            s.update(state="done", sha=result["sha"], chunks=result["chunks"], error="", current="")
    except Exception:
        with _state_lock:
            s = _status.setdefault(slug, _new_state())
            s.update(state="error", error="indexing failed, please try again", current="")
    finally:
        _job_lock.release()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/analyze")
def analyze(owner: str, repo: str, refresh: bool = False):
    if not SLUG.match(owner) or not SLUG.match(repo):
        raise HTTPException(status_code=400, detail="invalid owner or repo")
    return analyze_repo(owner, repo, refresh=refresh)

@app.post("/index")
def index_endpoint(body: IndexBody, request: Request):
    if not SLUG.match(body.owner) or not SLUG.match(body.repo):
        raise HTTPException(status_code=400, detail="invalid owner or repo")
    rate_limit(request.client.host if request.client else "unknown", _idx_hits, IDX_LIMIT, IDX_WINDOW,
               "rate limit exceeded, retry in an hour")
    slug = f"{body.owner}/{body.repo}"
    if not _job_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="an index job is already running")
    try:
        try:
            _, tree = get_tree(body.owner, body.repo)
        except Exception:
            raise HTTPException(status_code=400, detail="could not fetch repository")
        total = len([t for t in tree if keep(t)])
        if total > MAX_FILES:
            raise HTTPException(status_code=413, detail=f"repository too large: {total} files (limit {MAX_FILES})")
    except BaseException:
        _job_lock.release()
        raise
    with _state_lock:
        _status[slug] = _new_state(state="running", total=total)
    threading.Thread(target=_run_index, args=(body.owner, body.repo, total), daemon=True).start()
    return JSONResponse(status_code=202, content={"repo": slug, "state": "running", "total": total})

@app.get("/index/status")
def index_status(owner: str, repo: str):
    if not SLUG.match(owner) or not SLUG.match(repo):
        raise HTTPException(status_code=400, detail="invalid owner or repo")
    slug = f"{owner}/{repo}"
    with _state_lock:
        s = _status.get(slug)
        if s:
            return dict(s)
    chunks = _indexed_chunks(owner, repo)
    if chunks:
        return _new_state(state="done", chunks=chunks)
    return _new_state()

@app.post("/ask")
def ask_endpoint(body: AskBody, request: Request):
    rate_limit(request.client.host if request.client else "unknown", _hits, ASK_LIMIT, ASK_WINDOW)
    if not SLUG.match(body.owner) or not SLUG.match(body.repo):
        raise HTTPException(status_code=400, detail="invalid owner or repo")
    if not body.question.strip() or len(body.question) > 1000:
        raise HTTPException(status_code=400, detail="question must be 1-1000 characters")
    return ask(body.owner, body.repo, body.question)
