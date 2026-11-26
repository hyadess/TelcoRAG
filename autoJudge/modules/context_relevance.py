"""Context relevance — are the retrieved chunks relevant to the query?"""

from typing import Any, Dict, List, Optional

from system.clients.gemini import structured_response
from system.config.settings import SETTINGS
from autoJudge.registry import get_loader
from autoJudge.registry import JUDGE_MODULES
from system.core.schemas import ContextRelevanceScore

from .base import BaseJudgeModule


@JUDGE_MODULES.register("context_relevance")
class ContextRelevanceJudge(BaseJudgeModule):
    name = "context_relevance"

    def __init__(self):
        self.prompts = get_loader()

    def evaluate(
        self,
        query: str,
        response: Optional[str] = None,
        chunks: Optional[List[Dict[str, Any]]] = None,
        reference: Optional[str] = None,
        **extra,
    ) -> Dict[str, Any]:
        chunks = chunks or []
        chunks_str = self._format_chunks(chunks)

        prompt = self.prompts.render(
            "context_relevance.j2",
            query=query,
            chunks_str=chunks_str,
            n_chunks=len(chunks),
            document_type=SETTINGS.domain.get("document_type", "legal documents"),
        )
        result = structured_response(prompt, ContextRelevanceScore, role="judge")
        if result is None:
            return {
                "ctx_precision": 0,
                "ctx_relevant_chunks": 0,
                "ctx_total_chunks": len(chunks),
                "ctx_noise_analysis": "JUDGE_ERROR",
                "ctx_relevance_reasoning": "",
            }
        return {
            "ctx_precision": result.precision_score,
            "ctx_relevant_chunks": result.relevant_chunk_count,
            "ctx_total_chunks": result.total_chunk_count,
            "ctx_noise_analysis": result.noise_analysis,
            "ctx_relevance_reasoning": result.reasoning,
        }
