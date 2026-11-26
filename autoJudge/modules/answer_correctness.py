"""Answer correctness — compares response against a ground-truth reference."""

from typing import Any, Dict, List, Optional

from system.clients.gemini import structured_response
from system.config.settings import SETTINGS
from autoJudge.registry import get_loader
from autoJudge.registry import JUDGE_MODULES
from system.core.schemas import AnswerCorrectnessScore

from .base import BaseJudgeModule


@JUDGE_MODULES.register("answer_correctness")
class AnswerCorrectnessJudge(BaseJudgeModule):
    name = "answer_correctness"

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
        if not reference:
            # Reference-required module — skip cleanly if missing
            return {
                "correctness": 0,
                "factual_errors": "NO_REFERENCE",
                "correctness_reasoning": "",
            }

        prompt = self.prompts.render(
            "answer_correctness.j2",
            query=query,
            reference=reference,
            response=response or "",
            document_type=SETTINGS.domain.get("document_type", "legal documents"),
        )
        result = structured_response(prompt, AnswerCorrectnessScore, role="judge")
        if result is None:
            return {
                "correctness": 0,
                "factual_errors": "JUDGE_ERROR",
                "correctness_reasoning": "",
            }
        return {
            "correctness": result.correctness,
            "factual_errors": result.factual_errors,
            "correctness_reasoning": result.reasoning,
        }
