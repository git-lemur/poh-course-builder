"""Manual finder: locate a publicly available PIM/POH PDF for an aircraft.

Isolated behind `ManualSearchProvider` so the search backend can be swapped
(e.g. a dedicated web-search API) without touching the pipeline.
"""
import os
import uuid

import fitz
import httpx

from . import config, llm

SEARCH_SYSTEM = (
    "You locate official, publicly and legally downloadable aircraft manuals (POH / PIM / AFM). Use web search if you "
    "have it; otherwise use direct PDF URLs you know are published by the manufacturer, the FAA (faa.gov) or another "
    "official/public source. Every URL you return is downloaded and checked automatically (page count, legible text, "
    "correct model, standard POH sections) and rejected if it fails, so list plausible official links but do not make "
    "up URL paths. Return ONLY JSON: {\"candidates\":[{\"url\":\"direct https link to a PDF\",\"title\":\"...\","
    "\"publisher\":\"...\"}]} with up to 6 candidates, best first, or {\"candidates\":[]} if you know none."
)


class ManualSearchProvider:
    def candidates(self, make: str, model: str, variant: str) -> list[dict]:
        raise NotImplementedError


class AbacusLLMSearch(ManualSearchProvider):
    """Asks a search-capable Abacus.AI RouteLLM model for candidate PDF URLs."""

    def candidates(self, make, model, variant):
        q = f"Find the Pilot's Operating Handbook (POH) / Pilot Information Manual (PIM) PDF for the {make} {model} {variant}".strip()
        data = llm.chat_json(SEARCH_SYSTEM, q, model=config.ABACUS_SEARCH_MODEL)
        return [c for c in data.get("candidates", []) if str(c.get("url", "")).startswith("http")]


PROVIDERS = {"abacus_llm": AbacusLLMSearch}


def provider() -> ManualSearchProvider:
    return PROVIDERS.get(config.MANUAL_SEARCH_PROVIDER, AbacusLLMSearch)()


def assess_pdf(path: str, make: str, model: str) -> dict:
    """Quality gate: complete, text-extractable, correct model, not a fragment."""
    try:
        doc = fitz.open(path)
    except Exception as e:
        return {"ok": False, "reason": f"not a readable PDF ({e})"}
    pages = doc.page_count
    texts = [doc[i].get_text() for i in range(pages)]
    text_pages = sum(1 for t in texts if len(t.strip()) > 200)
    full = " ".join(texts).lower()
    res = {"pages": pages, "text_pages": text_pages}
    if pages < 30:
        return {**res, "ok": False, "reason": "too short to be a complete manual"}
    if text_pages / pages < 0.6:
        return {**res, "ok": False, "reason": "mostly scanned / not legible as text"}
    if model.lower() not in full:
        return {**res, "ok": False, "reason": f"model '{model}' not mentioned in the document"}
    hits = sum(k in full for k in ("limitations", "emergency procedures", "normal procedures", "performance", "weight and balance"))
    if hits < 3:
        return {**res, "ok": False, "reason": "missing standard POH sections"}
    return {**res, "ok": True, "reason": "passed checks"}


def find_manual(make, model, variant, log) -> tuple[str | None, str | None, list]:
    """Return (local_path, url, attempts) of the first acceptable candidate."""
    tried = []
    os.makedirs(config.DOCS_DIR, exist_ok=True)
    for c in provider().candidates(make, model, variant):
        url = c["url"]
        log(f"Checking candidate {url}")
        path = os.path.join(config.DOCS_DIR, f"{uuid.uuid4().hex}.pdf")
        try:
            with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
                r.raise_for_status()
                with open(path, "wb") as f:
                    for chunk in r.iter_bytes():
                        f.write(chunk)
            q = assess_pdf(path, make, model)
        except Exception as e:
            q = {"ok": False, "reason": f"download failed: {e}"}
        tried.append({"url": url, **q})
        if q["ok"]:
            return path, url, tried
        if os.path.exists(path):
            os.remove(path)
    return None, None, tried
