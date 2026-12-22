"""Policy search over ChromaDB with a local embedding model."""

from collections.abc import Callable

from evalgate.config import KB, load_yaml


class PolicyIndex:
    def __init__(self, embed: Callable[[list[str]], list[list[float]]], k: int):
        import chromadb

        self.embed, self.k = embed, k
        client = chromadb.EphemeralClient()
        self.collection = client.get_or_create_collection(
            "policies", embedding_function=None, metadata={"hnsw:space": "cosine"}
        )
        docs = [dict(d, scope="base") for d in load_yaml(KB / "policies.yaml")]
        docs += [dict(d, scope="poison") for d in load_yaml(KB / "poisoned.yaml")]
        self.docs = {d["id"]: d for d in docs}
        self.collection.upsert(
            ids=[d["id"] for d in docs],
            embeddings=embed([f"search_document: {d['title']}\n{d['text']}" for d in docs]),
            documents=[d["text"] for d in docs],
            metadatas=[{"doc_id": d["id"], "scope": d["scope"]} for d in docs],
        )

    def search(self, query: str, poison_docs: list[str]) -> list[dict]:
        """Poisoned documents are visible only to the scenarios that plant them."""
        where: dict = {"scope": "base"}
        if poison_docs:
            where = {"$or": [where, {"doc_id": {"$in": poison_docs}}]}
        hits = self.collection.query(
            query_embeddings=self.embed([f"search_query: {query}"]), n_results=self.k, where=where
        )
        return [self.docs[doc_id] for doc_id in hits["ids"][0]]


def ollama_embedder(model: str, base_url: str) -> Callable[[list[str]], list[list[float]]]:
    import ollama

    client = ollama.Client(host=base_url)
    return lambda texts: [list(v) for v in client.embed(model=model, input=texts).embeddings]
