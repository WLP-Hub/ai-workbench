"""Model runtime interface only; no Ollama or launchd calls in the skeleton."""

from abc import ABC, abstractmethod
from typing import Any


class ModelRuntime(ABC):
    @abstractmethod
    async def status(self) -> dict[str, Any]:
        """Return runtime service status. Implemented in P1."""
        raise NotImplementedError

    @abstractmethod
    async def list_models(self) -> list[dict[str, Any]]:
        """List installed models. Implemented in P1."""
        raise NotImplementedError