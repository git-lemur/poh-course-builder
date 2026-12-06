"""`abacus_agent` manual finder: an LLM-driven "search + vet" agent.

Modelled on how a ChatLLM conversation with web search finds and checks a POH:
  1. several targeted web searches (POH / AFM / PIM / manufacturer and FAA domains) through the Abacus.AI SDK
     (`search_web_for_llm`); if the results look weak the LLM proposes refined queries
  2. candidate URLs are collected; landing pages (sprinkle.com, manualslib, manufacturer publication pages ...)
     are only followed to find direct PDF links
  3. the LLM triages the candidates (order of checking), then each is fetched with a streaming download and a
     size cap; it must really be a PDF. PyMuPDF reads the page count, metadata, outline, extractable text and
     the cover/front pages (model, applicability/MSN, revision and date, report number, list of effective pages)
  4. the LLM (RouteLLM) judges every candidate against the request and rejects temporary revisions, single
     supplements, checklists, flight-simulator documents, other variants and incomplete files
  5. a ranked report separates VERIFIED facts (read from the PDF by code, or LLM claims whose quote was found
     in the extracted text) from UNVERIFIED ones; it is stored on the aircraft request for the admin.

Content-source rule: only a POH / PIM / AFM for the aircraft, or an official FAA publication, can be accepted.
"""
import html
import os
import re
import urllib.parse
import uuid

import fitz
import httpx

from . import config, llm

UA = f"{config.APP_NAME}-ManualFinder/1.0 (+aircraft training course builder)"
MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
DATE_RE = re.compile(rf"\b(\d{{1,2}}\s+{MONTHS}\s+\d{{4}}|{MONTHS}\s+\d{{1,2}},?\s+\d{{4}}|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{4}})\b", re.I)
MANUFACTURER_DOMAINS = {
    "pilatus": "pilatus-aircraft.com", "cessna": "txtav.com", "textron": "txtav.com", "beechcraft": "txtav.com",
    "piper": "piper.com", "cirrus": "cirrusaircraft.com", "diamond": "diamondaircraft.com", "daher": "tbm.aero",
    "socata": "tbm.aero", "mooney": "mooney.com", "embraer": "embraer.com", "honda": "hondajet.com",
}
DOC_SHARE_HOSTS = ("scribd.com", "pdfcoffee.com", "idoc.pub", "dokumen.pub", "yumpu.com", "issuu.com", "pdfslide.net",
                   "vdocuments.mx", "documents.pub", "kupdf.net", "dokumen.tips")
OFFICIAL_HOSTS = ("faa.gov", "easa.europa.eu") + tuple(set(MANUFACTURER_DOMAINS.values()))
SIM_RE = re.compile(r"x-plane|xplane|microsoft flight simulator|\bmsfs\b|\bfsx\b|prepar3d|\bp3d\b|flight ?sim(ulator)?\b|"
                    r"for simulat(ion|or) use only|not for real[- ]world|add-?on aircraft|virtual airline", re.I)


def _squash(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _host(url):
    return urllib.parse.urlparse(url).netloc.lower()


def _is_pdf_url(url):
    return urllib.parse.unquote(urllib.parse.urlparse(url).path).lower().endswith(".pdf")


# ---------- 1. searching ----------

def build_queries(make, model, variant):
    ac = " ".join(x for x in (make, model, variant) if x).strip()
    qs = [f"{ac} POH PDF", f"{ac} AFM PDF", f"{ac} Pilot's Information Manual PDF",
          f"{ac} pilot's operating handbook filetype:pdf"]
    dom = MANUFACTURER_DOMAINS.get((make or "").lower().split()[0] if make else "")
    if dom:
        qs.append(f"{model} {variant} pilot manual site:{dom}".replace("  ", " "))
    qs.append(f"{ac} site:faa.gov")
    return qs


REFINE_SYSTEM = """You help find a publicly downloadable Pilot's Operating Handbook (POH), Pilot's Information Manual
(PIM) or Airplane Flight Manual (AFM) PDF for one aircraft. Given the request and the search results so far,
propose up to 3 NEW web search queries likely to surface a direct PDF of the complete manual (think of the exact
type designation printed on the manual, e.g. "PC-12/47E" for a PC-12 NG, model numbers, report numbers,
manufacturer document sites). Return ONLY JSON: {"queries":["..."]}"""


def search_all(make, model, variant, backends, log):
    seen, cands, queries, errors = set(), [], [], []

    def run(q):
        queries.append(q)
        for b in backends:
            try:
                res = b.search(q, 10)
                log(f"[{b.name}] '{q}': {len(res)} results")
            except Exception as e:
                errors.append(f"{b.name}: {type(e).__name__}: {str(e)[:150]}")
                continue
            for r in res:
                key = r["url"].split("#")[0]
                if key not in seen:
                    seen.add(key)
                    cands.append({**r, "url": key, "query": q, "provider": b.name})

    for q in build_queries(make, model, variant):
        run(q)
    if sum(_is_pdf_url(c["url"]) for c in cands) < 4:
        try:
            listing = "\n".join(f"- {c['title'][:80]} | {c['url'][:120]}" for c in cands[:25])
            more = llm.chat_json(REFINE_SYSTEM, f"Request: {make} {model} {variant}\nResults so far:\n{listing}")
            for q in [str(x) for x in more.get("queries", [])][:3]:
                if q and q not in queries:
                    run(q)
        except llm.LLMError as e:
            errors.append(f"query refinement: {e}")
    return cands, queries, errors


DESIGNATION_SYSTEM = """You are an aviation documentation expert. For the requested aircraft, give the exact type
designation(s) and serial-number range that would be printed on the cover of its POH/PIM/AFM, the manual's usual
title and document/report number if you know them, and closely related variants whose manuals must NOT be confused
with it. Marketing names often differ from the designation printed on the manual. This is background knowledge
only (it will be checked against the PDF). Return ONLY JSON:
{"designations":["..."],"serials":"...","manual_titles":["..."],"report_numbers":["..."],"other_variants":["..."]}"""


def resolve_designation(make, model, variant):
    try:
        d = llm.chat_json(DESIGNATION_SYSTEM, f"Aircraft: {make} {model} {variant}".strip())
        return {k: d.get(k) for k in ("designations", "serials", "manual_titles", "report_numbers", "other_variants")}
    except llm.LLMError:
        return {}


# ---------- 2. landing pages -> direct PDF links ----------

def follow_landing(url, make, model, log, max_links=5):
    """Fetch an HTML page (size-capped) and return relevant direct PDF links found on it."""
    try:
        with httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent": UA}) as c, c.stream("GET", url) as r:
            if r.status_code >= 400:
                return [], f"HTTP {r.status_code}"
            if "html" not in r.headers.get("content-type", "").lower():
                return [], f"not an HTML page ({r.headers.get('content-type', '?').split(';')[0]})"
            body = b""
            for chunk in r.iter_bytes(65536):
                body += chunk
                if len(body) > 3_000_000:
                    break
            base = str(r.url)
    except httpx.HTTPError as e:
        return [], f"fetch failed: {type(e).__name__}"
    text = body.decode("utf-8", "ignore")
    m_model = _squash(model)
    out = []
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', text, re.S | re.I):
        href = urllib.parse.urljoin(base, html.unescape(m.group(1)).strip())
        label = re.sub(r"<[^>]+>|\s+", " ", html.unescape(m.group(2))).strip()
        if not href.startswith("http") or not _is_pdf_url(href):
            continue
        if m_model and m_model not in _squash(href + " " + label) and m_model not in _squash(text[:20000]):
            continue
        if href not in [o["url"] for o in out]:
            out.append({"url": href, "title": label[:120] or os.path.basename(href), "snippet": f"linked from {url}"})
        if len(out) >= max_links:
            break
    log(f"Landing page {url}: {len(out)} PDF link(s)")
    return out, ("" if out else "no direct PDF link found on the page")


# ---------- 3. triage ----------

TRIAGE_SYSTEM = """You triage web search results for a pilot training course builder that needs the complete
Pilot's Operating Handbook (POH), Pilot's Information Manual (PIM) or Airplane Flight Manual (AFM) PDF for one
aircraft (or an official FAA publication). For each numbered candidate decide: "fetch" (could be the complete
manual or a page linking to it), or "skip" with a short reason (e.g. maintenance manual, different model or
variant, sales brochure, forum, login-only document-sharing site, type certificate data sheet, single supplement).
Temporary revisions, checklists and possible simulator documents should still be "fetch" with low priority, so
they are verified and rejected with evidence. Do not skip because of naming alone: the designation printed on a
manual often differs from the marketing name (see background). Return ONLY JSON:
{"items":[{"i":0,"action":"fetch|skip","priority":0-100,"reason":"short"}]}"""


def heuristic_priority(c, model):
    t = (c["url"] + " " + c.get("title", "") + " " + c.get("snippet", "")).lower()
    s = 30 if _is_pdf_url(c["url"]) else 0
    s += 15 if _squash(model) in _squash(t) else 0
    s += 15 if re.search(r"information manual|operating handbook|flight manual|\bpoh\b|\bpim\b|\bafm\b", t) else 0
    s += 10 if any(_host(c["url"]).endswith(h) for h in OFFICIAL_HOSTS) else 0
    s -= 25 if re.search(r"maintenance manual|\bamm\b|checklist|supplement|brochure|tcds", t) else 0
    return s


def triage(cands, make, model, variant, background):
    for c in cands:
        c["priority"], c["triage"] = heuristic_priority(c, model), "fetch"
    try:
        listing = "\n".join(f"{i}. {c['title'][:90]} | {c['url'][:150]} | {c.get('snippet', '')[:160]}"
                            for i, c in enumerate(cands[:40]))
        data = llm.chat_json(TRIAGE_SYSTEM, f"Requested aircraft: {make} {model} {variant}\n"
                                            f"Background (unverified): {background}\n\nCandidates:\n{listing}")
        for it in data.get("items", []):
            i = int(it.get("i", -1))
            if 0 <= i < len(cands):
                c = cands[i]
                # direct PDFs are always verified (cheap and decisive); triage only orders them
                c["triage"] = "skip" if it.get("action") == "skip" and not _is_pdf_url(c["url"]) else "fetch"
                c["triage_reason"] = str(it.get("reason", ""))[:160]
                c["priority"] = int(it.get("priority", 50)) + (20 if _is_pdf_url(c["url"]) else 0)
    except (llm.LLMError, TypeError, ValueError):
        pass  # heuristic order stays
    # direct PDFs first, then landing pages; each group by priority
    return sorted(cands, key=lambda c: (0 if _is_pdf_url(c["url"]) else 1, -c["priority"]))


# ---------- 4. fetching and reading ----------

def fetch_pdf(url, path):
    """Streaming download. Must start with %PDF. Files over MANUAL_MAX_PDF_MB are cut there (partial)."""
    limit = config.MANUAL_MAX_PDF_MB * 1024 * 1024
    total, partial, size = 0, False, None
    with httpx.Client(timeout=httpx.Timeout(30, read=120), follow_redirects=True,
                      headers={"User-Agent": UA, "Accept": "application/pdf,*/*;q=0.5"}) as c, c.stream("GET", url) as r:
        if r.status_code >= 400:
            return {"ok": False, "reason": f"HTTP {r.status_code}"}
        size = int(r.headers.get("content-length") or 0) or None
        with open(path, "wb") as f:
            for chunk in r.iter_bytes(262144):
                if total == 0 and not chunk.lstrip()[:5].startswith(b"%PDF-"):
                    ctype = r.headers.get("content-type", "?").split(";")[0]
                    return {"ok": False, "reason": f"not a PDF ({ctype}, no %PDF header)", "html": "html" in ctype}
                f.write(chunk)
                total += len(chunk)
                if total >= limit:
                    partial = True
                    break
    return {"ok": True, "bytes": total, "size": size or total, "partial": partial}


def _first(regex, text, flags=re.I):
    m = re.search(regex, text, flags)
    return re.sub(r"\s+", " ", m.group(1)).strip(" .,:;") if m else None


def read_pdf(path, partial=False):
    """Facts read by code from the PDF itself (these count as verified)."""
    doc = fitz.open(path)  # PyMuPDF repairs truncated files where it can
    n = doc.page_count
    meta = {k: v for k, v in (doc.metadata or {}).items() if v and k in ("title", "author", "subject", "creationDate", "modDate", "producer")}
    toc = [t[1].strip() for t in doc.get_toc()[:80]]
    front_idx = list(range(min(14, n)))
    sample_idx = sorted(set(front_idx + [int(i * n / 40) for i in range(40)])) if n else []
    texts = {i: doc[i].get_text() for i in sample_idx}
    text_ratio = round(sum(len(texts[i].strip()) > 150 for i in sample_idx) / max(len(sample_idx), 1), 2)
    front = "\n".join(f"[page {i + 1}]\n{texts[i]}" for i in front_idx)
    sample = front + "\n" + "\n".join(texts[i] for i in sample_idx if i not in front_idx) + "\n" + "\n".join(toc)
    low = sample.lower()
    facts = {
        "pages": n, "partial_download": partial, "text_extractable_ratio": text_ratio, "metadata": meta,
        "outline_entries": len(doc.get_toc()), "outline_sample": toc[:25],
        "report_no": _first(r"report\s*(?:no\.?|number)\s*:?\s*([0-9]{3,6}(?:[-/][0-9A-Z]+)?)", front),
        "revision": _first(r"\b(?:revision|rev\.?)\s*(?:no\.?\s*)?:?\s*(\d{1,3})\b", front),
        "dates": list(dict.fromkeys(DATE_RE.findall(front)))[:5],
        "msn": _first(r"\b((?:MSN|S/N|serial(?:\s+numbers?)?)\s*:?\s*[0-9][0-9 ,\-–]*(?:(?:and|to|thru|through)\s*[0-9][0-9 ,\-–]*)*)", front),
        "list_of_effective_pages": bool(re.search(r"list of effective pages|log of effective pages|effective pages", low)),
        "temporary_revision": bool(re.search(r"temporary revision", front.lower())),
        "supplement_only": bool(re.search(r"\bsupplement\b", front.lower()[:3000])) and n < 60,
        "checklist": bool(re.search(r"\bchecklist\b", front.lower()[:2500])) and n < 120,
        "simulator_terms": sorted(set(m.group(0).lower() for m in SIM_RE.finditer(sample)))[:6],
        "standard_sections": sum(k in low for k in ("limitations", "emergency procedures", "normal procedures",
                                                    "performance", "weight and balance", "weight & balance", "systems description")),
    }
    return facts, front


JUDGE_SYSTEM = """You vet a downloaded PDF for a pilot training course builder. The course may ONLY be built from the
complete Pilot's Operating Handbook (POH), Pilot's Information Manual (PIM) or Airplane/Aircraft Flight Manual (AFM)
of the requested aircraft, or from an official FAA publication.
You get the request, the URL, facts measured by code, and the text of the first pages.
REJECT: temporary revisions (TR), single supplements, checklists/quick reference cards, flight-simulator or
add-on documents (any simulator wording), maintenance manuals, brochures, training notes, excerpts or tiny/incomplete
files, and manuals for a different model or variant. The designation printed on the manual may differ from the
marketing name; use the background notes, but decide from what the PDF text says. A PIM (the manufacturer's familiarisation copy of the
POH/AFM) is ACCEPTABLE when it is complete: wording such as "for familiarization/training only", "not revised" or
"not for flight operations" is expected for this use (a training course, not flight operations) and must go into
"caveats", not cause a rejection.
Every fact you state must come with a SHORT verbatim quote copied from the provided text (the code checks it).
Return ONLY JSON:
{"accept":true|false,"doc_type":"POH|PIM|AFM|FAA|TR|supplement|checklist|simulator|maintenance|other",
 "aircraft":"type as printed","variant_match":"exact|compatible|different|unclear","score":0-100,
 "reason":"one sentence",
 "facts":[{"label":"Model|Applicability|Report number|Revision|Revision date|Effective pages|Other","value":"...","quote":"verbatim"}],
 "caveats":["things that could not be verified from these pages"]}"""


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def judge(url, make, model, variant, facts, front, background=None):
    measured = {k: v for k, v in facts.items() if k not in ("outline_sample",)}
    user = (f"Requested aircraft: {make} {model} {variant}\nBackground (unverified): {background or {}}\n"
            f"URL: {url}\nMeasured by code: {measured}\n"
            f"Outline (first entries): {facts['outline_sample']}\n\nFirst pages text:\n{front[:12000]}")
    d = llm.chat_json(JUDGE_SYSTEM, user)
    hay = _norm(front)
    verified, unverified = [], []
    for f in d.get("facts", [])[:12]:
        item = {"label": str(f.get("label", ""))[:40], "value": str(f.get("value", ""))[:160]}
        q = _norm(str(f.get("quote", "")))
        (verified if q and len(q) >= 3 and q in hay else unverified).append(item)
    try:
        score = max(0, min(100, int(d.get("score", 0))))
    except (TypeError, ValueError):
        score = 0
    return {"accept": bool(d.get("accept")), "doc_type": str(d.get("doc_type", ""))[:16],
            "aircraft": str(d.get("aircraft", ""))[:80], "variant_match": str(d.get("variant_match", "unclear"))[:12],
            "score": score, "reason": str(d.get("reason", ""))[:300],
            "llm_verified": verified, "llm_unverified": unverified,
            "caveats": [str(x)[:200] for x in d.get("caveats", [])][:6]}


def hard_rules(facts):
    """Code-level rejections that do not depend on the LLM."""
    if facts["simulator_terms"]:
        return f"flight-simulator wording found ({', '.join(facts['simulator_terms'][:3])})"
    if facts["temporary_revision"] and facts["pages"] < 40:
        return f"temporary revision ({facts['pages']} pages), not the complete manual"
    if not facts["partial_download"] and facts["pages"] < 40:
        return f"too short to be a complete manual ({facts['pages']} pages)"
    if facts["text_extractable_ratio"] < 0.5:
        return f"mostly image-only / scanned (text on {int(facts['text_extractable_ratio'] * 100)}% of sampled pages)"
    if facts["partial_download"]:
        return f"larger than the {config.MANUAL_MAX_PDF_MB} MB processing cap (raise MANUAL_MAX_PDF_MB to use it)"
    return None


def verified_summary(url, facts, verdict):
    """Verified = measured by code or LLM statement whose quote was found in the PDF text."""
    v = [{"label": "Source", "value": url},
         {"label": "File", "value": f"real PDF, {facts['pages']} pages"},
         {"label": "Text", "value": f"extractable on {int(facts['text_extractable_ratio'] * 100)}% of sampled pages"}]
    for label, key in (("Report number (cover)", "report_no"), ("Revision (cover)", "revision"), ("Applicability (cover)", "msn")):
        if facts.get(key):
            v.append({"label": label, "value": facts[key]})
    if facts["dates"]:
        v.append({"label": "Dates printed on front pages", "value": ", ".join(facts["dates"][:3])})
    if facts["list_of_effective_pages"]:
        v.append({"label": "List of effective pages", "value": "present"})
    v += verdict.get("llm_verified", [])
    u = [{"label": f["label"], "value": f["value"] + " (quote not found in PDF text)"} for f in verdict.get("llm_unverified", [])]
    u += [{"label": "Caveat", "value": c} for c in verdict.get("caveats", [])]
    if facts["list_of_effective_pages"]:
        u.append({"label": "Effective pages", "value": "the list of effective pages was not checked page by page"})
    u.append({"label": "Currency", "value": "not checked against the manufacturer's latest revision; a PIM/POH copy "
                                           "found online is for training/familiarisation, not for flight operations"})
    return v, u


def rank(facts, verdict, url):
    s = verdict["score"] + min(facts["pages"], 600) / 30 + 10 * facts["text_extractable_ratio"]
    s += 8 if verdict["variant_match"] == "exact" else 0
    s += 5 if any(_host(url).endswith(h) for h in OFFICIAL_HOSTS) else 0
    return round(s, 1)


# ---------- orchestration ----------

def find_manual(make, model, variant, backends, log):
    """Return (path, url, tried, report)."""
    os.makedirs(config.DOCS_DIR, exist_ok=True)
    cands, queries, errors = search_all(make, model, variant, backends, log)
    report = {"provider": "abacus_agent", "request": " ".join(x for x in (make, model, variant) if x),
              "queries": queries, "errors": errors, "candidates": [], "chosen": None}
    background = resolve_designation(make, model, variant)
    report["background_unverified"] = background
    cands = triage(cands, make, model, variant, background)
    tried, accepted = [], []
    queue = [c for c in cands if c["triage"] == "fetch"]
    for c in cands:
        if c["triage"] == "skip":
            report["candidates"].append({"url": c["url"], "title": c.get("title", ""), "status": "skipped",
                                         "reason": f"triage: {c.get('triage_reason') or 'not relevant'}"})
    vetted, landings = 0, 0
    seen = {c["url"] for c in cands}
    via_vetted = 0
    while queue:
        c = queue.pop(0)
        url = c["url"]
        entry = {"url": url, "title": c.get("title", ""), "via": c.get("via")}
        is_pdf = _is_pdf_url(url) or c.get("via")
        if is_pdf and (vetted >= config.MANUAL_SEARCH_MAX_CANDIDATES if not c.get("via") else via_vetted >= 4):
            entry.update(status="not checked", reason="vetting budget (MANUAL_SEARCH_MAX_CANDIDATES) reached")
            report["candidates"].append(entry)
            continue
        if not _is_pdf_url(url) and any(_host(url).endswith(h) for h in DOC_SHARE_HOSTS):
            entry.update(status="skipped", reason="document-sharing site (third-party upload, no direct PDF link)")
            report["candidates"].append(entry)
            continue
        if not _is_pdf_url(url) and landings >= 5:
            entry.update(status="skipped", reason="landing-page budget used up")
            report["candidates"].append(entry)
            continue
        log(f"Checking {url}")
        path = os.path.join(config.DOCS_DIR, f"{uuid.uuid4().hex}.pdf")
        keep = False
        try:
            got = fetch_pdf(url, path)
            if not got["ok"]:
                if got.get("html") and not c.get("via"):
                    landings += 1
                    links, why = follow_landing(url, make, model, log)
                    new = [dict(l, via=url, priority=c["priority"] + 1) for l in links if l["url"] not in seen]
                    seen.update(l["url"] for l in new)
                    queue = new + queue  # check the PDFs found on this page next
                    entry.update(status="landing page", reason=f"followed for PDF links: {len(new)} found" + (f" ({why})" if why else ""))
                else:
                    entry.update(status="rejected", reason=got["reason"])
            else:
                if c.get("via"):
                    via_vetted += 1
                else:
                    vetted += 1
                facts, front = read_pdf(path, got["partial"])
                entry["facts"] = {k: v for k, v in facts.items() if k != "outline_sample"}
                why = hard_rules(facts)
                if why:
                    entry.update(status="rejected", reason=why)
                else:
                    verdict = judge(url, make, model, variant, facts, front, background)
                    entry["verdict"] = verdict
                    if verdict["accept"] and verdict["score"] >= 60 and verdict["variant_match"] != "different" \
                            and verdict["doc_type"] in ("POH", "PIM", "AFM", "FAA"):
                        v, u = verified_summary(url, facts, verdict)
                        entry.update(status="accepted", reason=f"{verdict['doc_type']} for {verdict['aircraft']}: {verdict['reason']}",
                                     verified=v, unverified=u, rank=rank(facts, verdict, url))
                        accepted.append((entry["rank"], path, entry))
                        keep = True
                    else:
                        entry.update(status="rejected", reason=f"{verdict['doc_type'] or 'document'}"
                                     f"{' for ' + verdict['aircraft'] if verdict['aircraft'] else ''}: {verdict['reason']}")
        except Exception as e:
            entry.update(status="rejected", reason=f"check failed: {type(e).__name__}: {str(e)[:150]}")
        log(f"  {entry['status']}: {entry['reason'][:160]}")
        report["candidates"].append(entry)
        tried.append({"url": url, "ok": entry["status"] == "accepted", "reason": entry["reason"]})
        if not keep and os.path.exists(path):
            os.remove(path)
    tried += [{"error": e} for e in errors]
    if not accepted:
        report["verdict"] = "No acceptable complete POH/PIM/AFM found. Manual upload required."
        return None, None, tried, report
    accepted.sort(key=lambda a: -a[0])
    best = accepted[0]
    for _, p, e in accepted[1:]:
        e["status"], e["reason"] = "accepted, ranked lower", f"rank {e['rank']} < {best[0]}: {e['reason']}"
        os.remove(p)
    best[2]["chosen"] = True
    for t in tried:
        if t.get("url") == best[2]["url"]:
            t["chosen"] = True
    v = best[2]["verdict"]
    report["chosen"] = {k: best[2][k] for k in ("url", "title", "rank", "verified", "unverified")}
    report["chosen"].update(doc_type=v["doc_type"], aircraft=v["aircraft"], variant_match=v["variant_match"], score=v["score"])
    report["verdict"] = (f"Accepted: {v['doc_type']} for {v['aircraft']} ({v['variant_match']} match, score {v['score']}). "
                         f"{v['reason']}")
    return best[1], best[2]["url"], tried, report
