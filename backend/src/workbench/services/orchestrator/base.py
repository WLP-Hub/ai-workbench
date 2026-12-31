"""Orchestrator interface only; no graph is built in the skeleton."""

from abc import ABC, abstractmethod
from typing import Any


class Orchestrator(ABC):
    @abstractmethod
    async def run(self, request: dict[str, Any]) -> dict[str, Any]:
        """Execute a supervised multi-agent run. Implemented in P2."""
        raise NotImplementedError