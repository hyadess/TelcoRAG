"""
Internal settings — code-level constants that rarely change.

User-facing strategy choices live in `system/config/pipeline.yaml`.
Every numeric threshold / constant lives in `system/config/thresholds.yaml`.
Every model name lives in `system/config/models.yaml` (as `models.*`).
All three are deep-merged into one dict exposed as `SETTINGS.pipeline`.
Domain-specific wording lives in `system/config/domain.yaml`.

This file holds:
  - Pinecone index names per embedding provider
  - file paths
  - cache file locations
  - helpers `get_llm_model(role)` / `get_embedding_model()` /
    `get_reranker_model()` that read models.yaml (strict: no fallbacks).

Settings are loaded once at import time and exposed as a singleton `SETTINGS`.
"""

import copy
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

import yaml


# =============================================================================
# Project paths
# =============================================================================

SYSTEM_DIR = Path(__file__).resolve().parent.parent  # system/
PROJECT_ROOT = SYSTEM_DIR.parent                      # repo root
CONFIG_DIR = SYSTEM_DIR / "config"
DATA_DIR = PROJECT_ROOT / "data"
PROMPTS_DIR = SYSTEM_DIR / "prompts"
PROMPT_EXAMPLES_DIR = SYSTEM_DIR / "prompt_examples"
CACHE_DIR = (
    Path(tempfile.gettempdir()) / "telcorag-cache"
    if os.getenv("VERCEL")
    else PROJECT_ROOT / ".cache"
)
CACHE_DIR.mkdir(exist_ok=True)


# =============================================================================
# Pinecone index per embedding provider
# =============================================================================
# Models are NOT defined here — every model name lives in config/models.yaml.
# The index name stays in code on purpose: it is tied to the vectors already
# stored, so swapping a model in models.yaml never silently points the system
# at a different index (re-ingest that index after changing its model).
EMBEDDING_INDEXES: Dict[str, str] = {
    "openai": "telco-openai-index",
    "gemini": "telco-gemini-index",
    "cohere": "telco-cohere-index",
    "voyage": "telco-voyage-index",
    "perplexity": "telco-perplexity-index",
}


# =============================================================================
# File paths (relative to project root)
# =============================================================================

QUERIES_FILE = DATA_DIR / "good_queries.csv"
RESPONSES_FILE = DATA_DIR / "responses.csv"
REFERENCE_FILE = DATA_DIR / "reference_answers.csv"
CHUNKS_DUMP_FILE = DATA_DIR / "retrieved_chunks.json"
JUDGE_OUTPUT_FILE = DATA_DIR / "llm_judge_results.csv"
KNOWLEDGE_BASE_DIR = PROJECT_ROOT / "knowledge_base" / "documents"
BM25_INDEX_FILE = CACHE_DIR / "bm25_index.pkl"

# Per-run intermediate-trace artifacts (configs, per-query reformulations,
# retrieved/reranked/expanded chunks, two-call gap analysis, final answers).
# These are the JSON files the Streamlit viewer reads.
RUNS_DIR = DATA_DIR / "runs"


def bm25_index_path(chunker: Optional[str] = None) -> Path:
    """Return the BM25 index file for a given chunker variant.

    Each chunker indexes a corpus text; a distinct pickle per chunker keeps
    multiple indexing conventions isolated. The legacy
    ``BM25_INDEX_FILE`` is returned when no chunker is given, so old call
    sites keep working.
    """
    if not chunker:
        return BM25_INDEX_FILE
    safe = str(chunker).strip().lower().replace("/", "_")
    return CACHE_DIR / f"bm25_index__{safe}.pkl"


def chunk_namespace(chunker: Optional[str] = None) -> str:
    """Pinecone namespace used to isolate one chunker's dense vectors.

    A chunker's vectors live in its own namespace so multiple indexing
    conventions can coexist without mixing. Empty string == Pinecone's default
    namespace (used when no chunker is specified).
    """
    if not chunker:
        return ""
    return str(chunker).strip().lower().replace("/", "_")

# Reranker caches
COHERE_CACHE_FILE = CACHE_DIR / "cache_cohere.pkl"
VOYAGE_CACHE_FILE = CACHE_DIR / "cache_voyage.pkl"


# =============================================================================
# Pipeline & domain config — loaded from YAML
# =============================================================================

_log = logging.getLogger("Settings")

PIPELINE_FILE = CONFIG_DIR / "pipeline.yaml"
THRESHOLDS_FILE = CONFIG_DIR / "thresholds.yaml"
MODELS_FILE = CONFIG_DIR / "models.yaml"
DOMAIN_FILE = CONFIG_DIR / "domain.yaml"


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file missing: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _deep_merge(base: Dict[str, Any], overlay: Dict[str, Any], _path: str = "") -> Dict[str, Any]:
    """Recursively merge ``overlay`` onto a copy of ``base`` (overlay wins).

    Logs a warning for every leaf set in both, so a number duplicated in
    pipeline.yaml and thresholds.yaml is never silently ambiguous.
    """
    out = copy.deepcopy(base)
    for key, value in (overlay or {}).items():
        path = f"{_path}{key}"
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value, f"{path}.")
        else:
            if key in out:
                _log.warning(
                    "Config key '%s' is set in both thresholds.yaml and pipeline.yaml; "
                    "using pipeline.yaml's value (%r)", path, value,
                )
            out[key] = copy.deepcopy(value)
    return out


class Settings:
    """Lazy-loaded singleton wrapping the YAML configs."""

    def __init__(self):
        self._pipeline: Dict[str, Any] = {}
        self._domain: Dict[str, Any] = {}
        self._loaded = False

    def _ensure_loaded(self):
        if not self._loaded:
            base = _deep_merge(
                _load_yaml(THRESHOLDS_FILE), {"models": _load_yaml(MODELS_FILE)}
            )
            self._pipeline = _deep_merge(base, _load_yaml(PIPELINE_FILE))
            self._domain = _load_yaml(DOMAIN_FILE)
            self._loaded = True

    @property
    def pipeline(self) -> Dict[str, Any]:
        self._ensure_loaded()
        return self._pipeline

    @property
    def domain(self) -> Dict[str, Any]:
        self._ensure_loaded()
        return self._domain

    def reload(self):
        """Force a re-read of the YAML files (useful in notebooks)."""
        self._loaded = False
        self._ensure_loaded()


SETTINGS = Settings()


_MISSING = object()


def setting(path: str, default: Any = _MISSING) -> Any:
    """Strict dotted-path lookup into the merged config, e.g.
    ``setting("hierarchical.neighbor_moderate_ratio")``.

    Raises ``KeyError`` naming thresholds.yaml when the key is missing (unless
    an explicit ``default`` is given), so numbers can't silently fall back to
    values hard-coded in Python.
    """
    node: Any = SETTINGS.pipeline
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            if default is not _MISSING:
                return default
            raise KeyError(
                f"Config key '{path}' is missing — add it to "
                f"{THRESHOLDS_FILE.name} (numbers), {MODELS_FILE.name} (models, as "
                f"models.*) or {PIPELINE_FILE.name} (choices)."
            )
        node = node[part]
    return node


def get_embed_batch_size(provider: str) -> int:
    """Texts per embedding call for a provider (thresholds.yaml -> embedding)."""
    sizes = setting("embedding.batch_size") or {}
    return int(sizes.get(provider, setting("embedding.default_batch_size")))


# =============================================================================
# Public helpers — embedders/rerankers call these instead of reading dicts
# directly, so a YAML override transparently wins over the defaults above.
# =============================================================================

def get_llm_model(role: str) -> str:
    """Model for one LLM call site: models.yaml -> llm.roles.<role> (strict)."""
    roles = setting("models.llm.roles")
    if role not in roles:
        raise KeyError(
            f"Unknown LLM role {role!r}. Add it to {MODELS_FILE.name} -> llm.roles "
            f"(known: {sorted(roles)})."
        )
    return str(roles[role]).strip()


def get_embedding_model(provider: str) -> str:
    """Embedding model for a provider: models.yaml -> embedding.<provider> (strict)."""
    return str(setting(f"models.embedding.{provider}")).strip()


def get_chunker_name() -> str:
    """Active chunker from pipeline.yaml -> chunker (default: baseline)."""
    return str(SETTINGS.pipeline.get("chunker", "baseline")).strip().lower()


def get_reranker_model(provider: str) -> str:
    """Cross-encoder reranker model: models.yaml -> reranking.<provider> (strict)."""
    return str(setting(f"models.reranking.{provider}")).strip()


def resolved_models(embedder: Optional[str] = None, reranker: Optional[str] = None) -> Dict[str, Any]:
    """Every model a run uses, resolved from models.yaml — for run traces."""
    out: Dict[str, Any] = {"llm_roles": dict(setting("models.llm.roles"))}
    if embedder:
        out["embedding"] = {"provider": embedder, "model": get_embedding_model(embedder)}
    if reranker:
        if reranker in (setting("models.reranking") or {}):
            model = get_reranker_model(reranker)
        elif reranker == "llm":
            model = get_llm_model("llm_reranker")
        else:
            model = None  # rrf / none: no model
        out["reranker"] = {"name": reranker, "model": model}
    return out


def get_embedding_dimensions() -> Optional[int]:
    """User-configured MRL output_dimensionality override (or None for default)."""
    val = SETTINGS.pipeline.get("embedding_dimensions")
    if val in (None, "", "null"):
        return None
    return int(val)


def get_embedding_request_delay(provider: str) -> float:
    """Minimum pause, in seconds, between embedding API calls.

    Providers enforce different quotas, so this is configured per provider in
    ``pipeline.yaml``. A missing provider entry means no artificial delay.
    """
    delays = SETTINGS.pipeline.get("embedding_request_delay_seconds", {}) or {}
    val = delays.get(provider, 0) if isinstance(delays, dict) else delays
    delay = float(val or 0)
    if delay < 0:
        raise ValueError("embedding_request_delay_seconds cannot be negative")
    return delay


def get_embedding_index(provider: str) -> str:
    """Pinecone index name for a provider — not YAML-overridable on purpose."""
    if provider not in EMBEDDING_INDEXES:
        raise KeyError(f"Unknown embedding provider: {provider!r}")
    return EMBEDDING_INDEXES[provider]
