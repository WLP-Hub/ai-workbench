"""Run store interface only; no database access in the skeleton."""

from abc import ABC, abstractmethod
from typing import Any


class RunStore(ABC):
    @abstractmethod
    async def create_run(self, payload: dict[str, Any]) -> str:
        """Persist a run record and return its id. Implemented later."""
        raise NotImplementedError