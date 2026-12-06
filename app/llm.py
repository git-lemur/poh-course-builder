"""Abacus.AI RouteLLM client (OpenAI-compatible chat completions)."""
import base64
import json
import re

import httpx

from . import config


class LLMError(RuntimeError):
    pass


# token usage reported by the API for the most recent chat() call (None when the API does not report it)
LAST_USAGE = {}


def _require_key():
    if not config.ABACUS_API_KEY:
        raise LLMError("ABACUS_API_KEY is not configured. Set it in docker-compose.yml / .env to run AI jobs.")


def chat(messages, model=None, temperature=0.2, max_tokens=8000) -> str:
    _require_key()
    try:
        r = httpx.post(
            config.ABACUS_BASE_URL.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {config.ABACUS_API_KEY}"},
            json={"model": model or config.ABACUS_TEXT_MODEL, "messages": messages,
                  "temperature": temperature, "max_tokens": max_tokens},
            timeout=config.LLM_TIMEOUT,
        )
    except httpx.HTTPError as e:
        raise LLMError(f"Abacus.AI request failed: {e}") from e
    if r.status_code >= 400:
        raise LLMError(f"Abacus.AI API error {r.status_code}: {r.text[:500]}")
    body = r.json()
    LAST_USAGE.clear()
    LAST_USAGE.update(body.get("usage") or {})
    return body["choices"][0]["message"]["content"] or ""


def parse_json(text: str):
    """Extract the first JSON object/array from a model reply."""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise LLMError("Model did not return JSON")
    end = max(text.rfind("}"), text.rfind("]"))
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        raise LLMError(f"Invalid JSON from model: {e}") from e


def chat_json(system: str, user: str, model=None, retries=2, max_tokens=8000):
    last = None
    for _ in range(retries + 1):
        try:
            return parse_json(chat([{"role": "system", "content": system}, {"role": "user", "content": user}], model=model,
                                   max_tokens=max_tokens))
        except LLMError as e:
            if "not configured" in str(e):
                raise
            last = e
    raise last


def vision_json(system: str, prompt: str, image_path: str):
    b64 = base64.b64encode(open(image_path, "rb").read()).decode()
    msgs = [{"role": "system", "content": system},
            {"role": "user", "content": [{"type": "text", "text": prompt},
                                         {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}]}]
    # Some vision models occasionally refuse harmless diagrams; retry once with a fallback model.
    models = [config.ABACUS_VISION_MODEL] + [m for m in [config.ABACUS_VISION_FALLBACK_MODEL]
                                             if m and m != config.ABACUS_VISION_MODEL]
    last = None
    for m in models:
        try:
            return parse_json(chat(msgs, model=m, max_tokens=3000))
        except LLMError as e:
            last = e
    raise last
