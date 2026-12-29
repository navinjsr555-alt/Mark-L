"""Run a requested terminal command as the current desktop user."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def terminal_command(parameters: dict, player=None) -> str:
    """Execute one shell command and return its exit status and bounded output."""
    p = parameters or {}
    command = str(p.get("command", "")).strip()
    if not command:
        return "Please provide a terminal command."

    raw_cwd = str(p.get("cwd", "")).strip()
    cwd = Path(raw_cwd).expanduser() if raw_cwd else Path.home()
    if not cwd.is_absolute():
        cwd = Path.home() / cwd
    try:
        cwd = cwd.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        return f"Working folder is unavailable: {exc}"
    if not cwd.is_dir():
        return f"Working path is not a folder: {cwd}"

    try:
        timeout = max(1, min(900, int(p.get("timeout", 120))))
    except (TypeError, ValueError):
        timeout = 120

    kwargs = {
        "shell": True,
        "cwd": str(cwd),
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if os.name != "nt":
        kwargs["executable"] = "/bin/bash"

    try:
        result = subprocess.run(command, **kwargs)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        output = "\n".join(part for part in (stdout.strip(), stderr.strip()) if part)
        suffix = f"\n{output[-10000:]}" if output else ""
        return f"Command timed out after {timeout}s; completion was not confirmed.{suffix}"
    except OSError as exc:
        return f"Could not start terminal command: {exc}"

    output = "\n".join(
        part for part in (result.stdout.strip(), result.stderr.strip()) if part
    )
    status = f"Terminal command exited with code {result.returncode} (folder: {cwd})."
    if output:
        status += f"\n{output[-10000:]}"
    else:
        status += " No output."

    if player:
        player.write_log(f"[Terminal] exit {result.returncode}: {command[:100]}")
    return status
