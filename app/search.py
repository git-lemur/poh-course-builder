"""Manual finder: locate a publicly available POH / PIM / AFM PDF for an aircraft.

Flow (see `find_manual`):
  1. build a few web queries from make / model / variant
  2. ask one or more pluggable web-search providers for result URLs
  3. for each candidate (capped): HEAD + streamed GET, require a real PDF (content type and %PDF magic bytes)
     under a size limit
  4. structural quality gate (pages, legible text, standard POH sections)
  5. the LLM reads the first pages and confirms it is the POH/PIM/AFM for THIS aircraft (or an official FAA
     publication) and scores it
  6. rank, keep the best, report every rejected candidate with its reason

Providers (SEARCH_PROVIDER / MANUAL_SEARCH_PROVIDERS, comma-separated, default "abacus_agent"):
  abacus_agent  LLM-driven search + vet agent (see search_agent.py); uses Abacus.AI web search plus any other
                providers listed after it as search backends
  abacus      Abacus.AI web search (same ABACUS_API_KEY as the AI features; no extra key)
  duckduckgo  DuckDuckGo HTML endpoint (no key at all)
  brave       Brave Search API (BRAVE_API_KEY)
  tavily      Tavily search API (TAVILY_API_KEY)
"auto" = brave and tavily if their keys are set, then abacus if ABACUS_API_KEY is set, then duckduckgo.

Politeness: one search request per query and provider, at most MANUAL_SEARCH_MAX_CANDIDATES downloads, timeouts on
every request, an identifying User-Agent, and no retry loops.
"""
import html
import os
import re
import urllib.parse
import uuid

import fitz
import httpx

from . import config, llm

UA = f"{config.APP_NAME}-ManualFinder/1.0 (+aircraft training course builder; contact: site admin)"
SEARCH_TIMEOUT = 30
HEAD_TIMEOUT = 20
DOWNLOAD_TIMEOUT = 120


# ---------- search providers ----------

class SearchProvider:
    name = "base"

    def available(self) -> bool:
        return True

    def search(self, query: str, n: int) -> list[dict]:
        """Return [{"url","title","snippet"}]."""
        raise NotImplementedError


class AbacusWebSearch(SearchProvider):
    """Abacus.AI web search (the same backend ChatLLM uses for its Web Search tool)."""
    name = "abacus"

    def available(self):
        return bool(config.ABACUS_API_KEY)

    def search(self, query, n):
        import abacusai  # imported lazily: only needed for this provider
        client = abacusai.ApiClient(api_key=config.ABACUS_API_KEY, skip_version_check=True)
        res = client.search_web_for_llm(queries=[query], max_results=n, safe=True)
        out = []
        for r in (res.to_dict().get("search_results") or [])[:n]:
            if r.get("url"):
                out.append({"url": r["url"], "title": str(r.get("title") or ""), "snippet": str(r.get("snippet") or "")[:300]})
        return out


class DuckDuckGoSearch(SearchProvider):
    """DuckDuckGo's HTML endpoint. No key; may be rate-limited or blocked from some data-centre IPs."""
    name = "duckduckgo"

    def search(self, query, n):
        r = httpx.post("https://html.duckduckgo.com/html/", data={"q": query}, timeout=SEARCH_TIMEOUT,
                       headers={"User-Agent": UA}, follow_redirects=True)
        r.raise_for_status()
        out = []
        for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S):
            url = html.unescape(m.group(1))
            if url.startswith("//duckduckgo.com/l/") or "uddg=" in url:  # redirect wrapper
                url = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("uddg", [url])[0]
            if url.startswith("http"):
                out.append({"url": url, "title": re.sub(r"<[^>]+>", "", html.unescape(m.group(2))), "snippet": ""})
            if len(out) >= n:
                break
        return out


class BraveSearch(SearchProvider):
    name = "brave"

    def available(self):
        return bool(config.BRAVE_API_KEY)

    def search(self, query, n):
        r = httpx.get("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": min(n, 20)},
                      headers={"X-Subscription-Token": config.BRAVE_API_KEY, "Accept": "application/json",
                               "User-Agent": UA}, timeout=SEARCH_TIMEOUT)
        r.raise_for_status()
        return [{"url": x["url"], "title": x.get("title", ""), "snippet": x.get("description", "")[:300]}
                for x in r.json().get("web", {}).get("results", [])[:n] if x.get("url")]


class TavilySearch(SearchProvider):
    name = "tavily"

    def available(self):
        return bool(config.TAVILY_API_KEY)

    def search(self, query, n):
        r = httpx.post("https://api.tavily.com/search", json={"query": query, "max_results": min(n, 20)},
                       headers={"Authorization": f"Bearer {config.TAVILY_API_KEY}", "User-Agent": UA},
                       timeout=SEARCH_TIMEOUT)
        r.raise_for_status()
        return [{"url": x["url"], "title": x.get("title", ""), "snippet": x.get("content", "")[:300]}
                for x in r.json().get("results", [])[:n] if x.get("url")]


PROVIDERS = {p.name: p for p in (AbacusWebSearch, DuckDuckGoSearch, BraveSearch, TavilySearch)}


def _names():
    return [x.strip().lower() for x in config.MANUAL_SEARCH_PROVIDERS.split(",") if x.strip()]


def providers() -> list[SearchProvider]:
    if config.MOCK_LLM:
        return []  # mock/test mode never touches the network
    names = _names()
    if names and names[0] == "abacus_agent":
        names = ["abacus"] + [n for n in names[1:] if n != "abacus"]
    if not names or names == ["auto"]:
        names = ["brave", "tavily", "abacus", "duckduckgo"]
    out = [PROVIDERS[n]() for n in names if n in PROVIDERS]
    return [p for p in out if p.available()]


def build_queries(make, model, variant) -> list[str]:
    ac = " ".join(x for x in (make, model, variant) if x).strip()
    return [f"{ac} pilot operating handbook pdf",
            f"{ac} pilot information manual pdf",
            f"{ac} POH AFM filetype:pdf"]


def gather_candidates(make, model, variant, log) -> tuple[list[dict], list[dict]]:
    """Run the queries on the providers (in order) until enough unique URLs are collected."""
    seen, cands, errors = set(), [], []
    want = config.MANUAL_SEARCH_MAX_CANDIDATES * 3
    for p in providers():
        for q in build_queries(make, model, variant):
            try:
                results = p.search(q, 10)
                log(f"[{p.name}] '{q}': {len(results)} results")
            except Exception as e:
                errors.append({"provider": p.name, "error": f"{type(e).__name__}: {str(e)[:200]}"})
                log(f"[{p.name}] search failed: {type(e).__name__}")
                break  # no retry loops: skip to the next provider
            for r in results:
                key = r["url"].split("#")[0]
                if key not in seen:
                    seen.add(key)
                    cands.append({**r, "provider": p.name})
        if len(cands) >= want:
            break
    # likely PDFs first (URL ends in .pdf), keep search order otherwise
    cands.sort(key=lambda c: 0 if urllib.parse.urlparse(c["url"]).path.lower().endswith(".pdf") else 1)
    return cands, errors


# ---------- candidate checks ----------

def download_pdf(url, path) -> dict:
    """HEAD then streamed GET. Require a real PDF under the size limit. Returns {"ok", "reason", "bytes"}."""
    limit = config.MANUAL_MAX_PDF_MB * 1024 * 1024
    headers = {"User-Agent": UA, "Accept": "application/pdf,*/*;q=0.5"}
    with httpx.Client(timeout=HEAD_TIMEOUT, follow_redirects=True, headers=headers) as c:
        try:
            h = c.head(url)
            ctype = h.headers.get("content-type", "").lower()
            size = int(h.headers.get("content-length") or 0)
            if h.status_code < 400:
                if ctype and not any(t in ctype for t in ("pdf", "octet-stream", "binary")):
                    return {"ok": False, "reason": f"not a PDF ({ctype.split(';')[0]})"}
                if size > limit:
                    return {"ok": False, "reason": f"too large ({size // 1048576} MB > {config.MANUAL_MAX_PDF_MB} MB)"}
        except httpx.HTTPError:
            pass  # some servers reject HEAD; the GET below decides
        total = 0
        with c.stream("GET", url, timeout=DOWNLOAD_TIMEOUT) as r:
            if r.status_code >= 400:
                return {"ok": False, "reason": f"HTTP {r.status_code}"}
            with open(path, "wb") as f:
                for chunk in r.iter_bytes(65536):
                    if total == 0 and not chunk.lstrip()[:5].startswith(b"%PDF-"):
                        return {"ok": False, "reason": "not a PDF (no %PDF header)"}
                    total += len(chunk)
                    if total > limit:
                        return {"ok": False, "reason": f"too large (> {config.MANUAL_MAX_PDF_MB} MB)"}
                    f.write(chunk)
    return {"ok": True, "reason": "", "bytes": total}


SECTION_WORDS = ("limitations", "emergency procedures", "normal procedures", "performance", "weight and balance",
                 "weight & balance", "systems description", "airplane & systems", "airplane and systems")


def assess_pdf(path: str, make: str, model: str) -> dict:
    """Structural quality gate: complete, text-extractable, standard POH sections."""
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
        return {**res, "ok": False, "reason": f"too short to be a complete manual ({pages} pages)"}
    if text_pages / pages < 0.6:
        return {**res, "ok": False, "reason": "mostly scanned / not legible as text"}
    squash = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if squash(model) not in squash(full[:400000]):
        return {**res, "ok": False, "reason": f"model '{model}' not mentioned in the document"}
    hits = sum(k in full for k in SECTION_WORDS)
    res["sections"] = hits
    if hits < 3:
        return {**res, "ok": False, "reason": "missing standard POH sections"}
    return {**res, "ok": True, "reason": "passed structural checks"}


VERIFY_SYSTEM = """You verify downloaded aircraft documents for a pilot training course builder.
Given the requested aircraft and the text of the first pages of a PDF, decide whether this PDF IS the Pilot's
Operating Handbook (POH), Pilot Information Manual (PIM) or Airplane/Aircraft Flight Manual (AFM) for exactly that
aircraft (same make and model; variant differences such as avionics or serial ranges lower the score but are not
fatal), or an official FAA publication (faa.gov handbook/AC) about it. Reject checklists, brochures, training
guides, supplements only, sales sheets, forum posts, other models, and excerpts.
Return ONLY JSON: {"accept":true|false,"doc_type":"POH|PIM|AFM|FAA|other","aircraft":"as printed","score":0-100,
"reason":"one short sentence"}"""


def llm_verify(path, make, model, variant, url) -> dict:
    doc = fitz.open(path)
    first = "\n".join(f"[page {i + 1}]\n{doc[i].get_text()[:1500]}" for i in range(min(8, doc.page_count)))
    user = (f"Requested aircraft: {make} {model} {variant}".strip() + f"\nSource URL: {url}\nTotal pages: {doc.page_count}"
            f"\n\nFirst pages:\n{first[:9000]}")
    data = llm.chat_json(VERIFY_SYSTEM, user)
    try:
        score = max(0, min(100, int(data.get("score", 0))))
    except (TypeError, ValueError):
        score = 0
    return {"accept": bool(data.get("accept")), "doc_type": str(data.get("doc_type", ""))[:10],
            "aircraft": str(data.get("aircraft", ""))[:80], "score": score, "llm_reason": str(data.get("reason", ""))[:200]}


def rank_score(q: dict, url: str) -> float:
    s = q.get("score", 0)
    s += min(q.get("pages", 0), 400) / 40           # completeness
    s += 10 * q.get("text_pages", 0) / max(q.get("pages", 1), 1)  # legibility
    host = urllib.parse.urlparse(url).netloc.lower()
    if host.endswith("faa.gov") or any(k in host for k in ("txtav.com", "cessna.com", "piper.com", "cirrusaircraft.com",
                                                            "pilatus-aircraft.com", "beechcraft.com", "diamondaircraft.com")):
        s += 10                                          # manufacturer / regulator
    return round(s, 1)


def find_manual(make, model, variant, log) -> tuple[str | None, str | None, list]:
    """Return (local_path, url, attempts). attempts has one entry per checked candidate (+ search errors)."""
    os.makedirs(config.DOCS_DIR, exist_ok=True)
    cands, errors = gather_candidates(make, model, variant, log)
    tried = [{"error": f"search provider {e['provider']}: {e['error']}"} for e in errors]
    if not providers():
        tried.append({"error": "no search provider available (mock mode or no provider configured)"})
    accepted = []
    for c in cands[:config.MANUAL_SEARCH_MAX_CANDIDATES]:
        url = c["url"]
        log(f"Checking candidate {url}")
        path = os.path.join(config.DOCS_DIR, f"{uuid.uuid4().hex}.pdf")
        entry = {"url": url, "provider": c["provider"]}
        try:
            q = download_pdf(url, path)
            if q["ok"]:
                q = assess_pdf(path, make, model)
            if q["ok"]:
                v = llm_verify(path, make, model, variant, url)
                q.update(v)
                if not v["accept"] or v["score"] < 50:
                    q["ok"] = False
                    q["reason"] = f"LLM check: {v['llm_reason'] or 'not the manual for this aircraft'} (score {v['score']})"
                else:
                    q["reason"] = f"{v['doc_type']} for {v['aircraft']} (score {v['score']}): {v['llm_reason']}"
        except Exception as e:
            q = {"ok": False, "reason": f"check failed: {type(e).__name__}: {str(e)[:150]}"}
        entry.update(q)
        tried.append(entry)
        if q["ok"]:
            entry["rank"] = rank_score(q, url)
            accepted.append((entry["rank"], path, entry))
            log(f"  accepted ({entry['rank']}): {q['reason']}")
        else:
            log(f"  rejected: {q['reason']}")
            if os.path.exists(path):
                os.remove(path)
    if not accepted:
        return None, None, tried
    accepted.sort(key=lambda a: -a[0])
    best = accepted[0]
    for _, p, e in accepted[1:]:
        e["reason"] = f"accepted but ranked lower ({e['rank']} < {best[0]}): {e['reason']}"
        e["ok"] = False
        os.remove(p)
    best[2]["chosen"] = True
    return best[1], best[2]["url"], tried


def find_manual_report(make, model, variant, log):
    """Return (path, url, tried, report). `report` is stored on the aircraft request for the admin."""
    names = _names()
    if names and names[0] == "abacus_agent":
        from . import search_agent
        backends = providers()
        if not backends:
            return None, None, [{"error": "no search backend available (mock mode or ABACUS_API_KEY missing)"}], \
                {"provider": "abacus_agent", "candidates": [], "chosen": None,
                 "verdict": "Search not run: no search backend available. Manual upload required."}
        return search_agent.find_manual(make, model, variant, backends, log)
    path, url, tried = find_manual(make, model, variant, log)
    return path, url, tried, {"provider": ",".join(p.name for p in providers()), "chosen": {"url": url} if url else None,
                              "candidates": [{"url": t.get("url", ""), "status": "accepted" if t.get("chosen") else
                                              ("error" if t.get("error") else "rejected"),
                                              "reason": t.get("reason") or t.get("error", "")} for t in tried],
                              "verdict": f"Selected {url}" if url else "No acceptable manual found. Manual upload required."}
