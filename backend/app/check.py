from qdrant_client_factory import get_client
from embeddings import COLLECTION

client = get_client()
paths = set()
offset = None
while True:
    pts, offset = client.scroll(COLLECTION, limit=200, offset=offset, with_payload=["path"])
    paths.update(p.payload["path"] for p in pts)
    if offset is None:
        break
print(len(paths), "files")
print([p for p in sorted(paths) if "rout" in p or "applications" in p])