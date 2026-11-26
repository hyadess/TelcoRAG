"""Simple passthrough — return the original query unchanged."""

from system.core.registry import QUERY_STRATEGIES
from system.core.schemas import ReformulatedQueries

from .base import BaseQueryStrategy


@QUERY_STRATEGIES.register("simple")
class SimpleStrategy(BaseQueryStrategy):
    def reformulate(self, query: str) -> ReformulatedQueries:
        return ReformulatedQueries(queries=[query])
