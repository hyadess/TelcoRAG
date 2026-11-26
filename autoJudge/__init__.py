"""
Automatic judge (LLM-as-a-judge), kept separate from the RAG system in `system/`.

Prompts live in `autoJudge/prompts/`; the module registry is in `autoJudge/registry.py`.

Minimal __init__ to avoid pulling in client deps when only sub-pieces are imported.
Use explicit imports:
    from autoJudge.orchestrator import evaluate_batch, FULL_MODULES
    from autoJudge.io import save_results, load_reference_csv
    from autoJudge.stats import compare_experiments, compute_summary
    from autoJudge.modules.pairwise import PairwiseJudge
"""
