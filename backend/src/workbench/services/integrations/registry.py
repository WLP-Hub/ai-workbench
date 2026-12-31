"""Tool registry: safe builtins + allowlisted HTTP tools with approval gating.

Agents never fetch arbitrary URLs: an HTTP tool must be registered, its host
must be in WORKBENCH_TOOL_ALLOWED_HOSTS, and non-GET tools require approval by
default. Calculator uses an AST whitelist (no eval of arbitrary code).
"""

import ast
import json
import logging
import operator
import re
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx

from workbench.core.config import Settings
from workbench.core.errors import ApprovalRequiredError, BadRequestError, NotFoundError
from workbench.services.storage.stores import ToolStore

logger = logging.getLogger(__name__)

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
_MAX_BODY_CHARS = 4000

BUILTIN_TOOLS = [
    {
        "name": "current_time",
        "kind": "builtin",
        "description": "返回当前 UTC 与本地时间（只读，安全）。",
        "config": {},
        "requires_approval": False,
    },
    {
        "name": "calculator",
        "kind": "builtin",
        "description": "计算数学表达式，参数 {\"expression\": \"(1+2)*3\"}。仅允许数字与四则/幂运算。",
        "config": {},
        "requires_approval": False,
    },
]

_ALLOWED_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_OPS:
        return _ALLOWED_OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_OPS:
        return _ALLOWED_OPS[type(node.op)](_safe_eval(node.operand))
    raise BadRequestError("表达式包含不允许的语法，仅支持数字与 + - * / ** % // 运算。")


class ToolService:
    def __init__(self, store: ToolStore, settings: Settings) -> None:
        self._store = store
        self._settings = settings

    async def seed_builtins(self) -> None:
        for tool in BUILTIN_TOOLS:
            if await self._store.get(tool["name"]) is None:
                await self._store.upsert(tool)

    async def list_tools(self) -> list[dict]:
        return await self._store.list()

    async def register_http(self, spec: dict) -> dict:
        name = str(spec.get("name", "")).strip()
        url = str(spec.get("url", "")).strip()
        method = str(spec.get("method", "GET")).upper()
        if not _NAME_RE.match(name):
            raise BadRequestError("工具名需为小写字母开头的 2-40 位字母/数字/下划线。")
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            raise BadRequestError(f"不支持的 HTTP 方法：{method}")
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise BadRequestError("URL 必须为 http/https 且包含主机名。")
        if parsed.hostname not in self._settings.tool_allowed_hosts:
            raise BadRequestError(
                f"主机 {parsed.hostname} 不在白名单内。",
                details={"allowed_hosts": self._settings.tool_allowed_hosts},
            )
        approval_flag = spec.get("requires_approval")
        requires_approval = (method != "GET") if approval_flag is None else bool(approval_flag)
        return await self._store.upsert({
            "name": name,
            "kind": "http",
            "description": spec.get("description", ""),
            "config": {
                "method": method,
                "url": url,
                "headers": spec.get("headers", {}),
                "timeout_seconds": min(float(spec.get("timeout_seconds", 15)), 60),
            },
            "requires_approval": requires_approval,
            "enabled": bool(spec.get("enabled", True)),
        })

    async def delete(self, name: str) -> None:
        tool = await self._store.get(name)
        if tool is None:
            raise NotFoundError(f"工具不存在：{name}")
        if tool["kind"] == "builtin":
            raise BadRequestError("内置工具不可删除，可禁用。")
        await self._store.delete(name)

    async def execute(self, name: str, args: dict, *, approved: bool = False) -> dict:
        tool = await self._store.get(name)
        if tool is None:
            raise NotFoundError(f"工具不存在：{name}")
        if not tool["enabled"]:
            raise BadRequestError(f"工具已禁用：{name}")
        if tool["requires_approval"] and not approved:
            raise ApprovalRequiredError(
                f"工具 {name} 需要人工审批后才能执行。",
                details={"tool": name, "args": args},
            )
        if tool["kind"] == "builtin":
            return self._run_builtin(name, args)
        return await self._run_http(tool, args)

    def _run_builtin(self, name: str, args: dict) -> dict:
        if name == "current_time":
            now = datetime.now(UTC)
            return {"utc": now.isoformat(timespec="seconds"),
                    "local": datetime.now().astimezone().isoformat(timespec="seconds")}
        if name == "calculator":
            expression = str(args.get("expression", "")).strip()
            if not expression or len(expression) > 200:
                raise BadRequestError("expression 必填且不超过 200 字符。")
            try:
                value = _safe_eval(ast.parse(expression, mode="eval"))
            except (SyntaxError, ZeroDivisionError, OverflowError, ValueError) as exc:
                raise BadRequestError(f"表达式计算失败：{exc}") from exc
            return {"expression": expression, "value": value}
        raise NotFoundError(f"未知内置工具：{name}")

    async def _run_http(self, tool: dict, args: dict) -> dict:
        config = tool["config"]
        url = str(config["url"])
        try:
            url = url.format_map({k: str(v) for k, v in args.items()})
        except KeyError as exc:
            raise BadRequestError(f"URL 模板缺少参数：{exc}") from exc
        parsed = urlparse(url)
        if parsed.hostname not in self._settings.tool_allowed_hosts:
            raise BadRequestError(f"主机 {parsed.hostname} 不在白名单内（参数替换后重新校验）。")
        method = config.get("method", "GET")
        request_kwargs: dict = {"headers": config.get("headers", {})}
        if method == "GET":
            request_kwargs["params"] = {k: v for k, v in args.items() if f"{{{k}}}" not in config["url"]}
        else:
            request_kwargs["json"] = args
        async with httpx.AsyncClient(timeout=config.get("timeout_seconds", 15)) as client:
            response = await client.request(method, url, **request_kwargs)
        body = response.text[:_MAX_BODY_CHARS]
        result: dict = {"status": response.status_code, "body": body}
        try:
            result["json"] = json.loads(response.text)
        except ValueError:
            pass
        return result