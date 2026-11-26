"""Base class for rerankers. Subclass and decorate with @RERANKERS.register."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from system.config.settings import setting


class BaseReranker(ABC):
    """
    A reranker takes a query and a list of candidate chunks (with metadata)
    and returns a re-ordered, possibly trimmed list. Each output dict must
    contain a `relevance_score` field.

    Contract: a reranker must SCORE EVERY candidate it is handed. It must not
    silently drop candidates by list position before scoring — the
    orchestrator already decides (fairly, across query variants) which
    candidates reach the reranker. Ties are broken by input order, which is the
    fair round-robin order from ``candidate_merge.fair_merge``.
    """

    @abstractmethod
    def rerank(
        self,
        query: str,
        documents: List[Dict[str, Any]] = None,
        top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        ...

    @staticmethod
    def _resolve_top_k(top_k: Optional[int]) -> int:
        """Default output size: thresholds.yaml -> retrieval.rerank_top_k."""
        return int(top_k if top_k is not None else setting("retrieval.rerank_top_k"))

    @staticmethod
    def _format_doc_for_rerank(doc: Dict[str, Any]) -> str:
        """Standard doc representation: doc summary + subsection text."""
        return f"{doc.get('document_summary', '')}\n{doc.get('subsection_text', '')}".strip()

    @staticmethod
    def _carry_fields(doc: Dict[str, Any], score: float, index: int) -> Dict[str, Any]:
        """Build the standard reranker output dict for one chunk.

        ``index`` is the chunk's rank in the reranker OUTPUT (0 = best), for
        every reranker.
        """
        out = {
            "id": doc.get("id", ""),
            "doc_name": doc.get("doc_name", ""),
            "document_summary": doc.get("document_summary", ""),
            "subsection_id": doc.get("subsection_id", ""),
            "subsection_text": doc.get("subsection_text", ""),
            "chapter": doc.get("chapter", ""),
            "section": doc.get("section", ""),
            "page_numbers": doc.get("page_numbers", ""),
            "relevance_score": float(score),
            "index": index,
        }
        # Carry retrieval-side diagnostics through reranking so the trace/viewer
        # can show how a chunk was produced (raw score, hierarchy ranks, and
        # whether it was sibling/neighbour expanded).
        for k in (
            "score", "base_score", "seq",
            "hier_doc_name_rank", "hier_chapter_rank", "hier_section_rank",
            "sibling_expanded", "neighbor_expanded", "neighbor_decision", "neighbor_added",
            "neighbor_thresholds", "core_text",
            # Fair-merge provenance: which variants retrieved it, and its
            # position in the merged reranker input.
            "found_by", "merge_rank",
        ):
            if k in doc:
                out[k] = doc[k]
        return out
