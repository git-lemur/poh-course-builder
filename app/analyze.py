"""Local (no-LLM) document analysis: text extraction, OCR only where needed, header/footer stripping,
boilerplate + duplicate detection, section structure, and cost estimates for a section selection.

Page texts are cached on disk per document content hash, so re-analysis and later jobs never re-extract."""
import hashlib
import json
import math
import os
import re
from collections import Counter

import fitz

from . import config

ANALYSIS_VERSION = 5

# Page flags: c = content, b = blank / intentionally blank, x = boilerplate (TOC, LEP, revision log, index), d = duplicate
BOILER_HEAD = re.compile(r"(table of contents|list of effective pages|log of (temporary )?revisions|record of revisions|"
                         r"revision (log|record|highlights)|letter of transmittal|list of service bulletins|"
                         r"log of approved supplements|supplement(s)? log|alphabetical index|^index$|^contents$)", re.I)
BOILER_SECTION = re.compile(r"(table of contents|^contents$|effective pages|revisions?\b|transmittal|service bulletins|"
                            r"^index\b|alphabetical index|supplements? log|log of approved|record of)", re.I)
REFLINE = re.compile(r"(\.{3,}\s*\S+$|\s\d+-\d+$|\s[A-Z]?\d+[-–]\d+\s*$)")

TOPICS = {
    "general": "general description, type, engines, certification, dimensions",
    "crew": "crew requirements", "cockpit": "cockpit, displays, controls layout", "ramp_safety": "ramp/engine danger areas",
    "electrical": "electrical", "fuel": "fuel", "powerplant": "engine/powerplant", "propeller": "propeller",
    "fire_protection": "fire detection/extinguishing", "pneumatics": "bleed air/pneumatics", "ice_rain": "ice and rain protection",
    "air_conditioning_pressurization": "air conditioning, heating, pressurization", "oxygen": "oxygen",
    "hydraulics": "hydraulics", "landing_gear_brakes": "landing gear and brakes", "flight_controls": "flight controls and trim",
    "avionics": "avionics, instruments, autopilot", "lighting": "lighting", "limitations": "limitations",
    "weight_balance": "weight and balance, loading", "performance": "performance", "normal_procedures": "normal procedures",
    "abnormal_procedures": "abnormal procedures", "emergency_procedures": "emergency procedures", "memory_items": "memory items",
    "srm": "single-pilot / crew resource management", "handling_servicing": "handling, servicing, maintenance", "other": "other",
}
_TOPIC_WORDS = [  # first match wins; used for the admin table and as a planner hint
    ("emergency_procedures", r"emergenc"), ("abnormal_procedures", r"abnormal"), ("normal_procedures", r"normal procedure|checklist|preflight|before start|after landing"),
    ("limitations", r"limitation"), ("performance", r"performance|takeoff distance|climb|cruise|landing distance"),
    ("weight_balance", r"weight|balance|loading|equipment list"), ("electrical", r"electric"), ("fuel", r"\bfuel"),
    ("powerplant", r"engine|powerplant|propulsion|ignition"), ("propeller", r"propeller"), ("fire_protection", r"fire"),
    ("pneumatics", r"pneumatic|bleed"), ("ice_rain", r"\b(ice|icing|rain)\b|de-?ic|anti-?ic|windshield"),
    ("air_conditioning_pressurization", r"pressuri|air condition|environmental|heating|ventilat"), ("oxygen", r"oxygen"),
    ("hydraulics", r"hydraulic"), ("landing_gear_brakes", r"landing gear|brake|wheel|tire"),
    ("flight_controls", r"flight control|trim|flap|aileron|rudder|elevator"),
    ("avionics", r"avionic|instrument|autopilot|navigation|communication|display|pitot|static"), ("lighting", r"\blight"),
    ("handling_servicing", r"handling|servic|maintenance|cleaning"), ("srm", r"resource management|single.pilot"),
    ("general", r"general|introduction|description|dimension|airplane|aircraft"),
]


def topic_for(title, text=""):
    for s in (title.lower(), f"{title} {text[:400]}".lower()):
        for key, pat in _TOPIC_WORDS:
            if re.search(pat, s):
                return key
    return "other"


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cache_path(sha):
    return os.path.join(config.CACHE_DIR, sha, f"pages_v{ANALYSIS_VERSION}.json")


def load_pages(sha):
    try:
        with open(_cache_path(sha), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save_pages(sha, data):
    os.makedirs(os.path.dirname(_cache_path(sha)), exist_ok=True)
    tmp = _cache_path(sha) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, _cache_path(sha))


def _norm(line):
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", line.strip().lower()))


def strip_headers_footers(pages):
    """Remove lines repeated at the top/bottom of many pages (running headers, footers, page numbers)."""
    n = len(pages)
    cnt = Counter()
    edges = []
    for t in pages:
        ls = [l for l in t.splitlines() if l.strip()]
        e = {_norm(l) for l in ls[:3] + ls[-3:]}
        edges.append(e)
        cnt.update(e)
    rep = {k for k, v in cnt.items() if v >= max(3, 0.25 * n) and len(k) < 120}
    out = []
    for t in pages:
        ls = [l for l in t.splitlines() if l.strip()]
        keep = [l for i, l in enumerate(ls) if not ((i < 3 or i >= len(ls) - 3) and _norm(l) in rep)]
        out.append("\n".join(keep))
    return out, len(rep)


def classify_page(text, seen):
    t = text.strip()
    low = t.lower()
    if len(t) < 40 or ("intentionally left blank" in low and len(t) < 300):
        return "b"
    head = "\n".join(t.splitlines()[:8])
    lines = [l for l in t.splitlines() if l.strip()]
    if BOILER_HEAD.search(head) or (len(lines) > 8 and sum(bool(REFLINE.search(l)) for l in lines) / len(lines) > 0.5):
        return "x"
    key = hashlib.md5(re.sub(r"\s+", " ", low).encode()).hexdigest()
    if len(t) > 200 and key in seen:
        return "d"
    seen.add(key)
    return "c"


SECTION_RE = re.compile(r"^(section|chapter|part)\s+[\dIVX]+[A-Z]?$", re.I)


def _heading_ok(title):
    """Reject noisy 'headings': TOC dot leaders, page refs, sentence fragments, revision stamps."""
    t = title.strip()
    if not (3 <= len(t) <= 80) or not t[0].isalpha() or not t[0].isupper() or ".." in t or REFLINE.search(t):
        return False
    if re.search(r"\d\s*$", t) and not SECTION_RE.match(t) or re.search(r"\brevision\b|\bpage\b", t, re.I):
        return False
    if t.count("(") != t.count(")") or "--" in t or re.search(r"[|_~=<>*#@]", t) or any(len(w) == 1 and w.isalpha() and w not in "Aa" for w in t.split()):
        return False  # OCR debris such as 'L RELAY -/m--' or 'Metric I Imperial I'
    if re.fullmatch(r"(a\W*)?(caution|warning|note|notes?|introduction|continued)\W*", t, re.I):
        return False
    letters = [c for c in t if c.isalpha()]
    if len(letters) < 3:
        return False
    upper = sum(c.isupper() for c in letters) / len(letters)
    words = t.split()
    return upper >= 0.7 or (len(words) <= 8 and "." not in t and sum(w[0].isupper() for w in words if w[0].isalpha()) >= 0.6 * len(words))


SUPP_RE = re.compile(r"^\s*supplement\s+(\d+[A-Z]?)\b", re.I)


def find_supplements(raw_pages):
    """{page: (number, title)} for pages carrying a 'SUPPLEMENT n' running header (optional-equipment supplements)."""
    out = {}
    for i, t in enumerate(raw_pages):
        lines = [l.strip() for l in t.splitlines() if l.strip()]
        for k, l in enumerate(lines[:4]):
            m = SUPP_RE.match(l)
            if m:
                title = next((x for x in lines[k + 1:k + 12] if len(x) >= 6 and x.isupper() and re.search(r"[A-Z]{4}", x)
                              and not re.search(r"SUPPLEMENT|SECTION|CESSNA|MODEL|FAA|APPROVED|LIMITATIONS|PROCEDURES", x)), "")
                out[i + 1] = (m.group(1), title)
                break
    return out


def coarsen(sections, n, flags, target=60, supplements=None):
    """Turn the raw heading list into a readable admin outline (~10-60 rows): drop noisy headings,
    join 'SECTION 7' with the title that follows it, then fold tiny sections into their predecessor."""
    supplements = supplements or {}
    marks, seen_supp = [], set()
    for s in sections:
        t = re.sub(r"\s+", " ", s["title"]).strip()
        if s["page_start"] in supplements:
            continue  # one row per supplement
        if not _heading_ok(t):
            continue
        if marks and SECTION_RE.match(marks[-1][0]) and marks[-1][1] == s["page_start"] and not SECTION_RE.match(t):
            marks[-1] = (f"{marks[-1][0].title()}: {t}", s["page_start"], True)
            continue
        if marks and marks[-1][1] == s["page_start"]:
            continue  # keep the first heading of a page
        marks.append((t, s["page_start"], bool(SECTION_RE.match(t))))
    for p in sorted(supplements):
        num, title = supplements[p]
        if num not in seen_supp:
            seen_supp.add(num)
            marks.append((f"Supplement {num}" + (f": {title.title()}" if title else ""), p, True))
    marks.sort(key=lambda m: m[1])
    if not marks or marks[0][1] > 1:
        marks.insert(0, ("Front matter", 1, True))

    def ranges(ms):
        return [{"title": t, "page_start": p, "page_end": (ms[k + 1][1] - 1) if k + 1 < len(ms) else n, "major": major}
                for k, (t, p, major) in enumerate(ms)]

    out = ranges(marks)
    min_pages = 2
    while len(out) > target or min_pages == 2:
        merged = []
        for s in out:
            content = sum(flags[p - 1] == "c" for p in range(s["page_start"], s["page_end"] + 1))
            if merged and not s["major"] and content < min_pages:
                merged[-1]["page_end"] = s["page_end"]
            else:
                merged.append(dict(s))
        out = merged
        if len(out) <= target:
            break
        min_pages += 2
    for s in out:
        s["title"] = s["title"] if not s["title"].isupper() else s["title"].title()
    return out


def extract(doc, progress=None):
    """Text per page. Uses the PDF text layer; OCR (local tesseract) only for pages without one, capped."""
    pages, ocr = [], 0
    for i, page in enumerate(doc):
        text = page.get_text()
        if len(text.strip()) < 40 and config.OCR_ENABLED and ocr < config.OCR_MAX_PAGES and (page.get_images() or page.get_drawings()):
            try:
                text = page.get_text(textpage=page.get_textpage_ocr(full=True, dpi=200)) or text
                ocr += 1
            except Exception:
                pass
        pages.append(text)
        if progress and i % 100 == 0:
            progress(i)
    return pages, ocr


def analyze(path, detect_sections, progress=None):
    """Full local analysis. Returns (analysis_dict, pages). Reuses the on-disk cache for the same file hash."""
    sha = file_sha256(path)
    cached = load_pages(sha)
    if cached:
        return cached["analysis"], cached["pages"]
    doc = fitz.open(path)
    raw, ocr = extract(doc, progress)
    pages, rep = strip_headers_footers(raw)
    seen, flags = set(), []
    for t in pages:
        flags.append(classify_page(t, seen))
    supp = find_supplements(raw)
    sections = coarsen(detect_sections(doc, pages), len(pages), flags, supplements=supp)
    out, major_topic, major_optional = [], "general", False
    for k, s in enumerate(sections):
        rng = range(s["page_start"], s["page_end"] + 1)
        content = [p for p in rng if flags[p - 1] == "c"]
        boiler = bool(BOILER_SECTION.search(s["title"])) or not content
        if s.get("major"):
            topic = topic_for(s["title"], pages[s["page_start"] - 1])
            major_topic = topic
            major_optional = s["title"].startswith("Supplement") or topic == "handling_servicing"
        else:  # sub-sections inherit the parent topic unless their own title is specific
            topic = topic_for(s["title"])
            if topic in ("other", "general"):
                topic = major_topic
        optional = major_optional
        out.append({"id": k, "title": s["title"], "page_start": s["page_start"], "page_end": s["page_end"],
                    "pages": len(rng), "content_pages": len(content), "chars": sum(len(pages[p - 1]) for p in content),
                    "topic": topic, "default": not boiler and not optional, "boilerplate": boiler})
    fc = Counter(flags)
    analysis = {"version": ANALYSIS_VERSION, "sha256": sha, "page_count": len(pages), "ocr_pages": ocr,
                "header_footer_lines": rep, "flags": "".join(flags), "chars": [len(t) for t in pages],
                "counts": {"content": fc["c"], "blank": fc["b"], "boilerplate": fc["x"], "duplicate": fc["d"]},
                "sections": out}
    _save_pages(sha, {"analysis": analysis, "pages": pages})
    return analysis, pages


# ---------- selection, chunks, estimates ----------

def parse_ranges(text, n):
    pages = set()
    for part in re.split(r"[,\s;]+", str(text or "").strip()):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2) or m.group(1))
            pages.update(range(max(1, min(a, b)), min(n, max(a, b)) + 1))
    return pages


def selected_segments(analysis, selection):
    """[(section_title, [content pages])] for the admin's selection, boilerplate pages removed,
    capped at MAX_PAGES_PER_JOB content pages. Returns (segments, truncated_pages)."""
    n, flags = analysis["page_count"], analysis["flags"]
    secs = analysis["sections"]
    ids = set(selection.get("sections") if selection and selection.get("sections") is not None
              else [s["id"] for s in secs if s["default"]])
    wanted = set()
    for s in secs:
        if s["id"] in ids:
            wanted.update(range(s["page_start"], s["page_end"] + 1))
    wanted |= parse_ranges((selection or {}).get("ranges"), n)
    wanted = sorted(p for p in wanted if flags[p - 1] == "c")
    cap = config.MAX_PAGES_PER_JOB
    truncated = max(0, len(wanted) - cap)
    wanted = wanted[:cap]
    segs, cur = [], None
    for p in wanted:
        title = next((s["title"] for s in reversed(secs) if s["page_start"] <= p), "Manual")
        if not cur or cur[0] != title:
            cur = (title, [])
            segs.append(cur)
        cur[1].append(p)
    return segs, truncated


def make_chunks(analysis, segments):
    chars = analysis["chars"]
    chunks = []
    for title, pages in segments:
        cur, size = [], 0
        for p in pages:
            if cur and (size + chars[p - 1] > config.MAX_SECTION_CHARS or p != cur[-1] + 1 and size > config.MAX_SECTION_CHARS / 2):
                chunks.append({"section": title, "pages": cur, "chars": size})
                cur, size = [], 0
            cur.append(p)
            size += chars[p - 1]
        if cur:
            chunks.append({"section": title, "pages": cur, "chars": size})
    for i, c in enumerate(chunks):
        c["id"] = f"c{i + 1}"
    return chunks


def lesson_budget(pages):
    """Number of lessons (author-model calls) for a selection: ~1 per 10 content pages, capped."""
    return min(config.MAX_LESSONS_PER_JOB, max(3, math.ceil(pages / 10))) if pages else 0


def estimate(analysis, selection, cached_chunks=0):
    segs, truncated = selected_segments(analysis, selection)
    chunks = make_chunks(analysis, segs)
    pages = sum(len(p) for _, p in segs)
    chars = sum(c["chars"] for c in chunks)
    lessons = lesson_budget(pages)
    new_chunks = max(0, len(chunks) - cached_chunks)
    cheap_in = int(sum(c["chars"] for c in chunks) / 4 * (new_chunks / max(1, len(chunks)))) + 700 * new_chunks
    cheap_out = 1100 * new_chunks
    author_in = (1500 + 150 * len(chunks)) + lessons * (1300 + 900 + config.MAX_AUTHOR_SOURCE_CHARS // 4) if pages else 0
    author_out = (1500 + 2800 * lessons) if pages else 0
    # previous pipeline: every page of the manual sent to the strong model (~1 lesson per 12k chars + plan)
    all_chars = sum(analysis["chars"])
    legacy_lessons = max(1, math.ceil(all_chars / 12000))
    legacy = int(all_chars / 4) + 1000 * legacy_lessons + 3500 * legacy_lessons + 10000
    est = {"selected_pages": pages, "truncated_pages": truncated, "max_pages_per_job": config.MAX_PAGES_PER_JOB,
           "chars": chars, "chunks": len(chunks), "cached_chunks": min(cached_chunks, len(chunks)), "lessons": lessons,
           "calls": {"cheap": new_chunks, "author": (1 + lessons) if pages else 0},
           "tokens": {"cheap_in": cheap_in, "cheap_out": cheap_out, "author_in": author_in, "author_out": author_out},
           "models": {"cheap": config.ABACUS_CHEAP_MODEL, "author": config.ABACUS_AUTHOR_MODEL},
           "legacy_author_tokens": legacy}
    if config.CREDITS_PER_1M_CHEAP or config.CREDITS_PER_1M_AUTHOR:
        est["credits"] = round((cheap_in + cheap_out) / 1e6 * config.CREDITS_PER_1M_CHEAP
                               + (author_in + author_out) / 1e6 * config.CREDITS_PER_1M_AUTHOR, 1)
    return est
