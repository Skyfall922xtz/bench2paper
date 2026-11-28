"""Minimal OpenAI-compatible chat client for Tier-3 adapter synthesis.

Stdlib only (urllib/json/os) — no httpx dependency. Temperature 0, YAML-only
output contract; markdown code fences are stripped so callers get raw YAML.
Any transport/HTTP/shape failure raises RuntimeError so the synthesizer can
fall back to deterministic structural inference.
"""
from __future__ import annotations

import json
import os
import urllib.request


def llm_available() -> bool:
    """True when an API key is configured (OpenAI or B2P override)."""
    return bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("B2P_LLM_API_KEY"))


def _strip_fences(text: str) -> str:
    """Remove a leading/trailing markdown code fence (```yaml ... ```)."""
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines).strip()
    return t


def chat_yaml(system: str, user: str, model: str | None = None) -> str:
    """POST a two-message chat completion; return the raw YAML content.

    base = env OPENAI_BASE_URL or https://api.openai.com/v1;
    model = env B2P_MODEL or ``model`` arg or gpt-4o-mini; temperature 0.
    Raises RuntimeError on missing key, transport error, non-200, or a
    malformed/empty response.
    """
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("B2P_LLM_API_KEY")
    if not key:
        raise RuntimeError("no LLM API key configured (OPENAI_API_KEY / B2P_LLM_API_KEY)")
    base = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    chosen = os.environ.get("B2P_MODEL") or model or "gpt-4o-mini"
    payload = {
        "model": chosen,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = resp.status
            body = resp.read()
    except Exception as exc:  # URLError, HTTPError, timeout, socket errors
        raise RuntimeError(f"LLM request failed: {exc}") from exc
    if status != 200:
        raise RuntimeError(f"LLM HTTP {status}: {body[:500]!r}")
    try:
        data = json.loads(body)
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:
        raise RuntimeError(f"LLM response malformed: {exc}") from exc
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("LLM returned empty content")
    return _strip_fences(content)