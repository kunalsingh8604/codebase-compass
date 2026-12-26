import sys, uuid
from qdrant_client.models import VectorParams, Distance, PointStruct, Filter, FieldCondition, MatchValue
from qdrant_client_factory import get_client
from ingest import get_tree, keep, fetch_file
from parser import parse_chunks
from embeddings import embed, VECTOR_SIZE, COLLECTION

client = get_client()

def delete_repo_points(owner, repo):
    client.delete(
        COLLECTION,
        points_selector=Filter(must=[
            FieldCondition(key="repo", match=MatchValue(value=f"{owner}/{repo}"))
        ]),
    )

def index_repo(owner, repo, progress=None):
    sha, tree = get_tree(owner, repo)
    files = [t for t in tree if keep(t)]
    if not client.collection_exists(COLLECTION):
        client.create_collection(COLLECTION, vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE))
    delete_repo_points(owner, repo)
    total = 0
    count = len(files)
    for i, f in enumerate(files, 1):
        path = f["path"]
        try:
            code = fetch_file(owner, repo, sha, path)
            chunks = parse_chunks(path, code)
            if chunks:
                texts = [f"{c['path']} | {c['name']}\n{c['text'][:1500]}" for c in chunks]
                vectors = embed(texts)
                points = [
                    PointStruct(
                        id=str(uuid.uuid4()),
                        vector=v,
                        payload={**c, "repo": f"{owner}/{repo}", "sha": sha, "language": c["path"].rsplit(".", 1)[-1]},
                    )
                    for c, v in zip(chunks, vectors)
                ]
                client.upsert(COLLECTION, points)
                total += len(points)
                print(f"[{i}/{count}] {path} -> {len(points)} chunks")
        except Exception as e:
            print(f"skip {path}: {e}")
        if progress is not None:
            progress(i, count, path)
    print(f"Done. {total} chunks indexed @ {sha[:7]}")
    return {"sha": sha, "chunks": total}

if __name__ == "__main__":
    index_repo(sys.argv[1], sys.argv[2])
