import os
from functools import lru_cache
from dotenv import load_dotenv
from qdrant_client import QdrantClient

load_dotenv()

@lru_cache(maxsize=1)
def get_client() -> QdrantClient:
    return QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"))
