"""launchd adapter for the Ollama service (macOS).

Process ownership belongs to launchd only. This adapter never kills arbitrary
processes; it bootstraps / bootouts / kickstarts the configured LaunchAgent and
reports honest job state so the manager can detect external port ownership.
"""

import asyncio
import logging
import os
import re
import shutil
from pathlib import Path

from workbench.core.errors import LaunchdError, NotFoundError

logger = logging.getLogger(__name__)


class LaunchdAdapter:
    def __init__(self, label: str, plist_path: str) -> None:
        self.label = label
        self.plist_path = Path(plist_path).expanduser()
        self.domain_target = f"gui/{os.getuid()}/{label}"
        # In Docker (Linux) there is no launchctl: service control degrades honestly.
        self.available = shutil.which("launchctl") is not None

    async def _run(self, *args: str) -> tuple[int, str, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                "launchctl",
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise LaunchdError(f"无法执行 launchctl：{exc}") from exc
        stdout, stderr = await proc.communicate()
        return (
            proc.returncode or 0,
            stdout.decode("utf-8", "replace"),
            stderr.decode("utf-8", "replace"),
        )

    async def job_state(self) -> dict:
        """Parse `launchctl print` into a structured job state."""
        if not self.available:
            return {"loaded": False, "state": "unavailable", "pid": None, "runs": None,
                    "last_exit_code": None}
        code, out, _err = await self._run("print", self.domain_target)
        if code != 0:
            # 113 / 3: service not loaded in this domain.
            return {"loaded": False, "state": "not_loaded", "pid": None, "runs": None,
                    "last_exit_code": None}

        def find(pattern: str) -> str | None:
            match = re.search(pattern, out, re.MULTILINE)
            return match.group(1).strip() if match else None

        state = find(r"^\s*state = (.+)$") or "unknown"
        pid_raw = find(r"^\s*pid = (\d+)")
        runs_raw = find(r"^\s*runs = (\d+)")
        exit_raw = find(r"^\s*last exit code = (-?\d+)")
        return {
            "loaded": True,
            "state": state,
            "pid": int(pid_raw) if pid_raw else None,
            "runs": int(runs_raw) if runs_raw else None,
            "last_exit_code": int(exit_raw) if exit_raw else None,
        }

    async def bootstrap(self) -> None:
        if not self.plist_path.exists():
            raise NotFoundError(f"LaunchAgent plist 不存在：{self.plist_path}")
        code, out, err = await self._run("bootstrap", f"gui/{os.getuid()}", str(self.plist_path))
        if code != 0:
            # Idempotent: already-loaded is fine; verify via job state.
            state = await self.job_state()
            if not state["loaded"]:
                hint = (
                    "。code=5 常见于从后台/SSH 等非 GUI 会话调用，请在用户终端执行："
                    f"launchctl bootstrap gui/{os.getuid()} {self.plist_path}"
                    if code == 5
                    else ""
                )
                raise LaunchdError(
                    f"launchctl bootstrap 失败（code={code}）：{err.strip() or out.strip()}{hint}"
                )

    async def bootout(self) -> None:
        code, out, err = await self._run("bootout", self.domain_target)
        if code != 0:
            # Idempotent: not-loaded is fine; verify via job state.
            state = await self.job_state()
            if state["loaded"]:
                raise LaunchdError(
                    f"launchctl bootout 失败（code={code}）：{err.strip() or out.strip()}"
                )

    async def kickstart(self, restart: bool = True) -> None:
        args = ["kickstart"]
        if restart:
            args.append("-k")
        args.append(self.domain_target)
        code, out, err = await self._run(*args)
        if code != 0:
            raise LaunchdError(f"launchctl kickstart 失败（code={code}）：{err.strip() or out.strip()}")