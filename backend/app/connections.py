import sys, re, json
from ingest import get_tree, fetch_file

SKIP = {"node_modules", ".git", "dist", "build", ".next", "tests", "test", "docs", "docs_src", "__pycache__", ".venv", "venv"}
EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".html"}

# Backend: @app.get("/x"), @router.post("/x"), app.get("/x", ...) (Express)
PY_ROUTE = re.compile(r'@\w+\.(get|post|put|delete|patch)\(\s*["\']([^"\']+)["\']', re.S)
JS_ROUTE = re.compile(r'\b(?:app|router)\.(get|post|put|delete|patch)\(\s*["\'`]([^"\'`]+)["\'`]')
# Frontend: axios.get("/x"), axios({url, method}), fetch("/x", {method: "POST"}) (multi-line)
# pehla arg expression bhi ho sakta hai: fetch(API + "/x"), fetch(`${API}/x`, {method:"POST"})
AXIOS = re.compile(r'\baxios\.(get|post|put|delete|patch)\(\s*([^,()\'"`]*?)?["\'`]([^"\'`]*)["\'`]')
AXIOS_OBJ = re.compile(r'\baxios\s*\(\s*\{((?:[^{}]|\{[^{}]*\})*?)\}', re.S)
FETCH = re.compile(r'\bfetch\(\s*([^,()\'"`]*?)?["\'`]([^"\'`]*)["\'`](?:\s*,\s*\{(?:[^{}]|\{[^{}]*\})*?method:\s*["\'](\w+)["\'])?', re.S)
# HTML: sirf <script> blocks ka content scan karo (line no poori html file ke)
SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)
# Next.js: app/api/**/route.ts -> /api/... (App Router), pages/api/**.ts -> /api/... (Pages Router)
NEXT_APP = re.compile(r'^(?:src/)?app/api/(.*/)?route\.[^.]+$')
NEXT_PAGES = re.compile(r'^(?:src/)?pages/api/(.+)\.(?:tsx?|jsx?)$')
NEXT_M = re.compile(r'export\s+(?:async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE)\b')
# Generated client (multi-line): (options.client ?? client).post<Types>({ ... url: '/api/v1/users/' ... })
# method = function name; one nested {...} allowed before url (e.g. security: [{...}])
GEN = re.compile(r'client\s*\)?\s*\.(get|post|put|delete|patch)(?:<[^>]*>)?\s*\(\s*\{(?:[^{}]|\{[^{}]*\})*?url:\s*["\'`]([^"\'`]+)["\'`]', re.S)
# Router prefix (Python): APIRouter(prefix="/users", tags=[...]) -> routes ko /users prefix do
PY_ROUTER = re.compile(r'APIRouter\([^)]*prefix\s*=\s*["\']([^"\']+)["\']', re.S)
DEF = re.compile(r'(?:async\s+)?def\s+(\w+)')
# TanStack Start: export const NAME = createServerFn({ method: "POST" }) (method default GET)
SFN = re.compile(r'export\s+const\s+(\w+)\s*=\s*createServerFn\s*\(', re.S)
SFN_METHOD = re.compile(r'method\s*:\s*["\'](\w+)["\']')
# Supabase edge fn: database/functions/<name>/index.ts ya supabase/functions/<name>/index.ts
EDGE_FN = re.compile(r'^(?:.*/)?(?:database|supabase)/functions/([^/]+)/index\.tsx?$')
EDGE_INVOKE = re.compile(r'\.functions\.invoke\(\s*["\'`]([^"\'`]+)["\'`]')
EDGE_FETCH = re.compile(r'["\'`]([^"\'`]*)/functions/v1/([^"\'`/?#\s]+)')
# include_router(prefix=...) skip: yahan prefix settings.API_V1_STR (literal nahi)
# aur routers files ke beech aggregate hote hain; /api/v1 part endswith fallback cover kar leta hai.

def norm(url):
    url = re.sub(r'^https?://[^/]+', '', url)        # base URL hatao
    url = re.sub(r'\$\{[^}]*\}', '{id}', url)         # JS template vars
    url = re.sub(r':\w+', '{id}', url)                # Express :id
    url = re.sub(r'\{[^}]*\}', '{id}', url)           # FastAPI {user_id}
    return url.split("?")[0].rstrip("/") or "/"

def call_path(prefix, lit):
    # expression form: prefix ya ${...} hone pe literal ke first "/" se path lo, query norm khud kaat deta hai
    if prefix or "${" in lit:
        i = lit.find("/")
        if i >= 0:
            lit = lit[i:]
    return norm(lit)

def seg_path(rel):
    # (group) folder skip, [id] -> {id}
    segs = [s for s in rel.split("/") if s and not (s.startswith("(") and s.endswith(")"))]
    segs = ["{" + s[1:-1] + "}" if s.startswith("[") and s.endswith("]") else s for s in segs]
    return norm("/api/" + "/".join(segs))

def lineno(code, pos):
    return code.count("\n", 0, pos) + 1

def find_calls(txt, full, base, path):
    # txt = scan text, base = txt ka offset full text me (line no full se milti hai)
    out = []
    for m in AXIOS.finditer(txt):
        out.append({"method": m.group(1).upper(), "path": call_path(m.group(2), m.group(3)),
                    "at": f"{path}:{lineno(full, base + m.start())}"})
    for m in AXIOS_OBJ.finditer(txt):
        um = re.search(r'url:\s*["\'`]([^"\'`]+)["\'`]', m.group(1))
        if um:
            mm = re.search(r'method:\s*["\'](\w+)["\']', m.group(1))
            out.append({"method": (mm.group(1) if mm else "GET").upper(), "path": norm(um.group(1)),
                        "at": f"{path}:{lineno(full, base + m.start())}"})
    for m in FETCH.finditer(txt):
        out.append({"method": (m.group(3) or "GET").upper(), "path": call_path(m.group(1), m.group(2)),
                    "at": f"{path}:{lineno(full, base + m.start())}"})
    return out

def sfn_use_re(names):
    # NAME( | useServerFn(NAME) | NAME.call(  -> ek hi capture group
    alt = "|".join(re.escape(n) for n in names)
    return re.compile(r'(?:\b|useServerFn\(\s*)(%s)\b\s*(?:\(|\.call\s*\(|\))' % alt)

def named_links(named, edges, files):
    out, seen = [], set()
    byname = {r["name"]: r for r in named}
    use = sfn_use_re(list(byname)) if byname else None
    imp = re.compile(r'import\s*\{([^}]*)\}\s*from\s*["\'`]([^"\'`]*)["\'`]', re.S)
    for path, code in files:
        hits = {}                                   # name -> [line] (call sites)
        if use:
            for m in use.finditer(code):
                n = m.group(1)
                r = byname.get(n)
                if r and path != r["at"].rsplit(":", 1)[0]:
                    hits.setdefault(n, []).append(lineno(code, m.start()))
        if byname:
            for m in imp.finditer(code):            # import fallback (call na mile to)
                for n in re.findall(r'\b\w+\b', m.group(1)):
                    r = byname.get(n)
                    if r and n not in hits and path != r["at"].rsplit(":", 1)[0]:
                        hits.setdefault(n, []).append(lineno(code, m.start()))
        for n, r in byname.items():
            for ln in hits.get(n, []):
                key = (f"{path}:{ln}", f"RPC {n}")
                if key in seen: continue
                seen.add(key)
                out.append({"frontend": key[0], "backend": r["at"], "handler": r["handler"],
                            "endpoint": f"RPC {n}"})
        def add_edge(folder, ln):
            r = edges.get(folder)
            if not r: return
            key = (f"{path}:{ln}", f"EDGE {folder}")
            if key in seen: return
            seen.add(key)
            out.append({"frontend": key[0], "backend": r["at"], "handler": folder,
                        "endpoint": f"EDGE {folder}"})
        for m in EDGE_INVOKE.finditer(code):
            add_edge(m.group(1).rstrip("/").split("/")[-1], lineno(code, m.start()))
        for m in EDGE_FETCH.finditer(code):
            add_edge(m.group(2), lineno(code, m.start()))
    return out

def extract(owner, repo, sha=None, tree=None):
    if sha is None or tree is None:
        sha, tree = get_tree(owner, repo)
    routes, calls, files = [], [], []
    for t in tree:
        parts = t["path"].split("/")
        ext = "." + parts[-1].rsplit(".", 1)[-1] if "." in parts[-1] else ""
        if t["type"] != "blob" or ext not in EXT or t.get("size", 0) > 300_000 or any(p in SKIP for p in parts):
            continue
        code = fetch_file(owner, repo, sha, t["path"])
        if ext != ".py":
            files.append((t["path"], code))         # usage pass ke liye

        # TanStack Start server fn (method default GET)
        for m in SFN.finditer(code):
            arg = code[m.end():m.end() + 300]        # createServerFn(...) ka arg tak hi dekho
            cut = arg.find(")")
            mm = SFN_METHOD.search(arg if cut < 0 else arg[:cut])
            routes.append({"kind": "serverfn", "name": m.group(1),
                           "method": (mm.group(1) if mm else "GET").upper(),
                           "at": f"{t['path']}:{lineno(code, m.start())}", "handler": m.group(1)})
        # Supabase edge fn
        em = EDGE_FN.match(t["path"])
        if em:
            routes.append({"kind": "edge", "name": em.group(1), "at": f"{t['path']}:1"})

        # Multi-line generated client: poori file pe chalao
        if ext != ".py":
            for m, u in GEN.findall(code):
                calls.append({"method": m.upper(), "path": norm(u), "at": t["path"]})

        if ext == ".py":
            # Router prefix + poori file pe route scan (multi-line decorators), line no match.start() se
            rpref = ""
            mp = PY_ROUTER.search(code)
            if mp:
                rpref = mp.group(1).rstrip("/")
            for m in PY_ROUTE.finditer(code):
                ln = code.count("\n", 0, m.start()) + 1
                mh = DEF.search(code[m.end():])
                handler = mh.group(1) if mh and code.count("\n", m.end(), m.end() + mh.start()) <= 20 else None
                routes.append({"method": m.group(1).upper(), "path": norm(rpref + m.group(2)),
                               "handler": handler, "at": f"{t['path']}:{ln}"})
        elif ext == ".html":
            # sirf <script> blocks se frontend calls; line no poori html file ke relative
            for sm in SCRIPT.finditer(code):
                if sm.group(1):
                    calls += find_calls(sm.group(1), code, sm.start(1), t["path"])
        else:
            # Next.js App Router: app/api/**/route.ts -> /api/... ; handler = exported GET/POST/...
            am = NEXT_APP.match(t["path"])
            if am:
                p = seg_path(am.group(1) or "")
                for mm in NEXT_M.finditer(code):
                    routes.append({"method": mm.group(1), "path": p, "handler": mm.group(1),
                                   "at": f"{t['path']}:{lineno(code, mm.start())}"})
            # Pages Router: pages/api/**.ts -> /api/... ; koi bhi method
            pm = NEXT_PAGES.match(t["path"])
            if pm:
                segs = pm.group(1).split("/")
                if segs[-1] == "index":
                    segs = segs[:-1]
                dm = re.search(r'export\s+default', code)
                routes.append({"method": "ANY", "path": seg_path("/".join(segs)),
                               "at": f"{t['path']}:{lineno(code, dm.start()) if dm else 1}"})

            for m in JS_ROUTE.finditer(code):
                routes.append({"method": m.group(1).upper(), "path": norm(m.group(2)),
                               "at": f"{t['path']}:{lineno(code, m.start())}"})
            calls += find_calls(code, code, 0, t["path"])

    links = []
    http = [r for r in routes if "path" in r]       # serverfn/edge ke liye HTTP match nahi
    for c in calls:
        # exact match pehle, warna endswith fallback; har call ka sirf ek (sabse specific) route
        ok = lambda r: r["method"] in (c["method"], "ANY")   # ANY = Pages Router (koi bhi method)
        cands = [r for r in http if ok(r) and r["path"] == c["path"]]
        if not cands:
            cands = [r for r in http if ok(r) and c["path"].endswith(r["path"])]
        if cands:
            r = max(cands, key=lambda x: (len(x["path"]), x["method"] == c["method"]))
            links.append({"frontend": c["at"], "backend": r["at"], "handler": r.get("handler"),
                          "endpoint": f"{c['method']} {c['path']}"})
    named = [r for r in routes if r.get("kind") == "serverfn"]
    edges = {r["name"]: r for r in routes if r.get("kind") == "edge"}
    if named or edges:
        links += named_links(named, edges, files)
    return {"repo": f"{owner}/{repo}", "sha": sha, "routes": routes, "calls": calls, "links": links}

if __name__ == "__main__":
    r = extract(sys.argv[1], sys.argv[2])
    print(f"routes={len(r['routes'])} calls={len(r['calls'])} links={len(r['links'])}")
    print(json.dumps(r["links"][:10], indent=2))            # 10 sample links
    done = {(l["frontend"], l["endpoint"]) for l in r["links"]}
    unmatched = [c for c in r["calls"] if (c["at"], f"{c['method']} {c['path']}") not in done]
    print(f"unmatched={len(unmatched)}")
    print(json.dumps(unmatched, indent=2))