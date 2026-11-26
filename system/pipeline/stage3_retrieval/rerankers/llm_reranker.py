"""
LLM-as-reranker — use the LLM itself to score relevance of each candidate.

When it shines: niche legal language where cross-encoders trained on web data
struggle, or when the query is unusual / multi-hop. It reasons over the
full passage text rather than relying on lexical overlap.

Implementation: EVERY candidate handed in is scored. Candidates are split into
batches of `batch_size`; each batch is one LLM call returning a 0–10 score per
passage, and batches run concurrently (`max_workers`). The rubric is absolute,
so scores are comparable across batches. A passage the LLM fails to score
gets `fallback_score` (logged).

The orchestrator decides which candidates reach this reranker — fairly
interleaved across query variants, optionally capped via
`retrieval.rerank_candidates` — so this class never truncates by position.

Config (thresholds.yaml -> llm_reranker):
    batch_size        : passages per LLM call
    max_workers       : concurrent LLM calls
    max_passage_chars : per-passage character cap (must cover a fully
                        neighbour-expanded hit)
    fallback_score    : score for a passage the LLM failed to score
"""

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from system.clients.gemini import general_response
from system.config.settings import setting
from system.core.registry import RERANKERS

from .base import BaseReranker

logger = logging.getLogger("LLMReranker")

# We score a small batch at a time — keeps the prompt focused, easier to parse,
# and avoids the LLM losing track of the indices.
_BATCH_PROMPT = """You are an expert at relevance scoring for a legal document Q&A system.

Score each numbered passage on how relevant it is to the QUESTION below, on a scale of 0 to 10:
- 10 = directly and completely answers the question
- 7-9 = contains key information for the answer
- 4-6 = related but only partially useful
- 1-3 = touches the topic but unlikely to help
- 0 = irrelevant

### QUESTION
{query}

### PASSAGES
{passages}

### OUTPUT FORMAT
Output one line per passage in the form `<id>: <score>` (no other text).
Example output for 3 passages:
1: 8
2: 3
3: 6
"""

# Accepts "1: 8", "1 : 8", "1. 8", "1 - 8", "[1]: 8", "Passage 1: 8", "**1**: 8".
_SCORE_LINE = re.compile(
    r"^\W*(?:passage\s*)?\[?(\d+)\]?\W*?[:.\-=]\s*\**\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)


def parse_scores(raw: Optional[str], n: int) -> List[Optional[float]]:
    """Parse `<id>: <score>` lines into a list of n scores (None = unparsed)."""
    scores: List[Optional[float]] = [None] * n
    for line in (raw or "").splitlines():
        m = _SCORE_LINE.match(line.strip())
        if not m:
            continue
        idx = int(m.group(1)) - 1
        if 0 <= idx < n:
            try:
                scores[idx] = max(0.0, min(10.0, float(m.group(2))))
            except ValueError:
                pass
    return scores


@RERANKERS.register("llm")
class LLMReranker(BaseReranker):
    def __init__(
        self,
        batch_size: Optional[int] = None,
        max_workers: Optional[int] = None,
        max_passage_chars: Optional[int] = None,
    ):
        # Defaults: thresholds.yaml -> llm_reranker
        self.batch_size = max(1, int(batch_size or setting("llm_reranker.batch_size")))
        self.max_workers = max(1, int(max_workers or setting("llm_reranker.max_workers")))
        self.max_passage_chars = int(
            max_passage_chars or setting("llm_reranker.max_passage_chars")
        )
        self.fallback_score = float(setting("llm_reranker.fallback_score"))

    def _score_batch(self, query: str, batch: List[Dict[str, Any]]) -> List[float]:
        """Returns a 0-10 score per doc in `batch`; unparsed ones get `fallback_score`."""
        passages = []
        for i, d in enumerate(batch):
            text = self._format_doc_for_rerank(d)
            if len(text) > self.max_passage_chars:
                logger.debug(
                    f"Passage {d.get('id', '?')} truncated {len(text)} -> {self.max_passage_chars} chars"
                )
                text = text[: self.max_passage_chars]
            passages.append(f"[{i + 1}]\n{text}")
        prompt = _BATCH_PROMPT.format(query=query, passages="\n\n".join(passages))

        try:
            raw = general_response(prompt, role="llm_reranker")
        except Exception as e:  # one failed batch must not sink the whole rerank
            logger.warning(f"LLM rerank batch failed ({e}); using fallback scores")
            raw = None

        parsed = parse_scores(raw, len(batch))
        missing = [i + 1 for i, s in enumerate(parsed) if s is None]
        if missing:
            logger.warning(
                f"LLM reranker could not score passage(s) {missing} of a batch of "
                f"{len(batch)}; using fallback {self.fallback_score}"
            )
        return [self.fallback_score if s is None else s for s in parsed]

    def rerank(
        self,
        query: str,
        documents: List[Dict[str, Any]] = None,
        top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        top_k = self._resolve_top_k(top_k)
        if not documents:
            return []

        batches = [
            documents[i : i + self.batch_size]
            for i in range(0, len(documents), self.batch_size)
        ]
        logger.info(
            f"LLM reranker: scoring all {len(documents)} candidates in "
            f"{len(batches)} batch(es) of <= {self.batch_size}"
        )
        workers = min(self.max_workers, len(batches))
        if workers > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                batch_scores = list(pool.map(lambda b: self._score_batch(query, b), batches))
        else:
            batch_scores = [self._score_batch(query, b) for b in batches]
        all_scores = [s for scores in batch_scores for s in scores]

        # Stable sort: ties keep input order, which is the fair round-robin
        # order across query variants.
        scored = sorted(zip(documents, all_scores), key=lambda x: x[1], reverse=True)
        return [
            self._carry_fields(d, s / 10.0, i)
            for i, (d, s) in enumerate(scored[:top_k])
        ]
