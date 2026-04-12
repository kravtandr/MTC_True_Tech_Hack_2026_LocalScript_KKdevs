"""
Agent 2: RAG Retriever — ChromaDB + sentence-transformers.
Returns top-2 similar examples with cosine similarity scores.
Also handles self-learning: adding successful generations to KB.
"""

import hashlib
import os
from typing import Optional

import chromadb
from chromadb.utils import embedding_functions

from app.knowledge.examples import EXAMPLES

CHROMA_PATH = os.getenv("CHROMA_PATH", "/data/chroma")
COLLECTION_NAME = "localscript_examples"
MODEL_NAME = "all-MiniLM-L6-v2"

_client: Optional[chromadb.Client] = None
_collection = None
_embed_fn = None


def _get_collection():
    global _client, _collection, _embed_fn

    if _collection is not None:
        return _collection

    _embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name=MODEL_NAME
    )

    _client = chromadb.PersistentClient(path=CHROMA_PATH)
    _collection = _client.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=_embed_fn,
        metadata={"hnsw:space": "cosine"},
    )

    # Upsert seed examples — adds new ones, skips already-existing IDs.
    # This ensures new examples added to EXAMPLES are picked up on restart
    # without wiping user-learned entries.
    _seed_examples()

    return _collection


def _seed_examples():
    """Upsert all EXAMPLES into ChromaDB (add new, skip existing)."""
    collection = _collection

    # Fetch existing seed IDs to avoid re-embedding unchanged entries
    existing = collection.get(ids=[ex["id"] for ex in EXAMPLES])
    existing_ids = set(existing["ids"])

    ids = []
    documents = []
    metadatas = []

    for ex in EXAMPLES:
        if ex["id"] in existing_ids:
            continue  # already seeded — skip
        ids.append(ex["id"])
        # Combine prompt + tags for better semantic matching
        doc = ex["prompt"] + " " + " ".join(ex.get("tags", []))
        documents.append(doc)
        metadatas.append({
            "code": ex["code"],
            "description": ex["description"],
            "source": "seed",
            "context": ex.get("context", "{}"),
        })

    if ids:
        collection.add(ids=ids, documents=documents, metadatas=metadatas)


def retrieve(prompt: str, n_results: int = 2) -> list[dict]:
    """
    Find most similar examples for the given prompt.
    Returns list of {code, description, similarity, source}.
    """
    collection = _get_collection()

    if collection.count() == 0:
        return []

    results = collection.query(
        query_texts=[prompt],
        n_results=min(n_results, collection.count()),
        include=["documents", "metadatas", "distances"],
    )

    output = []
    if results and results["metadatas"]:
        for i, meta in enumerate(results["metadatas"][0]):
            distance = results["distances"][0][i] if results["distances"] else 1.0
            # ChromaDB cosine distance: 0 = identical, 2 = opposite
            # Convert to similarity: 1 - distance/2
            similarity = max(0.0, 1.0 - distance / 2.0)
            output.append({
                "code": meta.get("code", ""),
                "description": meta.get("description", ""),
                "document": results["documents"][0][i],
                "similarity": round(similarity, 4),
                "source": meta.get("source", "seed"),
                "context": meta.get("context", "{}"),
            })

    return output


def add_learned(prompt: str, code: str, description: str = "generated") -> str:
    """
    Self-learning: add successful generation to ChromaDB.
    Returns the new entry ID.
    """
    collection = _get_collection()

    entry_id = "learned_" + hashlib.md5(prompt.encode()).hexdigest()[:12]

    # Check if already exists
    existing = collection.get(ids=[entry_id])
    if existing["ids"]:
        return entry_id

    collection.add(
        ids=[entry_id],
        documents=[prompt],
        metadatas=[{
            "code": code,
            "description": description,
            "source": "learned",
            "context": "{}",
        }],
    )
    return entry_id


def delete_learned() -> int:
    """
    Delete all user-saved (learned) entries from ChromaDB.
    Seed examples are preserved.
    Returns number of deleted entries.
    """
    collection = _get_collection()
    results = collection.get(include=["metadatas"])
    ids_to_delete = [
        entry_id
        for entry_id, meta in zip(results["ids"], results["metadatas"])
        if meta.get("source") == "learned"
    ]
    if ids_to_delete:
        collection.delete(ids=ids_to_delete)
    return len(ids_to_delete)


def get_kb_stats() -> dict:
    """Return knowledge base statistics."""
    collection = _get_collection()
    total = collection.count()
    results = collection.get(include=["metadatas"])
    seeded = sum(1 for m in results["metadatas"] if m.get("source") == "seed")
    learned = sum(1 for m in results["metadatas"] if m.get("source") == "learned")
    return {"total": total, "seeded": seeded, "learned": learned}
