import os, sys, time, httpx
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("GITHUB_TOKEN")
HEADERS = {"Accept": "application/vnd.github+json"}
if TOKEN:
    HEADERS["Authorization"] = f"Bearer {TOKEN}"

EXCLUDE_DIRS = {".git", "node_modules", "dist", "build", ".next", "__pycache__", "venv", ".venv"}
EXCLUDE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".lock", ".min.js", ".map"}
MAX_SIZE = 600_000  # bytes
CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx"}
CONFIG_NAMES = {"package.json", "requirements.txt", "pyproject.toml", "dockerfile", "docker-compose.yml", "docker-compose.yaml"}
SKIP_DIRS = {"docs", "docs_src", "tests", "translations", ".github"}

CLIENT = httpx.Client(follow_redirects=True, timeout=httpx.Timeout(20.0))

def _get(url, headers=None, retries=3):
    for i in range(retries):
        try:
            return CLIENT.get(url, headers=headers)
        except httpx.TransportError:
            if i == retries - 1:
                raise
            time.sleep(0.5 * (i + 1))

def get_tree(owner, repo, ref="HEAD"):
    r = _get(f"https://api.github.com/repos/{owner}/{repo}/commits/{ref}", headers=HEADERS)
    r.raise_for_status()
    sha = r.json()["sha"]
    r = _get(f"https://api.github.com/repos/{owner}/{repo}/git/trees/{sha}?recursive=1", headers=HEADERS)
    r.raise_for_status()
    return sha, r.json()["tree"]

def keep(item):
    if item["type"] != "blob" or item.get("size", 0) > MAX_SIZE:
        return False
    parts = item["path"].split("/")
    if any(p in EXCLUDE_DIRS or p in SKIP_DIRS for p in parts):
        return False
    name = parts[-1].lower()
    if name.startswith(".env"):
        return False
    if name in CONFIG_NAMES:
        return True
    return any(name.endswith(e) for e in CODE_EXT)

def fetch_file(owner, repo, sha, path):
    r = _get(f"https://raw.githubusercontent.com/{owner}/{repo}/{sha}/{path}")
    r.raise_for_status()
    return r.text

if __name__ == "__main__":
    from parser import parse_chunks
    owner, repo = sys.argv[1], sys.argv[2]
    sha, tree = get_tree(owner, repo)
    files = [t for t in tree if keep(t)]
    print(f"Commit: {sha} | Kept {len(files)} files")
    f = files[2]
    chunks = parse_chunks(f["path"], fetch_file(owner, repo, sha, f["path"]))
    print(f"{f['path']} -> {len(chunks)} chunks")
    for c in chunks[:10]:
        print(f"  {c['type']}: {c['name']} (lines {c['start_line']}-{c['end_line']})")

        