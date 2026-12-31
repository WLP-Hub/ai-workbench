"""Model gateway interface only; no provider calls in the skeleton."""

from abc import ABC, abstractmethod
from typing import Any


class ModelGateway(ABC):
    @abstractmethod
    async def chat(self, request: dict[str, Any]) -> dict[str, Any]:
        """Send a chat request through the unified gateway. Implemented later."""
        raise NotImplementedError