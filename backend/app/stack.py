import sys, json, re, tomllib
from ingest import get_tree, fetch_file

KNOWN = {
    "fastapi": "FastAPI", "flask": "Flask", "django": "Django", "express": "Express",
    "react": "React", "next": "Next.js", "vue": "Vue", "angular": "Angular",
    "sqlalchemy": "SQLAlchemy", "psycopg2": "PostgreSQL", "pymongo": "MongoDB", "mongoose": "MongoDB",
    "redis": "Redis", "celery": "Celery", "pydantic": "Pydantic", "axios": "Axios",
    "tailwindcss": "Tailwind", "typescript": "TypeScript", "pytest": "Pytest", "uvicorn": "Uvicorn",
}
# Dockerfile/compose me sirf ye service images match hote hain (whole-text nahi)
SERVICES = {"postgres": "PostgreSQL", "redis": "Redis", "mongo": "MongoDB", "qdrant": "Qdrant", "nginx": "Nginx"}
CONFIGS = {"package.json", "requirements.txt", "pyproject.toml", "dockerfile", "docker-compose.yml", "docker-compose.yaml"}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

def pkg_name(s):
    # "fastapi[standard]>=0.100,<0.110 ; extra == 'x'" -> "fastapi"
    m = NAME.match(str(s).strip())
    return m.group(0).lower() if m else None

def pyproject_names(text):
    try:
        d = tomllib.loads(text)
    except Exception:
        return []
    p = d.get("project") or {}
    items = list(p.get("dependencies") or [])
    for v in (p.get("optional-dependencies") or {}).values():
        items += list(v)
    for v in (d.get("dependency-groups") or {}).values():
        items += list(v)
    return [x for x in items if isinstance(x, str)]

def requirements_names(text):
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-") or "://" in line:
            continue
        out.append(line)                    # version spec pkg_name hi strip kar dega
    return out

def package_names(text):
    try:
        d = json.loads(text)
    except Exception:
        return []
    deps = {}
    deps.update(d.get("dependencies") or {})
    deps.update(d.get("devDependencies") or {})
    return list(deps)

def detect_stack(owner, repo, sha=None, tree=None):
    if sha is None or tree is None:
        sha, tree = get_tree(owner, repo)
    found, files = {}, []
    for t in tree:
        if t["type"] != "blob" or any(p in {"node_modules", ".git", "docs_src", "tests"} for p in t["path"].split("/")):
            continue
        if t["path"].split("/")[-1].lower() in CONFIGS and t.get("size", 0) < 200_000:
            files.append(t["path"])
    for path in files:
        name = path.split("/")[-1].lower()
        text = fetch_file(owner, repo, sha, path)
        if name in {"dockerfile", "docker-compose.yml", "docker-compose.yaml"}:
            low = text.lower()               # current text match, sirf service images par
            for key, label in SERVICES.items():
                if re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", low):
                    found.setdefault(label, []).append(path)
            continue
        if name == "pyproject.toml":
            cands = pyproject_names(text)
        elif name == "requirements.txt":
            cands = requirements_names(text)
        else:
            cands = package_names(text)
        seen = set()
        for c in cands:
            n = pkg_name(c)
            if n and n not in seen and n in KNOWN:
                seen.add(n)
                found.setdefault(KNOWN[n], []).append(path)
    return {"repo": f"{owner}/{repo}", "sha": sha, "config_files": files, "stack": found}

if __name__ == "__main__":
    print(json.dumps(detect_stack(sys.argv[1], sys.argv[2]), indent=2))
