from fastembed import TextEmbedding

MODEL_NAME = "BAAI/bge-small-en-v1.5"
VECTOR_SIZE = 384  # model badlo to ye bhi badlo
COLLECTION = "repo_bge_small"  # model badlo to naam bhi badlo

_model = TextEmbedding(model_name=MODEL_NAME)

def embed(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in _model.embed(texts)]