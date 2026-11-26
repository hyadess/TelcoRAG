"""
Fair merging of per-variant rankings into one reranker candidate list.

A query strategy (decompose / diversify / abstract / two-call follow-ups) runs
the retriever once per query variant, giving one ranked list per variant.
Those lists must be combined into a single candidate list before reranking.

Concatenating them (variant 1's list, then variant 2's, ...) is wrong: any
later cut-off — a reranker input cap, the LLM reranker's scoring budget, the
gap-analysis context window, or tie-breaking among equal scores — then favours
whichever variant happened to run first, and a sub-query's chunks can be
discarded without ever being judged. Sorting by raw retrieval score is also
wrong: cosine scores of *different* query vectors are not comparable, so one
sub-query whose wording happens to embed closer to the corpus crowds out the
others.

``fair_merge`` interleaves the lists round-robin by rank instead:

    variant A rank 1, variant B rank 1, variant C rank 1,
    variant A rank 2, variant B rank 2, ...

so the first N positions of the merged list are always shared evenly across
every variant, whatever N is. Duplicates keep their earliest position; the copy
with the highest retrieval score supplies the fields. A duplicate is the same
chunk id (two variants may neighbour-expand the same hit differently, so its
text can differ) or the same chunk text under a different id.
"""

from typing import Any, Dict, List, Optional


def _own_text(chunk: Dict[str, Any]) -> str:
    """The chunk's own text (without spliced neighbours)."""
    return chunk.get("core_text") or chunk.get("subsection_text", "") or ""


def fair_merge(
    rankings: List[List[Dict[str, Any]]],
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Round-robin merge of ranked lists, deduplicated by chunk id or own text.

    Args:
        rankings: one ranked list per query variant (index 0 = best).
        limit: optional cap on the merged length. Because the merge is
            round-robin, the cap is shared evenly across all variants.

    Returns:
        New chunk dicts (inputs are not mutated). Each carries
        ``found_by``: a list of ``[variant_index, rank]`` pairs (0-based)
        recording every ranking that retrieved it, and ``merge_rank``: its
        position in the merged list.
    """
    merged: Dict[int, Dict[str, Any]] = {}   # slot -> chunk
    slot_by_id: Dict[str, int] = {}
    slot_by_text: Dict[str, int] = {}
    order: List[int] = []
    depth = max((len(r) for r in rankings), default=0)

    for rank in range(depth):
        for v, ranking in enumerate(rankings):
            if rank >= len(ranking):
                continue
            chunk = ranking[rank]
            cid, text = chunk.get("id", "") or "", _own_text(chunk)
            if not cid and not text:
                continue
            slot = slot_by_id.get(cid) if cid else None
            if slot is None and text:
                slot = slot_by_text.get(text)
            if slot is None:
                slot = len(order)
                entry = dict(chunk)
                entry["found_by"] = [[v, rank]]
                merged[slot] = entry
                order.append(slot)
                if cid:
                    slot_by_id[cid] = slot
                if text:
                    slot_by_text[text] = slot
                continue
            existing = merged[slot]
            # Already placed: keep its (earlier) position, record the extra hit,
            # and take the higher-scoring copy's fields.
            found_by = existing["found_by"] + [[v, rank]]
            if float(chunk.get("score", 0.0)) > float(existing.get("score", 0.0)):
                entry = dict(chunk)
                entry["found_by"] = found_by
                merged[slot] = entry
            else:
                existing["found_by"] = found_by

    out = [merged[k] for k in order]
    if limit is not None and limit > 0:
        out = out[:limit]
    for i, c in enumerate(out):
        c["merge_rank"] = i
    return out
