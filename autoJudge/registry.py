"""
Judge registry and prompt loader.

The automatic judge is kept separate from the RAG system (`system/`): it
reuses the system's generic `Registry` and `PromptLoader` classes, but owns
its own registry and its own prompt folder (`autoJudge/prompts/`).
"""

from pathlib import Path
from typing import Optional

from system.config.settings import PROMPT_EXAMPLES_DIR
from system.core.prompt_loader import PromptLoader
from system.core.registry import Registry

JUDGE_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

JUDGE_MODULES = Registry("judge_module")


def discover_judges() -> None:
    """Import the judge modules so their @JUDGE_MODULES.register decorators run."""
    import autoJudge.modules  # noqa: F401


_loader: Optional[PromptLoader] = None


def get_loader() -> PromptLoader:
    """Process-wide loader rooted at `autoJudge/prompts/`."""
    global _loader
    if _loader is None:
        _loader = PromptLoader(prompts_dir=JUDGE_PROMPTS_DIR, examples_dir=PROMPT_EXAMPLES_DIR)
    return _loader
