"""
Offline smoke test — no network, no API keys.

Stubs the vendor SDKs so the whole plugin graph imports, then asserts the new
design:

  - registries: single `baseline` chunker; four reformulation operators
    (decompose / diversify / abstract / hyde) + the `simple` control;
    `hierarchical` retriever.
  - baseline chunker: dense embed text = headers + summary + subsection;
    BM25 corpus text = subsection text only (no enrichment).
  - chunk sequencing: seq / prev_ids / next_ids assigned in reading order.
  - BM25 index tokenizes the chunker-provided bm25_text.
  - hierarchical_ops: multi-level (doc -> chapter -> section) filtering;
    neighbour-expansion decision helpers (classify / select / continuation / cosine).
  - HierarchicalRetriever: sibling + neighbour expansion end-to-end against a
    fake embedder.
  - two-call gap analysis degrades gracefully to "sufficient" without an LLM.

Run:  python tests_offline.py
"""

# SDK stubs must be installed before application imports.
# ruff: noqa: E402

import sys
import types

PROJECT_ROOT = __import__("pathlib").Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))


# --- stub heavy vendor SDKs ------------------------------------------------
class _AnyMeta(type):
    def __getattr__(cls, _name):
        return _Any


class _Any(metaclass=_AnyMeta):
    def __init__(self, *a, **k): pass
    def __getattr__(self, _): return _Any
    def __call__(self, *a, **k): return _Any()


def _stub(name):
    m = types.ModuleType(name)
    m.__getattr__ = lambda _n: _Any
    sys.modules[name] = m
    return m


for _name in [
    "dotenv", "google", "google.genai", "openai", "cohere",
    "voyageai", "perplexityai", "pinecone", "llama_cloud_services",
]:
    _stub(_name)
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None


# --- imports ---------------------------------------------------------------
from system.core.registry import CHUNKERS, QUERY_STRATEGIES, RERANKERS, RETRIEVERS, discover_plugins
from system.core.schemas import AnswerCorrectnessScore, GapAnalysis
from system.clients.llm_retry import LLMRetryPolicy, call_with_retry
from system.pipeline.stage2_indexing.bm25_index import BM25Index
from system.pipeline.stage2_indexing.sequencing import assign_neighbors
from system.pipeline.stage3_retrieval.refinement import analyze_gap
from system.pipeline.stage3_retrieval.retrievers.hierarchical_ops import (
    apply_levels, build_continuation, classify_relevance, cosine,
    group_by, level_key, rank_groups, select_passing_neighbors,
)

PASS, FAIL = 0, 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}")


print("== service clients ==")
import system.clients.cohere_client as cohere_client
import system.clients.voyage_client as voyage_client

cohere_client._client = object()
voyage_client._client = object()
check("Cohere get_client returns the cached client",
      cohere_client.get_client() is cohere_client._client)
check("Voyage get_client returns the cached client",
      voyage_client.get_client() is voyage_client._client)
check("correctness schema has no duplicate completeness/relevance fields",
      set(AnswerCorrectnessScore.model_fields) == {"reasoning", "correctness", "factual_errors"})

retry_attempts = []


def fail_once_then_succeed():
    retry_attempts.append(1)
    if len(retry_attempts) == 1:
        raise TimeoutError("simulated provider timeout")
    return "ok"


retry_result = call_with_retry(
    fail_once_then_succeed,
    operation="offline retry test",
    logger=__import__("logging").getLogger("OfflineTest"),
    policy=LLMRetryPolicy(timeout_seconds=180, max_attempts=2),
)
check("LLM failures are retried once", retry_result == "ok" and len(retry_attempts) == 2)
check("default LLM timeout is three minutes",
      LLMRetryPolicy().timeout_seconds == 180)

print("== rerankers ==")
discover_plugins()
passthrough = RERANKERS.build("none")
reranked = passthrough.rerank(
    "q", [{"id": "chunk-1", "subsection_text": "text", "score": 0.8}], top_k=1
)
check("reranking preserves stable chunk ids", reranked[0]["id"] == "chunk-1")
rrf = RERANKERS.build("rrf", k=60)
fused = rrf.rerank_multi(
    [
        [{"id": "shared", "subsection_text": "shared"}, {"id": "a", "subsection_text": "a"}],
        [{"id": "shared", "subsection_text": "shared"}, {"id": "b", "subsection_text": "b"}],
    ],
    top_k=3,
)
check("multi-query RRF rewards documents found by both rankings", fused[0]["id"] == "shared")


SUB = {
    "document_name": "Telecom Act",
    "document_summary": "An act regulating telecom.",
    "chapter": "Chapter II",
    "section": "Licensing",
    "subsection_id": "4.05",
    "subsection_text": "The Licensee shall pay an annual fee within thirty days.",
    "page_numbers": [12],
}

print("== registry ==")
discover_plugins()
check("single baseline chunker", set(CHUNKERS.list()) == {"baseline"})
check("four operators + simple registered",
      set(QUERY_STRATEGIES.list()) == {"simple", "decompose", "diversify", "abstract", "hyde"})
check("hierarchical retriever registered", "hierarchical" in RETRIEVERS.list())

print("== baseline chunker (no enrichment) ==")
chunker = CHUNKERS.build("baseline")
c = chunker.process_subsection(SUB)[0]
check("embed text has summary + headers + subsection",
      "An act regulating telecom." in c["text"]
      and "Chapter: Chapter II" in c["text"]
      and SUB["subsection_text"] in c["text"])
check("bm25_text == subsection only", c["metadata"]["bm25_text"].strip() == SUB["subsection_text"])
check("no enrichment fields in metadata",
      not any(k in c["metadata"] for k in ("defined_terms", "cross_references", "key_facts")))

print("== chunk sequencing ==")
chunks = [
    {"id": "a", "metadata": {"doc_name": "D"}},
    {"id": "b", "metadata": {"doc_name": "D"}},
    {"id": "c", "metadata": {"doc_name": "D"}},
    {"id": "z", "metadata": {"doc_name": "OTHER"}},
]
assign_neighbors(chunks, window=2)
mb = chunks[1]["metadata"]
check("seq assigned in order", [c["metadata"]["seq"] for c in chunks[:3]] == [0, 1, 2])
check("prev_ids nearest-first", mb["prev_ids"] == ["a"])
check("next_ids nearest-first (window 2)", chunks[0]["metadata"]["next_ids"] == ["b", "c"])
check("neighbours don't cross documents", chunks[3]["metadata"]["prev_ids"] == [])

print("== BM25 uses bm25_text ==")
fillers = [
    {"id": "f1", "metadata": {"bm25_text": "penalty schedule and revocation terms",
                              "subsection_text": "penalty schedule and revocation terms"}},
    {"id": "f2", "metadata": {"bm25_text": "spectrum allocation and bandwidth planning",
                              "subsection_text": "spectrum allocation and bandwidth planning"}},
]
idx = BM25Index()
idx.build([c] + fillers)
res = idx.search("annual fee Licensee", top_k=3)
check("BM25 finds the chunk via subsection tokens",
      len(res) >= 1 and res[0]["subsection_text"] == SUB["subsection_text"])

print("== hierarchical_ops: multi-level filtering ==")
cands = [
    {"id": "1", "doc_name": "D1", "chapter": "C1", "section": "Licensing", "score": 0.9, "subsection_text": "x"},
    {"id": "2", "doc_name": "D1", "chapter": "C1", "section": "Licensing", "score": 0.7, "subsection_text": "y"},
    {"id": "3", "doc_name": "D1", "chapter": "C1", "section": "Penalties", "score": 0.6, "subsection_text": "z"},
    {"id": "4", "doc_name": "D1", "chapter": "C2", "section": "Misc", "score": 0.2, "subsection_text": "w"},
    {"id": "5", "doc_name": "D2", "chapter": "CX", "section": "Other", "score": 0.15, "subsection_text": "q"},
]
check("level_key qualifies section by parents",
      level_key(cands[0], "section") == ("D1", "C1", "Licensing"))
ranked = rank_groups(group_by(cands, "section"))
check("Licensing section ranks first", ranked[0][0][-1] == "Licensing")
out = apply_levels(
    [dict(c) for c in cands],
    levels=[{"field": "doc_name", "top_n": 1}, {"field": "chapter", "top_n": 1}, {"field": "section", "top_n": 1}],
)
kept = {c["section"] for c in out}
check("doc->chapter->section keeps only top path (Licensing)", kept == {"Licensing"})
check("base_score preserved before boost", all("base_score" in c for c in out))
check("section bonus boosts top score above raw", out[0]["score"] > out[0]["base_score"])

print("== hierarchical_ops: neighbour-expansion helpers ==")
check("classify high", classify_relevance(0.9, 0.65, 0.30) == "high")
check("classify low", classify_relevance(0.2, 0.65, 0.30) == "low")
check("classify medium", classify_relevance(0.5, 0.65, 0.30) == "medium")
check("select stops at first failure", select_passing_neighbors([0.8, 0.2, 0.9], 0.4) == 1)
check("cosine of identical vecs ~1", abs(cosine([1.0, 0.0], [1.0, 0.0]) - 1.0) < 1e-9)
check("cosine of orthogonal ~0", abs(cosine([1.0, 0.0], [0.0, 1.0])) < 1e-9)
check("build_continuation orders prev2,prev1,actual,next1",
      build_continuation("ACT", ["p1", "p2"], ["n1"]) == "p2\n\np1\n\nACT\n\nn1")

print("== HierarchicalRetriever: sibling + neighbour expansion ==")
from system.pipeline.stage3_retrieval.retrievers.hierarchical import HierarchicalRetriever


class FakeEmbedder:
    """Deterministic stand-in: query=[1,0]; neighbour p1 aligned, n1 orthogonal."""
    def initialize_db(self): pass
    def set_namespace(self, ns): pass
    def embed_query(self, q): return [1.0, 0.0]

    def search_by_vector(self, vec, top_k=5, filters=None):
        if filters:  # sibling expansion -> no extra siblings
            return {"matches": []}
        return {"matches": [{
            "id": "hit",
            "score": 0.50,  # medium -> triggers neighbour expansion
            "metadata": {
                "id": "hit", "doc_name": "D", "chapter": "C", "section": "S",
                "subsection_id": "2.0", "subsection_text": "ACTUAL",
                "prev_ids": ["p1"], "next_ids": ["n1"],
            },
        }]}

    def fetch_vectors(self, ids):
        table = {
            "p1": {"values": [1.0, 0.0], "metadata": {"subsection_text": "PREV1"}},
            "n1": {"values": [0.0, 1.0], "metadata": {"subsection_text": "NEXT1"}},
        }
        return {i: table[i] for i in ids if i in table}


retr = HierarchicalRetriever()
retr.set_embedder(FakeEmbedder())
results = retr.search("any query", top_k=10)
check("returns the hit", len(results) == 1)
hit = results[0]
check("medium hit flagged neighbour_expanded", hit.get("neighbor_expanded") is True)
check("aligned prev neighbour spliced in", "PREV1" in hit["subsection_text"])
check("orthogonal next neighbour NOT spliced", "NEXT1" not in hit["subsection_text"])
check("continuation keeps the actual chunk", "ACTUAL" in hit["subsection_text"])

print("== two-call gap analysis degrades gracefully ==")
gap = analyze_gap("some query", [{"subsection_text": "ctx", "doc_name": "D", "section": "S", "subsection_id": "1"}])
check("gap analysis returns GapAnalysis", isinstance(gap, GapAnalysis))
check("no-LLM -> treated as sufficient", gap.sufficient is True)

print("== fair merge across query variants ==")
from system.pipeline.stage3_retrieval.candidate_merge import fair_merge


def _mk(prefix, n, score=0.5):
    return [{"id": f"{prefix}{i}", "subsection_text": f"{prefix}{i}", "score": score} for i in range(n)]


A, B, C = _mk("A", 30, 0.8), _mk("B", 30, 0.7), _mk("C", 30, 0.6)
merged = fair_merge([A, B, C])
check("round-robin: first 3 are rank-1 of each variant",
      [c["id"] for c in merged[:3]] == ["A0", "B0", "C0"])
check("any head of the merge is shared evenly (top 30 = 10 per variant)",
      [sum(c["id"].startswith(p) for c in merged[:30]) for p in "ABC"] == [10, 10, 10])
check("limit is shared evenly", [c["id"] for c in fair_merge([A, B, C], limit=4)] == ["A0", "B0", "C0", "A1"])
check("merge_rank recorded", [c["merge_rank"] for c in merged[:3]] == [0, 1, 2])
dup = fair_merge([
    [{"id": "x", "subsection_text": "same", "score": 0.5}],
    [{"id": "y", "subsection_text": "other", "score": 0.9}, {"id": "x", "subsection_text": "same", "score": 0.95}],
])
check("dedupe keeps earliest position", [c["subsection_text"] for c in dup] == ["same", "other"])
check("dedupe keeps highest-scoring copy + all provenance",
      dup[0]["score"] == 0.95 and dup[0]["found_by"] == [[0, 0], [1, 1]])
check("fair_merge does not mutate the input rankings", "found_by" not in A[0])

print("== rerankers score / keep every candidate fairly ==")
none_rr = RERANKERS.build("none")
out = none_rr.rerank("q", fair_merge([_mk("A", 30, 0.9), _mk("B", 30, 0.1)]), top_k=20)
check("none reranker keeps fair order (not a global raw-score sort)",
      [sum(c["id"].startswith(p) for c in out) for p in "AB"] == [10, 10])
check("none reranker index = output rank", [c["index"] for c in out[:3]] == [0, 1, 2])

import system.pipeline.stage3_retrieval.rerankers.llm_reranker as llm_mod

llm_calls = []


def _fake_llm(prompt, *, role):
    assert role == "llm_reranker"
    # Score passages whose text starts with "B" as 9, everything else 2.
    llm_calls.append(prompt)
    body = prompt.split("### PASSAGES")[1].split("### OUTPUT FORMAT")[0]
    lines, i = [], 0
    for block in body.strip().split("\n\n"):
        i += 1
        lines.append(f"{i}: {9 if 'B' in block.splitlines()[-1] else 2}")
    return "\n".join(lines)


llm_mod.general_response = _fake_llm
llm_rr = llm_mod.LLMReranker(batch_size=5, max_workers=3)
cands = fair_merge([_mk("A", 30), _mk("B", 30)])  # 60 candidates
res = llm_rr.rerank("q", cands, top_k=20)
check("LLM reranker scores ALL 60 candidates (12 batches)", len(llm_calls) == 12)
check("LLM reranker: high-scoring later candidates reach the top",
      all(c["id"].startswith("B") for c in res[:20]))
tail_only = llm_rr.rerank("q", _mk("A", 40) + _mk("B", 5), top_k=5)
check("LLM reranker: candidates at positions 40-44 are scored and win",
      sorted(c["id"] for c in tail_only) == [f"B{i}" for i in range(5)])
check("score parser accepts '[1]: 8', 'Passage 2 - 7', '**3**: 6', '4.5'",
      llm_mod.parse_scores("[1]: 8\nPassage 2 - 7\n**3**: 6\n4.5", 4) == [8.0, 7.0, 6.0, 5.0])
check("score parser leaves missing ids as None", llm_mod.parse_scores("1: 3", 2) == [3.0, None])
long_doc = {"id": "L", "subsection_text": "x" * 2100 + "TAILMARK", "document_summary": "s"}
llm_calls.clear()
llm_rr.rerank("q", [long_doc], top_k=1)
check("LLM reranker shows a full 2048+ char chunk (no 1500 cut)", "TAILMARK" in llm_calls[0])

print("== rerank cache key ==")
import tempfile
from system.utils.cache_manager import RerankCacheManager

cache = RerankCacheManager(tempfile.mktemp(suffix=".pkl"))
docs = [{"id": "a", "subsection_text": "t", "score": 0.1}]
cache.set("q", docs, ["five"], top_k=5, model="m")
check("cache miss for a different top_k", cache.get("q", docs, top_k=20, model="m") is None)
check("cache miss for a different model", cache.get("q", docs, top_k=5, model="m2") is None)
check("cache hit ignores volatile fields (score / merge_rank)",
      cache.get("q", [{"id": "a", "subsection_text": "t", "score": 0.9, "merge_rank": 3}],
                top_k=5, model="m") == ["five"])

print("== sibling filter is scoped to its own doc/chapter ==")
from system.pipeline.stage3_retrieval.retrievers.hierarchical_ops import sibling_filter

check("section filter pins doc_name + chapter + section",
      sibling_filter(("DocX", "Ch1", "General"), "section")
      == {"doc_name": {"$eq": "DocX"}, "chapter": {"$eq": "Ch1"}, "section": {"$eq": "General"}})
check("empty components are not filtered on",
      sibling_filter(("DocX", "", "General"), "section")
      == {"doc_name": {"$eq": "DocX"}, "section": {"$eq": "General"}})

print("== orchestrator: every variant (and round 2) reaches the reranker ==")
import system.pipeline.stage3_retrieval.orchestrator as orch_mod
from system.core.schemas import ReformulatedQueries
from system.pipeline.stage3_retrieval.orchestrator import RetrievalPipeline


class _Strategy:
    def reformulate(self, q):
        return ReformulatedQueries(queries=[f"{q}#1", f"{q}#2"] if q == "MAIN" else [q])


class _Retriever:
    def search(self, q, top_k=30):
        tag = {"MAIN#1": "S1_", "MAIN#2": "S2_", "FOLLOWUP": "R2_"}[q]
        return _mk(tag, top_k, {"S1_": 0.9, "S2_": 0.7, "R2_": 0.6}[tag])


class _SpyReranker:
    def rerank(self, query, documents=None, top_k=5):
        self.query, self.docs = query, list(documents)
        return [dict(d, relevance_score=1.0) for d in documents[:top_k]]


def _pipeline(two_call, cap=None):
    p = object.__new__(RetrievalPipeline)
    p.query_strategy, p.retriever, p.reranker = _Strategy(), _Retriever(), _SpyReranker()
    p.two_call_enabled, p.two_call_max_rounds = two_call, 1
    p.post_steps, p.relevance_threshold, p.mmr_lambda, p.mmr_top_k = [], 0.0, 0.7, None
    p.rerank_candidates = cap
    return p


seen_by_gap = {}


def _fake_gap(query, chunks):
    seen_by_gap["head"] = [c["id"] for c in chunks[:12]]
    return GapAnalysis(reasoning="x", sufficient=False, missing_info="m", followup_queries=["FOLLOWUP"])


orch_mod.analyze_gap = _fake_gap
p1 = _pipeline(two_call=False, cap=30)
p1.process_query("MAIN", 30, 20)
heads = [d["id"][:3] for d in p1.reranker.docs]
check("capped reranker input (30) is split 15/15 across sub-queries",
      heads.count("S1_") == 15 and heads.count("S2_") == 15)
check("reranker still ranks against the MAIN query", p1.reranker.query == "MAIN")

p2 = _pipeline(two_call=True)
t2 = p2.process_query("MAIN", 30, 20)
check("gap analysis sees both sub-queries' top hits",
      {h[:3] for h in seen_by_gap["head"]} == {"S1_", "S2_"})
heads2 = [d["id"][:3] for d in p2.reranker.docs]
check("round-2 hits are interleaved near the top, not appended last",
      "R2_" in heads2[:3] and len(heads2) == 90)
check("trace records reranker input size", t2.rerank_input == 90)


print("== config: thresholds.yaml merged + strict lookup ==")
import yaml as _yaml
from system.config.settings import (
    PIPELINE_FILE, SETTINGS, THRESHOLDS_FILE, _deep_merge, setting,
)

_thr = _yaml.safe_load(THRESHOLDS_FILE.read_text())
_pipe = _yaml.safe_load(PIPELINE_FILE.read_text())
check("numbers come from thresholds.yaml", setting("retrieval.top_k") == _thr["retrieval"]["top_k"])
check("switches come from pipeline.yaml",
      setting("hierarchical.expand_neighbors") == _pipe["hierarchical"]["expand_neighbors"])
check("nested sections from both files are merged",
      "neighbor_moderate_ratio" in SETTINGS.pipeline["hierarchical"]
      and "expand_siblings" in SETTINGS.pipeline["hierarchical"])


def _leaves(d, prefix=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from _leaves(v, f"{prefix}{k}.")
        else:
            yield f"{prefix}{k}"


check("no key is defined in both pipeline.yaml and thresholds.yaml",
      not set(_leaves(_thr)) & set(_leaves(_pipe)))
check("pipeline.yaml holds no numeric values (numbers live in thresholds.yaml)",
      not [k for k in _leaves(_pipe)
           if isinstance(setting(k), (int, float)) and not isinstance(setting(k), bool)])
check("deep merge: overlay wins, siblings kept",
      _deep_merge({"a": {"x": 1, "y": 2}}, {"a": {"y": 3}}) == {"a": {"x": 1, "y": 3}})
try:
    setting("hierarchical.no_such_key")
    check("missing key raises (no silent fallback)", False)
except KeyError as e:
    check("missing key raises and names thresholds.yaml", "thresholds.yaml" in str(e))

print("== neighbour thresholds are relative to the mean hit score ==")
from system.pipeline.stage3_retrieval.retrievers.hierarchical_ops import relative_thresholds

t = relative_thresholds([0.6, 0.8], high_ratio=1.1, low_ratio=0.9, moderate_ratio=0.5)
check("mean of hit scores", abs(t["mean"] - 0.7) < 1e-9)
check("thresholds = ratio * mean",
      abs(t["high"] - 0.77) < 1e-9 and abs(t["low"] - 0.63) < 1e-9 and abs(t["moderate"] - 0.35) < 1e-9)
t2 = relative_thresholds([0.3, 0.4], 1.1, 0.9, 0.5)
check("same ratios scale with a different score range", abs(t2["moderate"] - 0.175) < 1e-9)


class FakeEmbedder2(FakeEmbedder):
    """Two hits; the hit's prev neighbour is the OTHER hit."""
    def search_by_vector(self, vec, top_k=5, filters=None):
        if filters:
            return {"matches": []}
        md = {"doc_name": "D", "chapter": "C", "section": "S"}
        return {"matches": [
            {"id": "h1", "score": 0.50, "metadata": dict(md, id="h1", subsection_text="H1",
                                                       prev_ids=["h2"], next_ids=["n1"])},
            {"id": "h2", "score": 0.50, "metadata": dict(md, id="h2", subsection_text="H2",
                                                       prev_ids=["p9"], next_ids=["h1"])},
        ]}

    def fetch_vectors(self, ids):
        table = {
            "h2": {"values": [1.0, 0.0], "metadata": {"subsection_text": "H2"}},
            "n1": {"values": [1.0, 0.0], "metadata": {"subsection_text": "NEXT1"}},
            "p9": {"values": [1.0, 0.0], "metadata": {"subsection_text": "PREV9"}},
        }
        return {i: table[i] for i in ids if i in table}


retr2 = HierarchicalRetriever()
retr2.set_embedder(FakeEmbedder2())
res2 = {c["id"]: c for c in retr2.search("q", top_k=10)}
check("a neighbour that is already a hit is not spliced (no duplicate text)",
      "H2" not in res2["h1"]["subsection_text"] and "NEXT1" in res2["h1"]["subsection_text"])
check("expanded hit keeps its own text in core_text", res2["h1"].get("core_text") == "H1")
check("thresholds recorded on the hit", set(res2["h1"]["neighbor_thresholds"]) == {"mean", "high", "low", "moderate"})

print("== fair merge dedupes the same chunk expanded differently ==")
m = fair_merge([
    [{"id": "c1", "subsection_text": "PREV c1", "core_text": "c1", "score": 0.7}],
    [{"id": "c1", "subsection_text": "c1 NEXT", "core_text": "c1", "score": 0.8}],
])
check("same id, different expansion -> one candidate", len(m) == 1 and m[0]["found_by"] == [[0, 0], [1, 0]])

print("== stage 1: cross-page table stitching ==")
from system.pipeline.stage1_extraction.table_stitcher import stitch_pages

FOOT = "Page {n} of 9\n[signature]\n<Some Officer>"
p1 = ("# Charges\n\nUplink Charges for TV Channels\n\n"
      "| Sl. | Item | Rate |\n| --- | --- | --- |\n| 1. | Fixed uplink | 5,00,000 |\n| 2. | Mobile uplink | 1,00,000 |\n\n"
      + FOOT.format(n=1))
p2 = ("| 3. | Standby uplink | 25% |\n| -- | -- | -- |\n| 4. | Licence fee | 1,000 |\n\n"   # fake header sep
      + FOOT.format(n=2))
p3 = ("| Sl. | Category | Rate |\n| --- | --- | --- |\n| 1. | Other table | 9 |\n\n" + FOOT.format(n=3))
p4 = "Intro text for an amateur table\n\n| Category | Fee |\n| --- | --- |\n\n" + FOOT.format(n=4)
p5 = "| Annual fee | 1,000 |\n| Reissue fee | 500 |\n\n" + FOOT.format(n=5)
p6 = "Plain paragraph only.\n\n" + FOOT.format(n=6)
p7 = "| 5. | Orphan row | 1 |\n\n" + FOOT.format(n=7)
out, rep = stitch_pages([p1, p2, p3, p4, p5, p6, p7])
act = {r["page"]: r["action"] for r in rep}
check("continued table (serial 2->3) is stitched", act[2] == "stitched")
check("stitched page gets caption + real header, fake separator removed",
      out[1].splitlines()[1] == "**Uplink Charges for TV Channels (continued)**"
      and "| Sl. | Item | Rate |" in out[1] and "| -- | -- | -- |" not in out[1])
check("original rows and footer text are all kept",
      all(l in out[1] for l in ["| 3. | Standby uplink | 25% |", "| 4. | Licence fee | 1,000 |", "[signature]"]))
check("new table with header row and no caption is flagged, not changed",
      act[3] == "flag_new_table_without_caption" and out[2] == p3)
check("header-only table at the foot of a page is continued on the next",
      act[5] == "stitched" and "**Intro text for an amateur table (continued)**" in out[4])
check("a plain-text page breaks the table chain (no stitch after it)",
      act[7] in ("no_previous_table",) and out[6] == p7)
check("running footers are never taken as captions",
      all("Officer" not in (r.get("inserted_caption") or "") for r in rep))
chain, _ = stitch_pages([p1, p2, "| 5. | Next | 7 |\n\n" + FOOT.format(n=3)])
check("chained continuation keeps the base caption (no '(continued) (continued)')",
      "**Uplink Charges for TV Channels (continued)**" in chain[2] and "(continued) (continued)" not in chain[2])

print("== stage 1: extractor keeps tables apart and rows on lines ==")
from system.core.schemas import FinalSubsection
from system.pipeline.stage1_extraction.extractor import Extractor, _strip_marks


def _fs(sid, text):
    return FinalSubsection(document_name="D", document_summary="S", chapter="C", section="S",
                           subsection_id=sid, subsection_text=text, page_numbers=[1])


ex = Extractor(base_path=".")
ex.final_results = [_fs("table", "| a |"), _fs("table", "| b |"), _fs("4.01", "x"), _fs("4.01", "| y |")]
ex._clean_final_results()
check("consecutive generic 'table' subsections are NOT merged",
      [e.subsection_id for e in ex.final_results] == ["table", "table", "4.01"])
check("same-id continuation is merged with a newline (rows stay on their own line)",
      ex.final_results[-1].subsection_text == "x\n| y |")
check("stitch marker lines are stripped from content",
      _strip_marks("<!-- table continued from page 4; caption: X -->\n**X (continued)**") == "**X (continued)**")
from system.core.prompt_loader import get_loader
_pr = get_loader().render("extraction/page_analysis.j2", page_text="P", current_chapter="CH",
                          current_section="SE", open_subsection_id="4.01", previous_tail="TAIL")
check("page-analysis prompt carries previous-page context",
      all(x in _pr for x in ["CH", "SE", "4.01", "TAIL"]))
_pr1 = get_loader().render("extraction/page_analysis.j2", page_text="P")
check("page-analysis prompt renders for the first page (no context)", "first page" in _pr1)

print("== stage 2: table-aware chunk splitting ==")
from system.pipeline.stage2_indexing.chunkers.table_split import split_with_table_headers
from system.pipeline.stage2_indexing.chunkers.base import BaseChunker

rows = "\n".join(f"| {i}. | item number {i} with some words | {i * 1000} |" for i in range(1, 61))
tbl_text = "Intro clause.\n**Bangladeshi Satellite TV Broadcasting Channels**\n| Sl. | Item | Rate |\n| --- | --- | --- |\n" + rows
bc = BaseChunker(max_chunk_size=600, overlap=60)
pieces = bc._split_text(tbl_text)
check("table text is split into several pieces", len(pieces) > 3)
check("every piece after the first starts with caption + header row",
      all(p.startswith("**Bangladeshi Satellite TV Broadcasting Channels (continued)**\n| Sl. | Item | Rate |\n| --- |")
          for p in pieces[1:]))
check("no table row is cut in half",
      all(all(l.endswith("|") for l in p.splitlines() if l.startswith("| ")) for p in pieces))
_all = "\n".join(pieces)
check("every original row survives exactly once",
      all(_all.count(f"| {i}. | item number {i} ") == 1 for i in range(1, 61)))
check("pieces respect the size limit", all(len(p) <= 600 for p in pieces))
prose = ("Plain sentence about licensing obligations. " * 60).strip()
check("text without a table uses the original splitter unchanged",
      bc._split_text(prose) == bc.splitter.split_text(prose))

print("== models: one source of truth, every LLM call traceable ==")
import re as _re
from pathlib import Path as _P
from system.config.settings import (
    MODELS_FILE, get_embedding_model, get_llm_model, get_reranker_model, resolved_models,
)

_models = _yaml.safe_load(MODELS_FILE.read_text())
_roles = set(_models["llm"]["roles"])
_call = _re.compile(r"\b(?:structured|general)_response\(")
_role_kw = _re.compile(r"role\s*=\s*[\"']([a-z_]+)[\"']")
used_roles, missing_role = set(), []
_src = [f for d in ("system", "autoJudge", "benchmark", "scripts", "authorTool", "tool")
        for f in _P(d).rglob("*.py") if "__pycache__" not in f.parts]
for f in _src:
    text = f.read_text(encoding="utf-8")
    for m in _call.finditer(text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        if text[line_start:m.start()].lstrip().startswith("def "):
            continue
        depth, j = 0, m.end() - 1
        while j < len(text):
            depth += {"(": 1, ")": -1}.get(text[j], 0)
            if depth == 0:
                break
            j += 1
        r = _role_kw.search(text[m.end():j])
        if r:
            used_roles.add(r.group(1))
        else:
            missing_role.append(f"{f}:{text.count(chr(10), 0, m.start()) + 1}")
check("every LLM call names its role (no anonymous model use)", not missing_role)
check("every role used in code is defined in models.yaml", used_roles <= _roles)
check("every role in models.yaml is used by some call site (no dead entries)", _roles <= used_roles)
_model_literal = _re.compile(r"[\"'](gemini-\d[^\"']*|gpt-[^\"']*|claude-[^\"']*|rerank-[^\"']*)[\"']")
hard = [f"{f}" for f in _src if _model_literal.search(f.read_text(encoding="utf-8"))]
check("no generative / reranker model name is hard-coded in Python", not hard)
_pipe2 = _yaml.safe_load(PIPELINE_FILE.read_text())
check("pipeline.yaml no longer defines models or the unused response/judge_model keys",
      not {"models", "response_model", "judge_model"} & set(_pipe2))
check("LLM role resolves to the model in models.yaml",
      get_llm_model("answer_generation") == _models["llm"]["roles"]["answer_generation"])
check("embedding / reranker models resolve from models.yaml",
      get_embedding_model("gemini") == _models["embedding"]["gemini"]
      and get_reranker_model("cohere") == _models["reranking"]["cohere"])
try:
    get_llm_model("no_such_role")
    check("unknown role raises", False)
except KeyError as e:
    check("unknown role raises and names models.yaml", "models.yaml" in str(e))
_rm = resolved_models("gemini", "llm")
check("run traces record the resolved models",
      _rm["embedding"]["model"] == _models["embedding"]["gemini"]
      and _rm["reranker"]["model"] == _models["llm"]["roles"]["llm_reranker"]
      and _rm["llm_roles"] == _models["llm"]["roles"])
check("rrf / none rerankers record no model", resolved_models(None, "rrf")["reranker"]["model"] is None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
