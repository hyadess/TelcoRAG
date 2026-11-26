"""Cohere reranker."""

from typing import Any, Dict, List, Optional

from system.clients.cohere_client import get_client
from system.config.settings import COHERE_CACHE_FILE, get_reranker_model
from system.core.registry import RERANKERS
from system.utils.cache_manager import RerankCacheManager

from .base import BaseReranker


@RERANKERS.register("cohere")
class CohereReranker(BaseReranker):
    def __init__(self, cache_manager: Optional[RerankCacheManager] = None):
        self.client = get_client()
        self.model = get_reranker_model("cohere")
        self.cache = cache_manager or RerankCacheManager(COHERE_CACHE_FILE)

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

        response = self.client.rerank(
            model=self.model,
            query=query,
            documents=contents,
            top_n=top_k,
        )

        # r.index is the position in the INPUT list; the output `index` is the
        # output rank, consistent with every other reranker.
        results = [
            self._carry_fields(doc_map[r.index], r.relevance_score, rank)
            for rank, r in enumerate(response.results)
        ]
        self.cache.set(query, documents, results, top_k=top_k, model=self.model)
        return results
