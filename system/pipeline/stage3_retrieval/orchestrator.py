"""
Stage 3 orchestrator — the end-to-end retrieval pipeline.

Single-call flow per query:
  1. Reformulate via the chosen operator (1..N query variants).
  2. Run the chosen retriever for each variant; one ranked list per variant.
  3. FAIR MERGE: interleave the per-variant lists round-robin by rank and
     dedupe by subsection_text (see ``candidate_merge.fair_merge``), so every
     sub-query is equally represented at the top of the candidate list. An
     optional cap (``retrieval.rerank_candidates``) is applied to this list,
     and is therefore shared evenly across all variants.
  4. Rerank the merged candidates against the MAIN query (every reranker
     scores every candidate it is handed).
  5. Apply configured post-processing (dedupe / filter / MMR).

Two-call (corrective) flow, enabled via pipeline.yaml -> two_call.enabled:
  1-3. Run round 1 exactly as above to get a fairly merged candidate set.
  4.   Ask the gap-analysis LLM whether those candidates cover the MAIN query
       (it sees the head of the fair merge, i.e. top hits of every variant).
  5.   If not, run a second retrieval round on the LLM's follow-up queries
       (themselves reformulated, so multi-query operators fan out again). Round
       2's ranked lists join round 1's, and the candidate list is re-built by
       fair merge over ALL lists, so follow-up hits are interleaved with round 1
       rather than appended at the end. Then rerank against the MAIN query.

Every step is recorded into a ``QueryTrace`` so a run can be saved as one JSON
and inspected later. ``process_query`` returns that trace (use ``.final_chunks``
for generation); ``retrieve`` is a thin wrapper returning just the chunks.

Construct one ``RetrievalPipeline`` and reuse it across many queries.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from system.config.settings import (
    SETTINGS,
    chunk_namespace,
    get_chunker_name,
    resolved_models,
    setting,
)
from system.core.registry import (
    EMBEDDERS,
    QUERY_STRATEGIES,
    RERANKERS,
    RETRIEVERS,
    discover_plugins,
)

from .candidate_merge import fair_merge
from .post_processing import run_post_processing
from .refinement import analyze_gap
from ..tracing import QueryTrace

logger = logging.getLogger("RetrievalPipeline")


class RetrievalPipeline:
    """End-to-end retrieval orchestrator. Reads strategy from pipeline.yaml."""

    def __init__(
        self,
        embedder_name: Optional[str] = None,
        query_strategy: Optional[str] = None,
        retriever_name: Optional[str] = None,
        reranker_name: Optional[str] = None,
        chunker_name: Optional[str] = None,
        two_call: Optional[bool] = None,
    ):
        discover_plugins()
        cfg = SETTINGS.pipeline

        self.embedder_name = embedder_name or cfg["embedder"]
        self.query_strategy_name = query_strategy or cfg["query_strategy"]
        self.retriever_name = retriever_name or cfg["retriever"]
        self.reranker_name = reranker_name or cfg["reranker"]
        self.chunker_name = (chunker_name or get_chunker_name()).strip().lower()

        # Two-call config
        self.two_call_enabled = (
            bool(setting("two_call.enabled")) if two_call is None else bool(two_call)
        )
        self.two_call_max_rounds = int(setting("two_call.max_rounds"))  # extra rounds after round 1

        # Build embedder once, pointed at this chunker's namespace.
        self.embedder = EMBEDDERS.build(self.embedder_name)
        self.embedder.set_namespace(chunk_namespace(self.chunker_name))
        self.embedder.initialize_db()

        self.retriever = RETRIEVERS.build(self.retriever_name, chunker=self.chunker_name)
        if hasattr(self.retriever, "set_embedder"):
            self.retriever.set_embedder(self.embedder)

        self.query_strategy = QUERY_STRATEGIES.build(self.query_strategy_name)
        self.reranker = RERANKERS.build(self.reranker_name)

        self.post_steps: List[str] = cfg.get("post_processing", [])
        # All numbers: thresholds.yaml -> retrieval
        self.relevance_threshold = float(setting("retrieval.relevance_threshold"))
        # Optional cap on how many fairly-merged candidates reach the reranker
        # (None / 0 = all). Shared evenly across query variants by fair_merge.
        cap = setting("retrieval.rerank_candidates")
        self.rerank_candidates = int(cap) if cap else None
        self.mmr_lambda = float(setting("retrieval.mmr_lambda"))
        mmr_k = setting("retrieval.mmr_top_k")
        self.mmr_top_k = int(mmr_k) if mmr_k else None

        logger.info(
            f"Pipeline ready: embedder={self.embedder_name}, chunker={self.chunker_name}, "
            f"query={self.query_strategy_name}, retriever={self.retriever_name}, "
            f"reranker={self.reranker_name}, two_call={self.two_call_enabled}, post={self.post_steps}"
        )

    # ---------- config snapshot (for the run recorder) ----------
    def config_snapshot(self) -> Dict[str, Any]:
        return {
            "embedder": self.embedder_name,
            "chunker": self.chunker_name,
            "query_strategy": self.query_strategy_name,
            "retriever": self.retriever_name,
            "reranker": self.reranker_name,
            "two_call_enabled": self.two_call_enabled,
            "two_call_max_rounds": self.two_call_max_rounds,
            "post_processing": list(self.post_steps),
            "retrieval": dict(SETTINGS.pipeline.get("retrieval", {})),
            "llm_reranker": dict(SETTINGS.pipeline.get("llm_reranker", {}) or {}),
            "hierarchical": dict(SETTINGS.pipeline.get("hierarchical", {})),
            # Exact models used by this run (from models.yaml), for traceability.
            "models": resolved_models(self.embedder_name, self.reranker_name),
        }

    # ---------- one round: reformulate -> retrieve -> record ----------
    def _retrieve_round(
        self,
        query: str,
        retrieval_top_k: int,
        record: List[Dict[str, Any]],
        rankings: Optional[List[List[Dict[str, Any]]]] = None,
    ) -> List[Dict[str, Any]]:
        """Reformulate `query`, retrieve each variant, append per-variant records.

        Returns the accumulated candidate chunks for this round.
        """
        reformulated = self.query_strategy.reformulate(query)
        candidates: List[Dict[str, Any]] = []
        for q in reformulated.queries:
            results = self.retriever.search(q, top_k=retrieval_top_k)
            record.append({"variant_query": q, "n_results": len(results), "results": results})
            if rankings is not None:
                rankings.append(results)
            candidates.extend(results)
        return candidates

    # ---------- main API ----------
    def process_query(
        self,
        query: str,
        retrieval_top_k: Optional[int] = None,
        rerank_top_k: Optional[int] = None,
    ) -> QueryTrace:
        # Defaults: thresholds.yaml -> retrieval.top_k / retrieval.rerank_top_k
        if retrieval_top_k is None:
            retrieval_top_k = int(setting("retrieval.top_k"))
        if rerank_top_k is None:
            rerank_top_k = int(setting("retrieval.rerank_top_k"))
        t0 = time.time()
        trace = QueryTrace(query=query, two_call_enabled=self.two_call_enabled)

        # --- Round 1 ---
        round1_records: List[Dict[str, Any]] = []
        rankings: List[List[Dict[str, Any]]] = []
        raw = self._retrieve_round(
            query, retrieval_top_k, round1_records, rankings=rankings
        )
        trace.round1_variants = round1_records
        trace.reformulated_queries = [r["variant_query"] for r in round1_records]
        trace.merged_candidates = len(raw)

        # Round-robin across variants so no sub-query is starved downstream.
        candidates = fair_merge(rankings)
        trace.deduped_candidates = len(candidates)
        logger.info(
            f"Round 1: {trace.merged_candidates} candidates from {len(rankings)} "
            f"variant(s) -> {len(candidates)} unique (fair-merged)"
        )

        # --- Two-call: gap analysis + round 2 (against the MAIN query) ---
        if self.two_call_enabled and candidates:
            rounds_done = 0
            current = candidates
            while rounds_done < self.two_call_max_rounds:
                # `current` is fair-merged, so the gap analysis sees the top
                # hits of every variant, not just the first sub-query's.
                gap = analyze_gap(query, current)
                trace.gap_analysis = gap.model_dump()
                logger.info(
                    f"Gap analysis: sufficient={gap.sufficient} "
                    f"followups={gap.followup_queries}"
                )
                if gap.sufficient or not gap.followup_queries:
                    break

                before = len(current)
                for fq in gap.followup_queries:
                    r2_records: List[Dict[str, Any]] = []
                    self._retrieve_round(
                        fq, retrieval_top_k, r2_records, rankings=rankings
                    )
                    trace.round2_variants.extend(r2_records)
                # Rebuild from ALL rankings (round 1 + round 2) so follow-up
                # hits are interleaved, not appended after round 1.
                current = fair_merge(rankings)
                trace.round2_added = len(current) - before
                rounds_done += 1
            candidates = current

        if not candidates:
            trace.elapsed_seconds = time.time() - t0
            return trace

        # --- Optional, fairly-shared cap on reranker input ---
        if self.rerank_candidates and len(candidates) > self.rerank_candidates:
            candidates = fair_merge(rankings, limit=self.rerank_candidates)
        trace.rerank_input = len(candidates)
        logger.info(f"Reranker input: {len(candidates)} candidates")

        # --- Rerank against the MAIN query ---
        if hasattr(self.reranker, "rerank_multi"):
            reranked = self.reranker.rerank_multi(rankings, top_k=rerank_top_k)
        else:
            reranked = self.reranker.rerank(query, candidates, top_k=rerank_top_k)
        trace.reranked_chunks = reranked
        logger.info(f"Reranker produced {len(reranked)} chunks")

        # --- Post-processing ---
        final = run_post_processing(
            reranked,
            steps=self.post_steps,
            relevance_threshold=self.relevance_threshold,
            mmr_lambda=self.mmr_lambda,
            mmr_top_k=self.mmr_top_k,
        )
        trace.final_chunks = final
        trace.elapsed_seconds = time.time() - t0
        return trace

    def retrieve(
        self,
        query: str,
        retrieval_top_k: Optional[int] = None,
        rerank_top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Convenience wrapper: return only the final chunks."""
        return self.process_query(query, retrieval_top_k, rerank_top_k).final_chunks
