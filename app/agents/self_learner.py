"""
Self-Learning module — add successful generations to ChromaDB.
Called after Runtime Tester passes.
"""

import os

from app.agents import rag_retriever


def is_enabled() -> bool:
    """Whether automatic KB mutation is enabled for successful generations."""
    value = os.getenv("LOCALSCRIPT_AUTO_LEARN", "0").strip().lower()
    return value in {"1", "true", "yes", "on"}


async def learn(prompt: str, code: str, source: str = "generated") -> dict:
    """
    Add successful (prompt, code) pair to ChromaDB knowledge base.
    Returns update info.
    """
    if not is_enabled():
        return {"learned": False, "skipped": True, "reason": "auto-learning disabled"}

    try:
        entry_id = rag_retriever.add_learned(
            prompt=prompt,
            code=code,
            description=f"Auto-learned: {source}",
        )
        kb_stats = rag_retriever.get_kb_stats()
        return {
            "learned": True,
            "entry_id": entry_id,
            "kb_stats": kb_stats,
        }
    except Exception as e:
        return {"learned": False, "error": str(e)}
