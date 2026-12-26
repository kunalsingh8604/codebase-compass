import os, sys, re, json
from ingest import get_tree
from stack import detect_stack
from connections import extract

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "cache")

def cache_file(owner, repo, sha):
    safe = lambda s: re.sub(r"[^A-Za-z0-9_.-]", "_", s)
    return os.path.join(CACHE_DIR, f"{safe(owner)}_{safe(repo)}_{safe(sha)}.json")

def nid(prefix, s):
    return prefix + re.sub(r"[^A-Za-z0-9_]", "_", s)

def build_mermaid(links, cap=40):
    lines = ["flowchart LR"]
    fe, be, edges = {}, {}, []
    for c in links[:cap]:
        f, b, ep = c["frontend"], c["backend"], c["endpoint"]
        h = c.get("handler") or ""
        # serverfn/edge: label "RPC NAME" / "EDGE folder" ; HTTP: path + handler
        blab = f"{ep} {b}" if ep.startswith(("RPC ", "EDGE ")) else f"{b} {h}".strip()
        fid = nid("f_", f)
        bid = nid("b_", blab)
        eid = nid("e_", ep)
        fe[fid] = f
        be[bid] = blab
        edges.append((fid, eid, ep, bid))
    if fe:
        lines.append("    subgraph Frontend")
        lines += [f'        {i}["{lab}"]' for i, lab in fe.items()]
        lines.append("    end")
    if be:
        lines.append("    subgraph Backend")
        lines += [f'        {i}["{lab}"]' for i, lab in be.items()]
        lines.append("    end")
    for fid, eid, ep, bid in edges:
        lines.append(f'    {fid} --> {eid}["{ep}"]')
        lines.append(f"    {eid} --> {bid}")
    return "\n".join(lines)

def analyze_repo(owner, repo, refresh=False):
    sha, tree = get_tree(owner, repo)          # get_tree sirf ek baar
    path = cache_file(owner, repo, sha)
    if not refresh and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    stack = detect_stack(owner, repo, sha=sha, tree=tree)
    conn = extract(owner, repo, sha=sha, tree=tree)
    result = {
        "repo": f"{owner}/{repo}",
        "sha": sha,
        "stack": stack["stack"],
        "routes": conn["routes"],
        "calls": conn["calls"],
        "links": conn["links"],
        "mermaid": build_mermaid(conn["links"]),
    }
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    return result

if __name__ == "__main__":
    r = analyze_repo(sys.argv[1], sys.argv[2])
    print("stack:", json.dumps(r["stack"], indent=2))
    print(r["mermaid"])
