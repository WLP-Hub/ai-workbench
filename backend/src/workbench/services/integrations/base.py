"""Tool registry interface only; no tool execution in the skeleton."""

from abc import ABC, abstractmethod
from typing import Any


class ToolRegistry(ABC):
    @abstractmethod
    async def list_tools(self) -> list[dict[str, Any]]:
        """List registered tools. Implemented in P3."""
        raise NotImplementedError