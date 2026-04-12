"""
Self-Learning module — add successful generations to ChromaDB.
Called after Runtime Tester passes.
"""

from app.agents import rag_retriever


async def learn(prompt: str, code: str, source: str = "generated") -> dict:
    """
    Add successful (prompt, code) pair to ChromaDB knowledge base.
    Returns update info.
    """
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
