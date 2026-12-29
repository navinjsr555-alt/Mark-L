"""Local website preview and explicit Vercel/Render deployment actions."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path


_PREVIEW_PROCESSES: dict[str, tuple[subprocess.Popen, str]] = {}


def _project_path(raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.home() / "Desktop" / path
    return path.resolve()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _preview(project_dir: Path) -> str:
    if not project_dir.is_dir():
        return f"Website folder not found: {project_dir}"
    if not (project_dir / "index.html").is_file():
        return f"No index.html found in {project_dir}"

    key = str(project_dir)
    prior = _PREVIEW_PROCESSES.get(key)
    if prior and prior[0].poll() is None:
        return f"Preview server is already running at {prior[1]} (project: {project_dir})."

    package = {}
    try:
        package = json.loads((project_dir / "package.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass

    npm = shutil.which("npm")
    scripts = package.get("scripts", {}) if isinstance(package, dict) else {}
    port = _free_port()
    if scripts.get("dev") and npm:
        command = [npm, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(port)]
    else:
        command = [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"]

    log_path = Path(tempfile.gettempdir()) / f"markl-web-preview-{port}.log"
    try:
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command, cwd=str(project_dir), stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
        time.sleep(0.8)
        if process.poll() is not None:
            output = log_path.read_text(encoding="utf-8", errors="replace")[-1200:]
            return f"Preview server failed to start. Details: {output}"
        url = f"http://127.0.0.1:{port}/"
        _PREVIEW_PROCESSES[key] = (process, url)
        try:
            webbrowser.open(url)
        except Exception:
            pass
        return f"Preview is running at {url} (project: {project_dir})."
    except OSError as exc:
        return f"Could not start the local preview: {exc}"


def _stop_preview(project_dir: Path) -> str:
    entry = _PREVIEW_PROCESSES.pop(str(project_dir), None)
    if not entry or entry[0].poll() is not None:
        return f"No active preview server was found for {project_dir}."
    process, url = entry
    process.terminate()
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=2)
    return f"Stopped the local preview at {url}."


def _deploy_vercel(project_dir: Path, production: bool, timeout: int) -> str:
    vercel = shutil.which("vercel")
    if vercel:
        command = [vercel, "deploy", "--yes"]
    else:
        npx = shutil.which("npx")
        if not npx:
            return "Vercel deployment is unavailable because neither Vercel CLI nor npx is installed. Install Node.js and sign in with 'vercel login'."
        command = [npx, "--yes", "vercel", "deploy", "--yes"]
    if production:
        command.append("--prod")
    try:
        result = subprocess.run(
            command, cwd=str(project_dir), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"Vercel deployment exceeded {timeout} seconds. Check the Vercel dashboard before retrying."
    except OSError as exc:
        return f"Could not start Vercel deployment: {exc}"

    output = (result.stdout + "\n" + result.stderr).strip()
    if result.returncode != 0:
        return f"Vercel deployment failed (exit {result.returncode}).\n{output[-2500:]}"

    urls = re.findall(r"https://[A-Za-z0-9._-]+\.vercel\.app(?:/[^\s]*)?", output)
    mode = "production" if production else "preview"
    note = " Vercel may publish the first deployment of a new project to production even without --prod." if not production else ""
    deployed_url = urls[-1] if urls else "Vercel reported success but returned no deployment URL."
    return f"Vercel {mode} deployment completed. {deployed_url}{note}"


def _deploy_render(project_dir: Path, service_id: str, production: bool, timeout: int) -> str:
    del project_dir  # Render deploys the latest commit from its configured Git service.
    if not production:
        return "Render deploys the configured service publicly. Set production=true only when the user asks to publish it."
    render = shutil.which("render")
    if not render:
        return "Render deployment is unavailable because the Render CLI is not installed. Install and sign in to the Render CLI, then retry."
    service_id = (service_id or os.environ.get("RENDER_SERVICE_ID", "")).strip()
    if not service_id:
        return "Render needs the target service ID. Set RENDER_SERVICE_ID or provide service_id."
    if not re.fullmatch(r"[A-Za-z0-9_-]+", service_id):
        return "Render service ID has an invalid format."
    try:
        result = subprocess.run(
            [render, "deploys", "create", service_id], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"Render deployment exceeded {timeout} seconds. Check the Render dashboard before retrying."
    except OSError as exc:
        return f"Could not start Render deployment: {exc}"

    output = (result.stdout + "\n" + result.stderr).strip()
    if result.returncode != 0:
        return f"Render deployment failed (exit {result.returncode}).\n{output[-2500:]}"
    urls = re.findall(r"https://[^\s<>\"']+", output)
    url = urls[-1].rstrip(".,)") if urls else ""
    url_note = f" Live URL: {url}" if url else " The CLI did not return a live URL."
    return f"Render deployment request completed for service {service_id}.{url_note} Render deploys its latest commit from the connected repository.\n{output[-1200:]}"


def web_project(parameters: dict, player=None) -> str:
    """Start or stop a local preview, or deploy a website after an explicit request."""
    p = parameters or {}
    action = str(p.get("action", "deploy")).strip().lower()
    raw_path = str(p.get("project_path", "")).strip()
    if not raw_path:
        return "Provide the website project folder path."
    project_dir = _project_path(raw_path)
    if action == "preview":
        result = _preview(project_dir)
    elif action == "stop_preview":
        result = _stop_preview(project_dir)
    elif action == "deploy":
        if not project_dir.is_dir():
            return f"Website folder not found: {project_dir}"
        provider = str(p.get("provider", "")).strip().lower()
        production = bool(p.get("production", False))
        try:
            timeout = max(30, min(900, int(p.get("timeout", 600))))
        except (TypeError, ValueError):
            timeout = 600
        if provider == "vercel":
            result = _deploy_vercel(project_dir, production, timeout)
        elif provider == "render":
            result = _deploy_render(project_dir, str(p.get("service_id", "")), production, timeout)
        else:
            result = "Choose a supported hosting provider: vercel or render."
    else:
        return "Use action preview, stop_preview or deploy."

    if player:
        player.write_log(f"[Website] {result[:220]}")
    return result
