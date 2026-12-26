import sys, re
from qdrant_client_factory import get_client
from embeddings import embed, COLLECTION

client = get_client()
STOP = {"how", "does", "do", "the", "a", "an", "is", "are", "in", "of", "to", "what", "which", "define", "defined"}

def keywords(q):
    return [w for w in re.findall(r"[a-zA-Z_]+", q.lower()) if w not in STOP]

def search(query: str, k: int = 5, query_filter=None, boost_paths=None):
    vec = embed([query])[0]
    pts = client.query_points(COLLECTION, query=vec, limit=20, with_payload=True,
                             query_filter=query_filter).points
    kws = keywords(query)
    boost_paths = boost_paths or set()
    def score(p):
        c = p.payload
        name, path, text = c["name"].lower(), c["path"].lower(), c["text"].lower()
        bonus = sum(0.15 for w in kws if w in name or w in path) + sum(0.03 for w in kws if w in text)
        if c["path"] in boost_paths:
            bonus += 0.3
        return p.score + bonus
    return sorted(pts, key=score, reverse=True)[:k]

if __name__ == "__main__":
    q = " ".join(sys.argv[1:])
    for p in search(q):
        c = p.payload
        print(f"{p.score:.2f} | {c['path']}:{c['start_line']}-{c['end_line']} | {c['name']}")