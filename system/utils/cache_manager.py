"""Pickle-backed cache for reranker results, keyed by (query, doc-set) hash."""

import hashlib
import json
import logging
import pickle
from pathlib import Path
from typing import Dict, List, Optional, Union

logger = logging.getLogger("CacheManager")


class RerankCacheManager:
    """
    Saves rerank results to disk so re-running the same query+chunks combo
    is free. The hash key includes the query string, the sorted docs, top_k and model
    (so reordering chunks doesn't cause a miss, but a different chunk set does).
    """

    def __init__(self, cache_file: Union[str, Path]):
        self.file_path = Path(cache_file).resolve()
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache: Dict[str, List[Dict]] = self._load()

    def _load(self) -> Dict:
        if not self.file_path.exists():
            return {}
        try:
            with open(self.file_path, "rb") as f:
                return pickle.load(f)
        except (EOFError, pickle.UnpicklingError) as e:
            logger.warning(f"Cache file corrupted ({e}); starting fresh.")
            return {}

    def _save(self):
        with open(self.file_path, "wb") as f:
            pickle.dump(self._cache, f)

    def _key(
        self,
        query: str,
        documents: List[Dict],
        top_k: Optional[int] = None,
        model: Optional[str] = None,
    ) -> str:
        # Sort docs so the key is deterministic regardless of input order.
        # top_k and model are part of the key: a result cached for top_k=5 (or
        # another model) must not be served for a top_k=20 request.
        # Only the fields the reranker actually reads are hashed, so volatile
        # diagnostics (retrieval score, merge_rank, found_by) don't cause misses.
        docs_sorted = sorted(
            (
                [d.get("id", ""), d.get("document_summary", ""), d.get("subsection_text", "")]
                for d in documents
            ),
            key=lambda t: (t[0], t[2]),
        )
        payload = json.dumps(
            {"q": query, "d": docs_sorted, "k": top_k, "m": model},
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(
        self,
        query: str,
        documents: List[Dict],
        top_k: Optional[int] = None,
        model: Optional[str] = None,
    ) -> Optional[List[Dict]]:
        return self._cache.get(self._key(query, documents, top_k, model))

    def set(
        self,
        query: str,
        documents: List[Dict],
        results: List[Dict],
        top_k: Optional[int] = None,
        model: Optional[str] = None,
    ):
        self._cache[self._key(query, documents, top_k, model)] = results
        self._save()
