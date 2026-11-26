"""Voyage AI reranker."""

from typing import Any, Dict, List, Optional

from system.clients.voyage_client import get_client
from system.config.settings import VOYAGE_CACHE_FILE, get_reranker_model
from system.core.registry import RERANKERS
from system.utils.cache_manager import RerankCacheManager

from .base import BaseReranker


@RERANKERS.register("voyage")
class VoyageReranker(BaseReranker):
    def __init__(self, cache_manager: Optional[RerankCacheManager] = None):
        self.client = get_client()
        self.model = get_reranker_model("voyage")
        self.cache = cache_manager or RerankCacheManager(VOYAGE_CACHE_FILE)

    def rerank(
        self,
        query: str,
        documents: List[Dict[str, Any]] = None,
        top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        top_k = self._resolve_top_k(top_k)
        if not documents:
            return []

        cached = self.cache.get(query, documents, top_k=top_k, model=self.model)
        if cached:
            return cached

        contents = [self._format_doc_for_rerank(d) for d in documents]
        doc_map = dict(enumerate(documents))

        response = self.client.rerank(query, contents, model=self.model, top_k=top_k)

        # r.index is the position in the INPUT list; the output `index` is the
        # output rank, consistent with every other reranker.
        results = [
            self._carry_fields(doc_map[r.index], r.relevance_score, rank)
            for rank, r in enumerate(response.results)
        ]
        self.cache.set(query, documents, results, top_k=top_k, model=self.model)
        return results
