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

from . import config, convert, facts as factlib, storage

ANALYSIS_VERSION = 7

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
    "doors": "doors, exits, and latches",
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
    ("doors", r"\bdoor\b|emergency exit|latch"),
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
    storage.publish(_cache_path(sha))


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


# ---------- splitting: bookmarks -> heading tree -> GAMA / ATA -> size ----------

SKIP_TOC = re.compile(r"^(table of contents|contents|list of effective pages|log of (temporary )?revisions|"
                      r"letter of transmittal|list of service bulletins.*|record of revisions)$", re.I)


def toc_marks(doc, n) -> list[tuple[str, int]]:
    """PDF bookmarks (levels 1-3) as (title, page). Generic titles get their parent ("Electrical > General"),
    front matter is skipped, and entries starting on the same page are merged."""
    stack, marks = {}, []
    for lvl, title, p in doc.get_toc():
        title = re.sub(r"\s+", " ", title).strip()
        stack[lvl] = title
        for k in [k for k in stack if k > lvl]:
            del stack[k]
        if lvl > 3 or not (1 <= p <= n) or SKIP_TOC.match(title):
            continue
        parent = stack.get(lvl - 1, "")
        parent = re.sub(r"^SECTION [\d-]+\s*", "", parent).strip()
        label = f"{parent.title()} > {title.title()}" if parent and lvl > 1 else re.sub(r"^SECTION [\d-]+\s*", "", title).title() or title
        label = re.sub(r"\bSection [\d-]+\s+", "", label)
        if marks and marks[-1][1] == p:
            if len(marks[-1][0]) < 120:
                marks[-1] = (f"{marks[-1][0]} / {title.title()}", p)
        else:
            marks.append((label, p))
    return marks


def font_headings(doc) -> list[tuple[str, int]]:
    """Headings = short lines set noticeably larger than the body font (PyMuPDF heading tree)."""
    sizes, lines = Counter(), []
    for pno, page in enumerate(doc):
        for b in page.get_text("dict").get("blocks", []):
            for l in b.get("lines", []):
                text = "".join(s["text"] for s in l["spans"]).strip()
                if not text or not l["spans"]:
                    continue
                size = round(max(s["size"] for s in l["spans"]), 1)
                sizes[size] += len(text)
                lines.append((pno + 1, size, text))
    if not sizes:
        return []
    body = sizes.most_common(1)[0][0]
    out, per = [], {}
    for pno, size, text in lines:
        if size >= body * 1.25 and 4 <= len(text) <= 80 and re.search(r"[A-Za-z]{4}", text) and not text.lower().startswith("figure"):
            if (not out or out[-1][0] != text) and per.get(pno, 0) < 3:
                per[pno] = per.get(pno, 0) + 1
                out.append((text, pno))
    return out


def docling_heading_marks(headings) -> list[tuple[str, int]]:
    """Docling section headers (levels 1-2) that look like real headings."""
    out = []
    for lvl, title, p in headings or []:
        t = re.sub(r"\s+", " ", str(title)).strip()
        if int(lvl) <= 2 and (_heading_ok(t) or SECTION_RE.match(t)) and not SKIP_TOC.match(t):
            if not out or out[-1][0] != t:
                out.append((t, int(p)))
    return out


GAMA_TITLES = {1: "General", 2: "Limitations", 3: "Emergency Procedures", 4: "Normal Procedures", 5: "Performance",
               6: "Weight & Balance", 7: "Airplane & Systems Description", 8: "Handling, Service & Maintenance",
               9: "Supplements"}
GAMA_RE = re.compile(r"^\W*section\s+([1-9])\b[\s:.\-]*(.*)$", re.I)
ATA_TITLES = {21: "Air Conditioning", 22: "Auto Flight", 23: "Communications", 24: "Electrical Power", 25: "Equipment",
              26: "Fire Protection", 27: "Flight Controls", 28: "Fuel", 29: "Hydraulic Power", 30: "Ice and Rain Protection",
              31: "Indicating / Recording", 32: "Landing Gear", 33: "Lights", 34: "Navigation", 35: "Oxygen",
              36: "Pneumatic", 38: "Water / Waste", 45: "Maintenance System", 49: "Airborne Auxiliary Power", 52: "Doors",
              61: "Propellers", 71: "Power Plant", 72: "Engine", 73: "Engine Fuel and Control", 74: "Ignition", 75: "Air",
              76: "Engine Controls", 77: "Engine Indicating", 78: "Exhaust", 79: "Oil", 80: "Starting"}
ATA_RE = re.compile(r"^\W*(?:chapter|ata)\s+(\d{2})\b|\b(\d{2})-\d{2}-\d{2}\b", re.I)


def gama_marks(raw_pages) -> list[tuple[str, int]]:
    """GAMA POH sections (SECTION 1 General ... SECTION 9 Supplements) or ATA chapters (jets), from running headers."""
    gama, ata, last_g, last_a = [], [], None, None
    for i, t in enumerate(raw_pages):
        lines = [l.strip() for l in t.splitlines() if l.strip()]
        edge = lines[:6] + lines[-4:]
        for l in edge:
            m = GAMA_RE.match(l)
            if m and len(l) < 70:
                num = int(m.group(1))
                if num != last_g:
                    gama.append((num, i + 1))
                    last_g = num
                break
        for l in edge:
            m = ATA_RE.search(l)
            if m:
                num = int(m.group(1) or m.group(2))
                if num in ATA_TITLES and num != last_a:
                    ata.append((num, i + 1))
                    last_a = num
                break
    best, titles, word = (gama, GAMA_TITLES, "Section") if len({g for g, _ in gama}) >= len({a for a, _ in ata}) else (ata, ATA_TITLES, "Chapter")
    if len({g for g, _ in best}) < 3:
        return []
    out = []
    for num, p in best:
        out += [(f"{word} {num}", p), (titles[num], p)]
    return out


def split_sections(doc, pages, raw_pages, headings=None):
    """Section marks + the method used: bookmarks -> Docling heading tree -> GAMA/ATA -> PyMuPDF headings -> size."""
    n = len(pages)
    for method, fn in (("bookmarks", lambda: toc_marks(doc, n)), ("docling_headings", lambda: docling_heading_marks(headings)),
                       ("gama", lambda: gama_marks(raw_pages)), ("font_headings", lambda: font_headings(doc))):
        marks = fn()
        if len([m for m in marks if _heading_ok(m[0]) or SECTION_RE.match(m[0])]) >= 3:
            if method == "gama":  # sub-headings inside the big GAMA sections (systems, procedures)
                marks = marks + [m for m in font_headings(doc) if _heading_ok(m[0])]
            break
    else:
        method, marks = "size", []
    if method == "size":
        step = max(3, min(10, math.ceil(n / 40)))
        marks = [(f"Pages {i + 1}-{min(i + step, n)}", i + 1) for i in range(0, n, step)]
    marks = sorted(marks, key=lambda m: m[1])
    out = []
    for k, (title, p) in enumerate(marks):
        end = max(p, (marks[k + 1][1] - 1) if k + 1 < len(marks) else n)
        out.append({"title": title, "page_start": p, "page_end": end})
    return out, method


def analyze(path, detect_sections=None, progress=None):
    """Full local analysis. Returns (analysis_dict, pages). Pages are Markdown (Docling or PyMuPDF fallback);
    everything is cached on disk per file hash, so a manual is converted once."""
    storage.ensure_local(path)
    sha = file_sha256(path)
    cached = load_pages(sha)
    if cached:
        return cached["analysis"], cached["pages"]
    conv = convert.convert(path, sha, progress)
    doc = fitz.open(path)
    raw = conv["raw"]
    pages, rep = strip_headers_footers(conv["pages"])
    seen, flags = set(), []
    for t in pages:
        flags.append(classify_page(t, seen))
    supp = find_supplements(raw)
    raw_sections, method = split_sections(doc, pages, raw, conv.get("headings"))
    if method == "size":
        sections = [dict(s, major=True) for s in raw_sections]
    else:
        sections = coarsen(raw_sections, len(pages), flags, supplements=supp)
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
        out.append({"id": k, "title": s["title"], "page_start": s["page_start"], "page_end": s["page_end"],
                    "pages": len(rng), "content_pages": len(content), "chars": sum(len(pages[p - 1]) for p in content),
                    "topic": topic, "default": not boiler and not major_optional, "boilerplate": boiler})
    fc = Counter(flags)
    facts = factlib.extract_facts(pages, out, flags)
    analysis = {"version": ANALYSIS_VERSION, "sha256": sha, "page_count": len(pages), "ocr_pages": conv["ocr_pages"],
                "converter": conv["converter"], "converter_error": conv.get("error"), "convert_seconds": conv.get("seconds"),
                "tables": conv.get("tables", 0), "fallback_pages": len(conv.get("fallback_pages") or []),
                "split_method": method, "header_footer_lines": rep, "flags": "".join(flags), "chars": [len(t) for t in pages],
                "counts": {"content": fc["c"], "blank": fc["b"], "boilerplate": fc["x"], "duplicate": fc["d"]},
                "aircraft_class": factlib.aircraft_class(pages, flags), "facts": facts, "sections": out}
    _save_pages(sha, {"analysis": analysis, "pages": pages})
    return analysis, pages


def section_markdown(analysis, pages, sid):
    """Markdown of one section (content pages only) for the admin preview."""
    s = next((x for x in analysis["sections"] if x["id"] == sid), None)
    if not s:
        return None
    flags = analysis["flags"]
    return "\n\n".join(f"<!-- page {p}{'' if flags[p - 1] == 'c' else ' (skipped: ' + {'b': 'blank', 'x': 'boilerplate', 'd': 'duplicate'}[flags[p - 1]] + ')'} -->\n"
                        + (pages[p - 1] if flags[p - 1] == "c" else "") for p in range(s["page_start"], s["page_end"] + 1))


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


def chunk_cap():
    return max(2000, min(config.MAX_SECTION_CHARS, config.MAX_CALL_INPUT_TOKENS * 4))


def make_chunks(analysis, segments):
    """Selected pages -> chunks of at most chunk_cap() chars (= one lesson call's source). Consecutive small sections
    (< MIN_SECTION_CHARS) are batched into one chunk so tiny sections never cost a call each."""
    chars, cap = analysis["chars"], chunk_cap()
    raw = []
    for title, pages in segments:
        cur, size = [], 0
        for p in pages:
            if cur and (size + chars[p - 1] > cap or p != cur[-1] + 1 and size > cap / 2):
                raw.append({"section": title, "sections": [title], "pages": cur, "chars": size})
                cur, size = [], 0
            cur.append(p)
            size += chars[p - 1]
        if cur:
            raw.append({"section": title, "sections": [title], "pages": cur, "chars": size})
    chunks = []
    for c in raw:
        last = chunks[-1] if chunks else None
        if (last and c["chars"] < config.MIN_SECTION_CHARS and last["chars"] < config.MIN_SECTION_CHARS
                and last["chars"] + c["chars"] <= cap and c["section"] != last["section"]):
            last["pages"] += c["pages"]
            last["chars"] += c["chars"]
            last["sections"].append(c["section"])
        else:
            chunks.append(c)
    for i, c in enumerate(chunks):
        c["id"] = f"c{i + 1}"
    return chunks


def lesson_budget(pages):
    """Number of lessons for a selection: ~1 per 10 content pages, capped."""
    return min(config.MAX_LESSONS_PER_JOB, max(3, math.ceil(pages / 10))) if pages else 0


# token model used for estimates (prompt sizes measured from the v0.3 prompts; outputs are the JSON caps)
PLAN_PROMPT_TOKENS, PLAN_LINE_TOKENS, PLAN_OUT_PER_LESSON = 520, 40, 45
LESSON_PROMPT_TOKENS, LESSON_FACT_TOKENS, LESSON_OUT_TOKENS = 430, 120, 1700
TEMPLATE_SAVED_TOKENS = 260  # what one LLM-written numeric question costs (output + its share of the input)


def selected_facts(analysis, segs):
    pages = {p for _, ps in segs for p in ps}
    return [f for f in analysis.get("facts") or [] if f["page"] in pages]


def estimate(analysis, selection, cached_lessons=0, lessons=None):
    """Cost estimate before any call. Stage 1 = one strong-model outline call; stage 2 = one cheap call per lesson
    (cached lessons are free); numeric questions come from templates (0 tokens)."""
    segs, truncated = selected_segments(analysis, selection)
    chunks = make_chunks(analysis, segs)
    pages = sum(len(p) for _, p in segs)
    chars = sum(c["chars"] for c in chunks)
    n_lessons = lessons if lessons is not None else lesson_budget(pages)
    new_lessons = max(0, n_lessons - cached_lessons)
    src_per_lesson = min(config.MAX_CALL_INPUT_TOKENS, int(chars / 4 / max(1, n_lessons))) if chunks else 0
    plan_in = PLAN_PROMPT_TOKENS + PLAN_LINE_TOKENS * len(chunks) if pages else 0
    plan_out = 250 + PLAN_OUT_PER_LESSON * n_lessons if pages else 0
    cheap_in = new_lessons * (LESSON_PROMPT_TOKENS + LESSON_FACT_TOKENS + src_per_lesson)
    cheap_out = new_lessons * LESSON_OUT_TOKENS
    review = new_lessons if config.REVIEW_PASS else 0
    author_in = plan_in + review * 900
    author_out = plan_out + review * 150
    facts = selected_facts(analysis, segs)
    tq = len(factlib.template_questions(facts))
    # v0.2 pipeline on the same selection: cheap extraction per chunk + plan + one strong-model call per lesson
    legacy = int(chars / 4) + 700 * len(chunks) + 1100 * len(chunks) + 1500 + 150 * len(chunks) + n_lessons * 6200
    est = {"selected_pages": pages, "truncated_pages": truncated, "max_pages_per_job": config.MAX_PAGES_PER_JOB,
           "chars": chars, "chunks": len(chunks), "lessons": n_lessons, "cached_lessons": min(cached_lessons, n_lessons),
           "calls": {"cheap": new_lessons, "author": (1 if pages else 0) + review},
           "tokens": {"cheap_in": cheap_in, "cheap_out": cheap_out, "author_in": author_in, "author_out": author_out},
           "stage1_tokens": plan_in + plan_out, "per_lesson_tokens": LESSON_PROMPT_TOKENS + LESSON_FACT_TOKENS + src_per_lesson + LESSON_OUT_TOKENS,
           "facts": len(facts), "template_questions": tq, "template_tokens_saved": tq * TEMPLATE_SAVED_TOKENS,
           "models": {"cheap": config.ABACUS_CHEAP_MODEL, "author": config.ABACUS_AUTHOR_MODEL},
           "budget_tokens": config.JOB_BUDGET_TOKENS, "legacy_tokens": legacy, "legacy_author_tokens": legacy}
    total = cheap_in + cheap_out + author_in + author_out
    est["total_tokens"] = total
    if config.CREDITS_PER_1M_CHEAP or config.CREDITS_PER_1M_AUTHOR:
        est["credits"] = round((cheap_in + cheap_out) / 1e6 * config.CREDITS_PER_1M_CHEAP
                               + (author_in + author_out) / 1e6 * config.CREDITS_PER_1M_AUTHOR, 1)
        est["credits_saved_by_templates"] = round(tq * TEMPLATE_SAVED_TOKENS / 1e6 * config.CREDITS_PER_1M_CHEAP, 2)
    return est
