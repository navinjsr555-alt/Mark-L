"""Dual-Engine Hybrid LLM Routing System (Google Gemini API + Local Ollama Qwen).

Primary LLM: Google Gemini API (gemini-3.5-flash-lite / gemini-2.0-flash / gemini-1.5-flash)
Fallback LLM: Local Ollama (qwen2.5 / qwen2.5-coder) via HTTP at http://localhost:11434

Auto-Switch Trigger: Catches Rate Limits (HTTP 429), Network Errors, and Quota Exceeded exceptions,
silently failing over to Ollama without crashing the agent session.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"


class HybridLLMError(RuntimeError):
    """Both configured LLM backends failed."""


def _config() -> dict[str, Any]:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _ollama_text(prompt: str, system: str | None, timeout: int) -> str:
    cfg = _config()
    url = str(cfg.get("ollama_url", "http://localhost:11434")).rstrip("/")
    configured_model = str(cfg.get("ollama_model", "qwen2.5")).strip()
    model = configured_model or "qwen2.5"
    try:
        response = requests.get(f"{url}/api/tags", timeout=min(timeout, 10))
        response.raise_for_status()
        installed = [
            str(item.get("name", "")).strip()
            for item in response.json().get("models", [])
            if isinstance(item, dict) and item.get("name")
        ]
        if installed:
            model_base = model.split(":", 1)[0].lower()
            matches = [name for name in installed if name.split(":", 1)[0].lower() == model_base]
            if not matches:
                matches = [
                    name for name in installed
                    if name.split(":", 1)[0].lower().startswith(model_base)
                ]
            if not matches and model_base == "qwen":
                matches = [name for name in installed if name.lower().startswith("qwen")]
            if matches:
                model = sorted(matches, key=lambda name: ("coder" not in name.lower(), name))[0]
            elif model not in installed:
                raise RuntimeError(
                    f"Configured Ollama model '{configured_model}' is not installed. "
                    f"Installed models: {', '.join(installed)}"
                )
    except requests.RequestException:
        # Continue with the configured name; the chat request reports a useful error.
        pass
    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    try:
        response = requests.post(
            f"{url}/api/chat",
            json={
                "model": model,
                "messages": messages,
                "stream": False,
                "keep_alive": -1,
                "options": {"num_predict": 4096, "temperature": 0.2},
            },
            timeout=timeout,
        )
        response.raise_for_status()
        text = (response.json().get("message", {}).get("content") or "").strip()
        if not text:
            raise RuntimeError("Ollama returned an empty response")
        return text
    except Exception as e:
        raise RuntimeError(f"Ollama connection error on {url} (model={model}): {e}") from e


def _ensure_ollama_running(timeout: int = 15) -> bool:
    """Start the local Ollama service on demand for the Gemini fallback."""
    cfg = _config()
    url = str(cfg.get("ollama_url", "http://localhost:11434")).rstrip("/")
    try:
        if requests.get(f"{url}/api/tags", timeout=2).status_code == 200:
            return True
    except requests.RequestException:
        pass

    parsed = urlparse(url)
    if parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        return False
    executable = shutil.which("ollama")
    if not executable:
        return False
    try:
        subprocess.Popen(
            [executable, "serve"], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError:
        # A parallel Mark-L request or another app may have started Ollama.
        pass

    deadline = time.monotonic() + max(1, timeout)
    while time.monotonic() < deadline:
        time.sleep(0.5)
        try:
            if requests.get(f"{url}/api/tags", timeout=2).status_code == 200:
                print("[HybridLLM] Local Ollama fallback is ready.")
                return True
        except requests.RequestException:
            continue
    return False


def _gemini_text(prompt: str, system: str | None) -> str:
    cfg = _config()
    api_key = str(cfg.get("gemini_api_key", "")).strip()
    if not api_key:
        raise RuntimeError("gemini_api_key is not configured")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system,
        temperature=0.2,
        max_output_tokens=1200,
    )
    model_name = str(cfg.get("gemini_model", "gemini-3.5-flash-lite"))
    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=config,
    )
    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response")
    return text


def generate_text(prompt: str, *, system: str | None = None, timeout: int = 120) -> str:
    """Generate text with Gemini first and Ollama Qwen as an automatic silent fallback.

    Triggers on HTTP 429, network timeouts, quota limits, or general API errors.
    """
    try:
        return _gemini_text(prompt, system)
    except Exception as gemini_error:
        print(f"[HybridLLM] ⚠️ Gemini unavailable ({type(gemini_error).__name__}: {gemini_error}) — failing over to local Ollama.")
        try:
            _ensure_ollama_running(timeout=min(timeout, 15))
            return _ollama_text(prompt, system, timeout)
        except Exception as ollama_error:
            raise HybridLLMError(
                "Both Gemini API and local Ollama Qwen backends failed. "
                f"Gemini: {gemini_error}; Ollama: {ollama_error}"
            ) from ollama_error


class HybridLLMRouter:
    """Dual-engine router encapsulating Primary (Gemini) and Fallback (Ollama Qwen)."""

    def __init__(self, primary_model: str = "gemini-3.5-flash-lite", fallback_model: str = "qwen2.5"):
        self.primary_model = primary_model
        self.fallback_model = fallback_model

    def query(self, prompt: str, system_instruction: str | None = None, timeout: int = 60) -> str:
        return generate_text(prompt, system=system_instruction, timeout=timeout)
