"""
Hierarchical (coarse-to-fine) retriever.

Legal/regulatory documents are deeply structured: document -> chapter ->
section -> subsection. An answer is usually concentrated in one part of that
tree and often spans adjacent subsections. A flat top-k vector search ignores
this. This retriever exploits the hierarchy in three modular stages:

  1. COARSE POOL — embed the query once, pull a broad candidate pool.

  2. MULTI-LEVEL FILTERING (modular) — filter the pool down the hierarchy:
     keep the top documents, then the top chapters within them, then the top
     sections within those. The levels (and how many to keep at each) are fully
     configurable; drop or reorder them in ``thresholds.yaml -> hierarchical.levels``.

  3. EXPANSION — two independent, configurable mechanisms:
       * SIBLING expansion: per surviving section, run a metadata-filtered query
         to surface relevant subsections the flat pool missed.
       * NEIGHBOUR expansion: for a hit whose relevance is *medium* (not clearly
         answered, not clearly irrelevant), score its reading-order neighbours
         (prev/next, up to N hops) and splice the contiguous ones that clear a
         moderate threshold into the hit (standard continuation). High-scoring
         hits already contain the answer; very low ones don't, so neither is
         expanded. All three thresholds are RATIOS of the mean score of this
         query's hits (not fixed cosine values), and a neighbour that is itself
         one of the hits ends the continuation, so no text is duplicated.

All scoring/grouping/decision logic lives in ``hierarchical_ops`` as pure
functions; this class only adds the embedder/Pinecone I/O.

Config — switches in pipeline.yaml, numbers in thresholds.yaml (-> hierarchical):
    pool_factor, min_pool_size : broad pool = max(pool_factor * top_k, min_pool_size)
    count_bonus          : weight on a group's mean member score when ranking
    level_bonus          : score bonus added to chunks in a kept group (decays by rank)
    levels               : ordered list of {field, top_n} (outermost first)
    expand_siblings      : run filtered per-group queries            (pipeline.yaml)
    sibling_level        : metadata level siblings are grouped on    (pipeline.yaml)
    siblings_per_section : cap on siblings pulled per group
    expand_neighbors     : enable neighbour expansion                (pipeline.yaml)
    neighbor_high_ratio  : hit >= ratio * mean -> answer already present, skip
    neighbor_low_ratio   : hit <= ratio * mean -> answer absent, skip
    neighbor_moderate_ratio : neighbour cosine must be >= ratio * mean to be spliced
    neighbor_max_hops    : expand at most this many neighbours each side (prev/next)
"""

import logging
from typing import Any, Dict, List, Optional

from system.config.settings import setting
from system.core.registry import EMBEDDERS, RETRIEVERS

from .base import BaseRetriever
from ..local_chunks import LocalChunkStore
from .hierarchical_ops import (
    apply_levels,
    build_continuation,
    classify_relevance,
    cosine,
    group_by,
    rank_groups,
    relative_thresholds,
    select_passing_neighbors,
    sibling_filter,
)
# Back-compat re-exports (older imports / docs referenced these names).
from .hierarchical_ops import (  # noqa: F401
    apply_hierarchy,
    group_by_section,
    rank_sections,
    section_key,
)

logger = logging.getLogger("HierarchicalRetriever")

@RETRIEVERS.register("hierarchical")
class HierarchicalRetriever(BaseRetriever):
    """Coarse-to-fine, structure-aware dense retriever with sibling + neighbour expansion."""

    def __init__(
        self,
        embedder_name: Optional[str] = None,
        chunker: Optional[str] = None,
        local_store: Optional[LocalChunkStore] = None,
    ):
        h = "hierarchical."
        self.pool_factor = int(setting(h + "pool_factor"))
        self.min_pool_size = int(setting(h + "min_pool_size"))
        self.count_bonus = float(setting(h + "count_bonus"))
        self.level_bonus = float(setting(h + "level_bonus"))
        self.levels = list(setting(h + "levels"))

        # Sibling expansion
        self.expand_siblings = bool(setting(h + "expand_siblings"))
        self.sibling_level = str(setting(h + "sibling_level"))
        self.siblings_per_section = int(setting(h + "siblings_per_section"))

        # Neighbour expansion — thresholds are ratios of the mean hit score.
        self.expand_neighbors = bool(setting(h + "expand_neighbors"))
        self.neighbor_high_ratio = float(setting(h + "neighbor_high_ratio"))
        self.neighbor_low_ratio = float(setting(h + "neighbor_low_ratio"))
        self.neighbor_moderate_ratio = float(setting(h + "neighbor_moderate_ratio"))
        self.neighbor_max_hops = int(setting(h + "neighbor_max_hops"))

        self._embedder = None
        self.local_store = local_store or LocalChunkStore(chunker=chunker)
        if embedder_name:
            self._embedder = EMBEDDERS.build(embedder_name)
            self._embedder.initialize_db()

    def set_embedder(self, embedder) -> None:
        self._embedder = embedder

    # ------------------------------------------------------------------
    def _matches_to_dicts(self, result) -> List[Dict[str, Any]]:
        out = []
        matches = getattr(result, "matches", None)
        if matches is None and isinstance(result, dict):
            matches = result.get("matches", [])
        for match in matches or []:
            metadata = getattr(match, "metadata", None)
            match_id = getattr(match, "id", None)
            score = getattr(match, "score", None)
            if isinstance(match, dict):
                metadata = match.get("metadata", metadata)
                match_id = match.get("id", match_id)
                score = match.get("score", score)
            entry = dict(metadata or {})
            entry["id"] = match_id or entry.get("id", "")
            entry["score"] = float(score or 0.0)
            out.append(entry)
        return self.local_store.enrich_many(out)

    # ------------------------------------------------------------------
    # Sibling expansion (modular)
    # ------------------------------------------------------------------
    def _expand_siblings(self, query_vec, pool, top_keys) -> List[Dict[str, Any]]:
        """Pull missed subsections from each surviving group via a filtered query."""
        added: List[Dict[str, Any]] = []
        seen_ids = {c.get("id") for c in pool if c.get("id")}
        for key in top_keys:
            filters = sibling_filter(key, self.sibling_level)
            if not filters:
                continue
            try:
                sibs = self._matches_to_dicts(
                    self._embedder.search_by_vector(
                        query_vec,
                        top_k=self.siblings_per_section,
                        filters=filters,
                    )
                )
            except Exception as e:
                logger.debug(f"Sibling expansion failed for {filters}: {e}")
                continue
            for s in sibs:
                sid = s.get("id")
                if sid and sid in seen_ids:
                    continue
                if sid:
                    seen_ids.add(sid)
                s["sibling_expanded"] = True
                added.append(s)
        return added

    # ------------------------------------------------------------------
    # Neighbour expansion (modular)
    # ------------------------------------------------------------------
    def _expand_one_neighbor(
        self,
        chunk: Dict[str, Any],
        query_vec,
        thresholds: Dict[str, float],
        hit_ids: set,
    ) -> Dict[str, Any]:
        """Splice contiguous, moderately-relevant prev/next chunks into a medium hit.

        ``thresholds`` are absolute cosine values derived (per query) from the
        configured ratios and the mean hit score. Walking outwards from the
        hit, a side stops at the first neighbour that is missing, that is
        itself one of this query's hits (its text is already in the results),
        or that scores below ``thresholds["moderate"]``.
        """
        base = float(chunk.get("base_score", chunk.get("score", 0.0)))
        bucket = classify_relevance(base, thresholds["high"], thresholds["low"])
        chunk["neighbor_decision"] = bucket
        chunk["neighbor_thresholds"] = {k: round(v, 4) for k, v in thresholds.items()}
        if bucket != "medium":
            return chunk

        prev_ids = list(chunk.get("prev_ids", []) or [])[: self.neighbor_max_hops]
        next_ids = list(chunk.get("next_ids", []) or [])[: self.neighbor_max_hops]
        # Only fetch up to the first neighbour that is already a hit.
        prev_ids = _until_hit(prev_ids, hit_ids)
        next_ids = _until_hit(next_ids, hit_ids)
        if not prev_ids and not next_ids:
            return chunk

        fetched = {}
        try:
            fetched = self._embedder.fetch_vectors(prev_ids + next_ids)
        except Exception as e:
            logger.debug(f"Neighbour fetch failed: {e}")
            return chunk

        def score_side(ids):
            scores, texts = [], []
            for nid in ids:
                rec = fetched.get(nid)
                if not rec:
                    break
                scores.append(cosine(query_vec, rec.get("values", [])))
                metadata = dict(rec.get("metadata", {}) or {})
                metadata["id"] = nid
                texts.append(self.local_store.enrich(metadata).get("subsection_text", ""))
            return scores, texts

        prev_scores, prev_texts = score_side(prev_ids)
        next_scores, next_texts = score_side(next_ids)

        moderate = thresholds["moderate"]
        n_prev = select_passing_neighbors(prev_scores, moderate)
        n_next = select_passing_neighbors(next_scores, moderate)
        if n_prev == 0 and n_next == 0:
            return chunk

        original = chunk.get("subsection_text", "")
        merged = build_continuation(original, prev_texts[:n_prev], next_texts[:n_next])
        out = dict(chunk)
        out["subsection_text"] = merged
        # The hit's own text, so consumers that must truncate (gap analysis)
        # can show the hit rather than its preceding neighbours.
        out["core_text"] = original
        out["neighbor_expanded"] = True
        out["neighbor_added"] = {
            "prev": prev_scores[:n_prev],
            "next": next_scores[:n_next],
            "prev_ids": prev_ids[:n_prev],
            "next_ids": next_ids[:n_next],
        }
        return out

    # ------------------------------------------------------------------
    def search(self, query: str, top_k: Optional[int] = None) -> List[Dict[str, Any]]:
        top_k = self._resolve_top_k(top_k)
        if self._embedder is None:
            raise RuntimeError(
                "HierarchicalRetriever has no embedder. Pass `embedder_name` or call `set_embedder()`."
            )

        # 1. COARSE POOL
        pool_size = max(top_k * self.pool_factor, self.min_pool_size)
        query_vec = self._embedder.embed_query(query)
        pool = self._matches_to_dicts(
            self._embedder.search_by_vector(query_vec, top_k=pool_size)
        )
        if not pool:
            return []

        # 2. SIBLING expansion — top groups at `sibling_level`, so the group
        #    key and the metadata filter built from it describe the same level.
        if self.expand_siblings:
            ranked = rank_groups(
                group_by(pool, self.sibling_level), count_bonus=self.count_bonus
            )
            keep_n = next(
                (lvl["top_n"] for lvl in self.levels if lvl["field"] == self.sibling_level),
                5,
            )
            top_keys = [k for k, _ in ranked[:keep_n]]
            pool.extend(self._expand_siblings(query_vec, pool, top_keys))

        # 3. MULTI-LEVEL FILTERING (doc -> chapter -> section, configurable)
        ordered = apply_levels(
            pool,
            levels=self.levels,
            count_bonus=self.count_bonus,
            level_bonus=self.level_bonus,
        )
        ordered = ordered[:top_k]

        # 4. NEIGHBOUR expansion on the surviving hits. Thresholds are ratios
        #    of THIS query's mean hit score (see thresholds.yaml).
        if self.expand_neighbors and ordered:
            thresholds = relative_thresholds(
                [float(c.get("base_score", c.get("score", 0.0))) for c in ordered],
                self.neighbor_high_ratio,
                self.neighbor_low_ratio,
                self.neighbor_moderate_ratio,
            )
            hit_ids = {c.get("id") for c in ordered if c.get("id")}
            ordered = [
                self._expand_one_neighbor(c, query_vec, thresholds, hit_ids)
                for c in ordered
            ]

        return ordered


def _until_hit(ids: List[str], hit_ids: set) -> List[str]:
    """Neighbour ids up to (not including) the first one that is already a hit."""
    out = []
    for nid in ids:
        if nid in hit_ids:
            break
        out.append(nid)
    return out
