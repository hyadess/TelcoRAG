"""Passthrough reranker — no reranking; keep the candidate order, return top_k."""

from typing import Any, Dict, List, Optional

from system.core.registry import RERANKERS

from .base import BaseReranker


@RERANKERS.register("none")
class NoneReranker(BaseReranker):
    """Useful as a baseline to measure reranker impact.

    Keeps the INPUT order. For a single query variant that is the retriever's
    own ranking. For multiple variants (decompose / diversify / two-call) it is
    the fair round-robin merge, so the top_k slots are shared across every
    variant.

    It deliberately does NOT re-sort by raw retrieval `score`: similarity
    scores from different query vectors are not comparable, so a global sort
    lets whichever sub-query embeds closest to the corpus take every slot.
    `relevance_score` is still the chunk's own retrieval score.
    """

    def rerank(
        self,
        query: str,
        documents: List[Dict[str, Any]] = None,
        top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        top_k = self._resolve_top_k(top_k)
        if not documents:
            return []
        return [
            self._carry_fields(d, d.get("score", 0.0), i)
            for i, d in enumerate(documents[:top_k])
        ]
