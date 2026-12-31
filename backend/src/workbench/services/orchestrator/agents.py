"""Editable agent role configuration persisted to data/agent_overrides.json."""

import copy
import json
from pathlib import Path

from workbench.core.errors import BadRequestError, NotFoundError
from workbench.services.orchestrator.roles import ROLES


class AgentConfigService:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._overrides: dict = {}
        if path.exists():
            try:
                self._overrides = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                self._overrides = {}

    def roles(self) -> dict:
        merged = copy.deepcopy(ROLES)
        for role, patch in self._overrides.items():
            if role in merged:
                for key in ("group", "system"):
                    if patch.get(key):
                        merged[role][key] = patch[key]
                if "enabled" in patch:
                    merged[role]["enabled"] = bool(patch["enabled"])
        for role in merged.values():
            role.setdefault("enabled", True)
        return merged

    def list(self) -> list[dict]:
        return [{"role": name, **config} for name, config in self.roles().items()]

    def update(self, role: str, patch: dict) -> dict:
        if role not in ROLES:
            raise NotFoundError(f"未知角色：{role}")
        clean: dict = {}
        if patch.get("group"):
            clean["group"] = str(patch["group"])[:80]
        if patch.get("system"):
            clean["system"] = str(patch["system"])[:4000]
        if "enabled" in patch:
            clean["enabled"] = bool(patch["enabled"])
        if not clean:
            raise BadRequestError("没有可更新的字段（group/system/enabled）。")
        self._overrides.setdefault(role, {}).update(clean)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._overrides, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"role": role, **self.roles()[role]}