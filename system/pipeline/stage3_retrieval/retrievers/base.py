"""
Base class for retrievers.

A retriever takes a query string and returns a list of metadata dicts, each
with at least a `score` field. The retrieval pipeline fans out across query
variants, calls one retriever per variant, then merges and dedupes.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from system.config.settings import setting


class BaseRetriever(ABC):
    """All retrievers (vector, BM25, hybrid) implement this interface."""

    @staticmethod
    def _resolve_top_k(top_k: Optional[int]) -> int:
        """Default: thresholds.yaml -> retrieval.top_k."""
        return int(top_k if top_k is not None else setting("retrieval.top_k"))

    @abstractmethod
    def search(self, query: str, top_k: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Returns a list of metadata dicts, ordered by score descending.
        Each dict should contain the chunk's metadata fields plus a `score` field.
        """
        ...
