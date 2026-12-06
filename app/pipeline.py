"""Manual -> draft course pipeline (cost-aware).

1. analyze_document (no LLM): local text extraction (OCR only for pages without a text layer), header/footer
   stripping, blank/boilerplate/duplicate page removal, section outline, cost estimate -> admin picks sections.
2. process_document: selected content pages -> chunks -> CHEAP model extracts cited facts per chunk (cached per
   document hash + pages) -> STRONG model plans a teaching-flow course from a compact digest -> STRONG model writes
   each lesson from its facts plus a short excerpt (cached) -> validate & drop uncited items -> figures only where a
   lesson asks for a schematic -> "find it on the schematic" items from labels printed on the figure (no vision call
   unless ENABLE_VISION_HOTSPOTS) -> draft course for admin review.
"""
import hashlib
import json
import os
import re
import urllib.parse
import uuid

import fitz

from . import analyze, config, db, llm, mock_llm

PROMPT_VERSION = 3

# Teaching flow (basics -> power -> systems & avionics -> operation -> SRM), like the reference course map.
STAGES = [
    ("Preflight", "what you are flying (type, engines, dimensions, certification), crew, nose to tail walk-around, "
                  "systems at a glance, cockpit layout and displays, ramp safety / danger areas"),
    ("Power and propulsion", "engine, propeller, ignition, engine controls and indications"),
    ("Electrical, fuel and fire", "electrical system, fuel system, fire detection and extinguishing"),
    ("Air, ice and pressure", "bleed air / pneumatics, ice and rain protection, heating, air conditioning, pressurization, oxygen"),
    ("Moving parts and avionics", "hydraulics, landing gear and brakes, flight controls and trim, lighting, avionics, "
                                  "instruments, autopilot, navigation and communication"),
    ("Operating the airplane", "normal procedures from preflight to shutdown, weight and balance and loading"),
    ("Limitations, performance and memory items", "limitations, performance, emergency and abnormal procedures, memory items"),
    ("Single-pilot resource management", "checklist discipline, workload, automation use and decision making - only "
                                         "where the manual itself covers it"),
]
TOPIC_STAGE = {
    "general": 0, "crew": 0, "cockpit": 0, "ramp_safety": 0, "handling_servicing": 0, "other": 0,
    "powerplant": 1, "propeller": 1,
    "electrical": 2, "fuel": 2, "fire_protection": 2,
    "pneumatics": 3, "ice_rain": 3, "air_conditioning_pressurization": 3, "oxygen": 3,
    "hydraulics": 4, "landing_gear_brakes": 4, "flight_controls": 4, "lighting": 4, "avionics": 4,
    "normal_procedures": 5, "weight_balance": 5,
    "limitations": 6, "performance": 6, "abnormal_procedures": 6, "emergency_procedures": 6, "memory_items": 6,
    "srm": 7,
}
CATEGORY = {"general": "GENERAL", "crew": "GENERAL", "cockpit": "COCKPIT", "ramp_safety": "SAFETY", "other": "GENERAL",
            "handling_servicing": "GROUND", "powerplant": "POWERPLANT", "propeller": "PROPELLER", "electrical": "ELECTRICAL",
            "fuel": "FUEL", "fire_protection": "FIRE", "pneumatics": "PNEUMATICS", "ice_rain": "ICE & RAIN",
            "air_conditioning_pressurization": "PRESSURIZATION", "oxygen": "OXYGEN", "hydraulics": "HYDRAULICS",
            "landing_gear_brakes": "GEAR & BRAKES", "flight_controls": "FLIGHT CONTROLS", "lighting": "LIGHTING",
            "avionics": "AVIONICS", "normal_procedures": "PROCEDURES", "weight_balance": "LOADING",
            "limitations": "LIMITATIONS", "performance": "PERFORMANCE", "abnormal_procedures": "ABNORMAL",
            "emergency_procedures": "EMERGENCY", "memory_items": "MEMORY ITEMS", "srm": "SRM"}

EXTRACT_SYSTEM = """You extract training facts from pages of an aircraft POH/PIM/AFM. Use ONLY the SOURCE TEXT
(pages are marked [PAGE n]). Never use outside knowledge.
- Up to 20 facts, most useful for a pilot first: what a system does, its main parts, how it is controlled and indicated,
  numbers/limits/speeds/capacities, procedures and memory items, warnings and cautions.
- Each fact is short and self-contained; keep numbers, units and wording exactly as written; cite its page.
- "topic" is one of: {topics}.
- "figures": diagrams/schematics printed in these pages (page + caption as printed), [] if none.
Return ONLY JSON: {{"topic":"","summary":"one sentence","facts":[{{"fact":"","page":1,"kind":"fact|limit|procedure|warning"}}],
"figures":[{{"page":1,"caption":""}}]}}"""

PLAN_SYSTEM = """You design a mobile training course (short lessons, like a language-learning app) for pilots
transitioning to an aircraft. You get a DIGEST of the manual: one line per chunk
"id | pages | manual section | topic | summary | key facts".
Arrange the course as a teaching flow, NOT in manual order. Use these stages in this order (skip a stage the digest
does not cover; never invent content):
{stages}
Rules:
- Each stage has 1-4 units; each unit has 2-5 lessons; {lessons} lessons in total at most.
- Each lesson lists the chunk ids it is built from (1-3 chunks, related content). A chunk may be used once.
  Leave out chunks that add nothing for a pilot (conversion tables, revision notes, sample forms).
- Unit "category" is a short UPPERCASE label (GENERAL, ELECTRICAL, FUEL, AVIONICS, LIMITATIONS...).
- Titles are short and plain ("Systems at a glance", "Fuel system", "Engine failure after takeoff").
Return ONLY JSON: {{"short_code":"short aircraft code, e.g. C172S","groups":[{{"title":"stage title","units":[{{"title":"",
"category":"","description":"one sentence","lessons":[{{"title":"","chunks":["c1"]}}]}}]}}]}}"""

LESSON_SYSTEM = """You write one lesson of a mobile pilot-training course, using ONLY the FACTS and SOURCE EXCERPT
provided (pages are cited). Never use outside knowledge; keep numbers, limits and wording exactly as in the source.
Style (short, punchy, one idea per card):
- 3-6 concept "cards". "title": short, bold-style headline. "body": 1-3 short sentences or up to 5 "- " bullets, with key
  figures in **bold** (e.g. **180 HP**, **56 gal**). Optional "callout": one important note, caution or warning from
  the source (plain text), else null.
- "figure_page": ONLY for a card that explains a diagram/schematic listed in FIGURE PAGES and only when the picture
  genuinely helps (e.g. a system schematic); at most ONE card per lesson; otherwise null. Never use it for text pages.
- "questions": after every 1-2 cards add a question ("after_card" = 0-based index of the card it follows). Use a mix,
  and include at least one "tf", one "single" and one of "multi" / "scenario" / "match" in every lesson:
  "tf": statement, "answer": true/false.
  "single": "options" (3-4) + "correct":[index].
  "multi": select all that apply, 4-6 "options", "correct":[indexes].
  "scenario": "scenario":{{"facts":[["Phase","Climb"],["Indication","LOW VOLTS annunciator"]],"situation":"one line"}},
   "prompt":"What do you do?", "options" (3) + "correct":[index]. Only use procedures stated in the source.
  "match": "pairs":[["term","meaning"],...] (3-5 pairs).
  Wrong options must be plausible but clearly wrong according to the source.
- Every question has an "explanation" (shown as "Why it works:") that states the source fact.
- Every card and question cites "page" (a page number from the facts/excerpt) and "section".
- Also 2-3 harder "test_questions" (same format, no after_card) for the unit test.
Return ONLY JSON:
{{"cards":[{{"title":"","body":"","callout":null,"page":1,"section":"","figure_page":null}}],
"questions":[{{"after_card":0,"qtype":"single","prompt":"","options":[""],"correct":[0],"answer":null,"pairs":null,"scenario":null,
"explanation":"","page":1,"section":""}}],"test_questions":[]}}"""

HOTSPOT_SYSTEM = """You label regions of a figure from an aircraft manual for a "find it on the schematic" exercise.
Only label components whose name is printed on the figure or stated in the caption text provided. Never guess.
Return ONLY JSON: {"caption":"short figure title as printed, or ''","hotspots":[{"label":"name as printed","x":0.1,"y":0.2,"w":0.1,"h":0.05}]}
Coordinates are fractions (0-1) of image width/height for a box around the component (not just its text label).
Return at most 8 hotspots; return [] if the figure has no labelled components."""


class Job:
    def __init__(self, job_id):
        self.id = job_id

    def update(self, progress=None, message=None):
        if message:
            print(f"[job {self.id}] {message}")
        db.execute("UPDATE jobs SET progress=COALESCE(%s,progress), message=COALESCE(%s,message), "
                   "log = log || COALESCE(%s,'') WHERE id=%s",
                   [progress, message, (message + "\n") if message else None, self.id])


def _llm_json(system, user, model=None):
    if config.MOCK_LLM:
        return mock_llm.respond(system, user)
    return llm.chat_json(system, user, model=model)


class Usage:
    """Counts model calls per job so the admin sees what a generation really cost."""
    def __init__(self):
        self.calls = {"cheap": 0, "author": 0}
        self.cached = {"cheap": 0, "author": 0}
        self.chars = {"cheap": 0, "author": 0}

    def text(self):
        return (f"LLM calls: cheap {self.calls['cheap']} (+{self.cached['cheap']} cached), "
                f"author {self.calls['author']} (+{self.cached['author']} cached); "
                f"~{(self.chars['cheap']) // 4:,} cheap / ~{self.chars['author'] // 4:,} author input tokens")


def _model(tier):
    return "mock" if config.MOCK_LLM else (config.ABACUS_CHEAP_MODEL if tier == "cheap" else config.ABACUS_AUTHOR_MODEL)


def cache_key(kind, tier, *parts):
    raw = json.dumps([kind, PROMPT_VERSION, _model(tier), *parts], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def cached_llm(kind, tier, key_parts, system, user, usage=None, validate=None):
    """LLM JSON call through the llm_cache table: the same document pages + prompt version + model never cost twice."""
    key = cache_key(kind, tier, *key_parts)
    row = db.one("SELECT result FROM llm_cache WHERE key=%s", [key])
    if row:
        if usage:
            usage.cached[tier] += 1
        return row["result"]
    out = _llm_json(system, user, model=None if config.MOCK_LLM else _model(tier))
    if usage:
        usage.calls[tier] += 1
        usage.chars[tier] += len(system) + len(user)
    if not validate or validate(out):
        db.execute("INSERT INTO llm_cache(key,kind,model,result) VALUES (%s,%s,%s,%s) ON CONFLICT (key) DO NOTHING",
                   [key, kind, _model(tier), out])
    return out


def chunk_key(sha, chunk):
    return cache_key("extract", "cheap", sha, chunk["pages"])


def cached_chunk_count(sha, chunks):
    if not chunks:
        return 0
    keys = [chunk_key(sha, c) for c in chunks]
    return db.one("SELECT count(*) AS n FROM llm_cache WHERE key IN %s", [tuple(keys)])["n"]


# ---------- section outline (used by the local analysis) ----------

SKIP_TOC = re.compile(r"^(table of contents|contents|list of effective pages|log of (temporary )?revisions|"
                      r"letter of transmittal|list of service bulletins.*|record of revisions)$", re.I)


def toc_marks(doc, n) -> list[tuple[str, int]]:
    """Outline entries (levels 1-3) as (title, page). Generic titles get their parent ("Electrical > General"),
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


def detect_sections(doc, pages) -> list[dict]:
    """Return [{title, page_start, page_end}] using the PDF outline, else headings, else page blocks."""
    n = len(pages)
    marks = toc_marks(doc, n)
    if len(marks) < 3:
        marks = font_headings(doc)
    if len(marks) < 3:
        marks = []
        for i, t in enumerate(pages):
            for line in [l.strip() for l in t.splitlines()[:8] if l.strip()]:
                if 4 <= len(line) <= 60 and line.isupper() and re.search(r"[A-Z]{4}", line):
                    if not marks or marks[-1][0] != line:
                        marks.append((line, i + 1))
                    break
    if len(marks) < 3:
        marks = [(f"Pages {i + 1}-{min(i + 5, n)}", i + 1) for i in range(0, n, 5)]
    marks.sort(key=lambda m: m[1])
    out = []
    for k, (title, p) in enumerate(marks):
        end = max(p, (marks[k + 1][1] - 1) if k + 1 < len(marks) else n)
        out.append({"title": title, "page_start": p, "page_end": end})
    return out


def font_headings(doc) -> list[tuple[str, int]]:
    """Headings = short lines set noticeably larger than the body font (for PDFs without an outline)."""
    from collections import Counter
    sizes, lines = Counter(), []
    for pno, page in enumerate(doc):
        for b in page.get_text("dict").get("blocks", []):
            for l in b.get("lines", []):
                text = "".join(s["text"] for s in l["spans"]).strip()
                if not text or not l["spans"]:
                    continue
                size = round(max(s["size"] for s in l["spans"]), 1)
                bold = any(s["flags"] & 16 for s in l["spans"])
                sizes[size] += len(text)
                lines.append((pno + 1, size, bold, text))
    if not sizes:
        return []
    body = sizes.most_common(1)[0][0]
    marks = []
    for pno, size, bold, text in lines:
        if size >= body * 1.25 and 4 <= len(text) <= 80 and re.search(r"[A-Za-z]{4}", text) and not text.lower().startswith("figure"):
            if not marks or marks[-1][0] != text:
                marks.append((text, pno))
    # keep at most ~3 headings per page so the outline stays readable
    out, per = [], {}
    for t, p in marks:
        per[p] = per.get(p, 0) + 1
        if per[p] <= 3:
            out.append((t, p))
    return out


# ---------- validation ----------

def _cite_ok(item, n):
    try:
        p = int(item.get("page"))
    except (TypeError, ValueError):
        return False
    item["page"] = p
    return 1 <= p <= n


def normalize_question(q, n):
    """Validate one generated question; return a clean dict or None (dropped)."""
    if not isinstance(q, dict) or not _cite_ok(q, n) or not str(q.get("explanation", "")).strip():
        return None
    t = q.get("qtype")
    out = {"qtype": t, "prompt": str(q.get("prompt", "")).strip(), "explanation": q["explanation"].strip(),
           "page": q["page"], "section": str(q.get("section", "")).strip()}
    if not out["prompt"]:
        return None
    if t == "tf":
        ans = q.get("answer")
        if not isinstance(ans, bool):
            c = q.get("correct") or []
            if c in ([0], [1]):
                ans = c == [0]
            else:
                return None
        out.update(options=["True", "False"], correct=[0 if ans else 1])
    elif t in ("single", "scenario", "multi"):
        opts = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
        corr = sorted({int(c) for c in (q.get("correct") or []) if isinstance(c, int) and 0 <= c < len(opts)})
        if len(opts) < 2 or not corr or (t != "multi" and len(corr) != 1):
            return None
        out.update(options=opts, correct=corr)
        if t == "scenario":
            sc = q.get("scenario") or {}
            out["scenario"] = {"facts": [[str(a), str(b)] for a, b in (sc.get("facts") or []) if a and b][:4],
                               "situation": str(sc.get("situation", "")).strip()}
            if not out["scenario"]["situation"]:
                return None
    elif t == "match":
        pairs = [[str(a).strip(), str(b).strip()] for a, b in (q.get("pairs") or []) if str(a).strip() and str(b).strip()]
        if len(pairs) < 2:
            return None
        out["pairs"] = pairs[:6]
    else:
        return None
    return out


def normalize_card(c, n):
    if not isinstance(c, dict) or not _cite_ok(c, n) or not str(c.get("body", "")).strip():
        return None
    fp = c.get("figure_page")
    return {"title": str(c.get("title", "")).strip() or "Overview", "body": c["body"].strip(), "page": c["page"],
            "section": str(c.get("section", "")).strip(), "callout": str(c.get("callout") or "").strip(),
            "figure_page": int(fp) if isinstance(fp, int) and 1 <= fp <= n else None}


# ---------- figures ----------

def largest_drawing_cluster(page, drawings, gap=14):
    """Group drawing paths whose (padded) boxes touch; return the box of the biggest group.

    Ignores page-wide rules/frames so the crop is the figure, not the whole page."""
    pw, ph = page.rect.width, page.rect.height
    rects = [fitz.Rect(d["rect"]) for d in drawings
             if not (d["rect"].width > 0.9 * pw or d["rect"].height > 0.9 * ph)]
    clusters = []  # list of [rect, total_area]
    for r in rects:
        grown = r + (-gap, -gap, gap, gap)
        merged = [r, r.width * r.height + 1]
        rest = []
        for c in clusters:
            if grown.intersects(c[0]):
                merged = [merged[0] | c[0], merged[1] + c[1]]
            else:
                rest.append(c)
        clusters = rest + [merged]
    # re-merge clusters that ended up overlapping
    changed = True
    while changed:
        changed = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if (clusters[i][0] + (-gap, -gap, gap, gap)).intersects(clusters[j][0]):
                    clusters[i] = [clusters[i][0] | clusters[j][0], clusters[i][1] + clusters[j][1]]
                    clusters.pop(j)
                    changed = True
                    break
            if changed:
                break
    if not clusters:
        return None
    return max(clusters, key=lambda c: c[0].width * c[0].height)[0]


def snap_hotspot(page, clip, label):
    """Locate a printed label inside the figure crop; return its box as fractions of the crop, or None."""
    if page is None or clip is None:
        return None
    hits = [r for r in page.search_for(label, clip=clip) if clip.contains(r)]
    if not hits:
        return None
    r = hits[0] + (-3, -3, 3, 3)
    return {"x": (r.x0 - clip.x0) / clip.width, "y": (r.y0 - clip.y0) / clip.height,
            "w": r.width / clip.width, "h": r.height / clip.height}


def extract_figure(doc, document_id, page_no) -> int | None:
    """Store the real figure from a manual page; reuse if already extracted."""
    ex = db.one("SELECT id FROM figures WHERE document_id=%s AND page=%s ORDER BY id LIMIT 1", [document_id, page_no])
    if ex:
        return ex["id"]
    os.makedirs(config.FIG_DIR, exist_ok=True)
    page = doc[page_no - 1]
    path = os.path.join(config.FIG_DIR, f"{document_id}_{page_no}_{uuid.uuid4().hex[:8]}.png")
    kind = "embedded"
    best = None
    for img in page.get_images(full=True):
        try:
            rects = page.get_image_rects(img[0])
        except Exception:
            rects = []
        for r in rects:
            if r.width * r.height > (best.width * best.height if best else 0):
                best = r
    if best is not None and best.width * best.height < 0.04 * page.rect.width * page.rect.height:
        best = None  # tiny logo/icon
    clip = best
    if clip is None:
        drawings = page.get_drawings()
        if len(drawings) >= 15:  # vector schematic: crop to the largest cluster of drawing paths
            kind = "vector"
            clip = largest_drawing_cluster(page, drawings)
            if clip is not None:
                clip = (clip + (-12, -12, 12, 12)) & page.rect
                if clip.width * clip.height < 0.05 * page.rect.width * page.rect.height:
                    clip = None
    if clip is None:
        return None
    pix = page.get_pixmap(clip=clip, dpi=150)
    pix.save(path)
    row = db.one("INSERT INTO figures(document_id,page,path,width,height,kind,clip) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                 [document_id, page_no, path, pix.width, pix.height, kind, [clip.x0, clip.y0, clip.x1, clip.y1]])
    return row["id"]


def propose_hotspots(figure_id, page_text="", page=None):
    f = db.one("SELECT * FROM figures WHERE id=%s", [figure_id])
    if config.MOCK_LLM:
        data = mock_llm.hotspots(f)
    else:
        data = llm.vision_json(HOTSPOT_SYSTEM, f"Text printed on the same manual page:\n{page_text[:3000]}", f["path"])
    clip = fitz.Rect(f["clip"]) if f.get("clip") else None
    spots, seen = [], set()
    for h in data.get("hotspots", [])[:8]:
        label = str(h.get("label") or "").strip()[:80]
        if not label or label.lower() in seen:
            continue
        snapped = snap_hotspot(page, clip, label)
        if snapped:  # exact position of the printed label in the PDF
            box, approx = snapped, False
        else:  # scanned/raster figure: keep the model's estimate, flagged for admin review
            try:
                box = {k: max(0.0, min(1.0, float(h[k]))) for k in ("x", "y", "w", "h")}
            except (KeyError, TypeError, ValueError):
                continue
            approx = True
        if box["w"] > 0.005 and box["h"] > 0.005:
            seen.add(label.lower())
            spots.append({"label": label, "x": box["x"], "y": box["y"], "w": min(box["w"], 1 - box["x"]),
                          "h": min(box["h"], 1 - box["y"]), "approx": approx})
    db.execute("UPDATE figures SET hotspots=%s, caption=COALESCE(NULLIF(%s,''),caption) WHERE id=%s",
               [spots, str(data.get("caption", ""))[:200], figure_id])
    return spots


# ---------- storage ----------

def _insert_step(lesson_id, pos, typ, data, page, section, figure_id=None):
    db.execute("INSERT INTO steps(lesson_id,position,type,qtype,data,source_page,source_section,figure_id) "
               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
               [lesson_id, pos, typ, data.get("qtype"), data, page, section, figure_id])


def _question_data(q):
    return {k: v for k, v in q.items() if k not in ("page", "section")}


def hotspot_question(fig):
    spots = fig["hotspots"]
    if len(spots) < 2:
        return None
    i = (fig["id"] * 7) % len(spots)
    label = spots[i]["label"]
    return {"qtype": "hotspot", "prompt": f"Find it on the schematic: tap the {label}.", "correct": [i],
            "explanation": f"The {label} is labelled on this figure from page {fig['page']} of the manual."}


def has_figure(page) -> bool:
    """Cheap test for a real figure: a large embedded image or a dense vector drawing."""
    area = page.rect.width * page.rect.height
    for img in page.get_images(full=True):
        try:
            if any(r.width * r.height > 0.15 * area for r in page.get_image_rects(img[0])):
                return True
        except Exception:
            pass
    return len(page.get_drawings()) >= 150


LABEL_SKIP = re.compile(r"^(figure|fig\.|note|caution|warning|section|page|revision|cessna|model)\b|^\d|[.]{2}", re.I)


def local_hotspots(figure_id, page):
    """Hotspots from component labels printed inside the figure (PDF text layer) - no LLM / vision call."""
    f = db.one("SELECT * FROM figures WHERE id=%s", [figure_id])
    if page is None or not f.get("clip"):
        return []
    clip = fitz.Rect(f["clip"])
    spots, seen = [], set()
    for b in page.get_text("dict", clip=clip).get("blocks", []):
        for l in b.get("lines", []):
            text = re.sub(r"\s+", " ", "".join(sp["text"] for sp in l["spans"])).strip()
            if not (3 <= len(text) <= 40) or LABEL_SKIP.search(text) or not re.search(r"[A-Za-z]{3}", text):
                continue
            if text.lower() in seen or len(text.split()) > 5:
                continue
            r = fitz.Rect(l["bbox"]) + (-3, -3, 3, 3)
            if not clip.contains(r):
                continue
            seen.add(text.lower())
            spots.append({"label": text, "x": (r.x0 - clip.x0) / clip.width, "y": (r.y0 - clip.y0) / clip.height,
                          "w": r.width / clip.width, "h": r.height / clip.height, "approx": False})
    spots = spots[:8]
    if spots:
        db.execute("UPDATE figures SET hotspots=%s WHERE id=%s", [spots, figure_id])
    return spots


def write_lesson(doc, document_id, lesson_id, n, gen, allowed_figures=(), default_section=""):
    """Store generated cards/questions for a lesson; returns validated test questions.

    No page images by default: a figure is attached only when the model points a card at one of the lesson's real
    figure pages (schematics), at most one per lesson."""
    cards = [c for c in (normalize_card(c, n) for c in gen.get("cards", [])) if c]
    qs = []
    for q in gen.get("questions", []):
        nq = normalize_question(q, n)
        if nq:
            nq["after"] = q.get("after_card") if isinstance(q.get("after_card"), int) else len(cards) - 1
            qs.append(nq)
    tests = [t for t in (normalize_question(q, n) for q in gen.get("test_questions", [])) if t]
    allowed, used = set(allowed_figures), False
    for c in cards:
        if c["figure_page"] and (used or c["figure_page"] not in allowed):
            c["figure_page"] = None
        elif c["figure_page"]:
            used = True
    db.execute("DELETE FROM steps WHERE lesson_id=%s", [lesson_id])
    pos = 0
    figs = []
    for ci, c in enumerate(cards):
        fid = extract_figure(doc, document_id, c["figure_page"]) if c["figure_page"] else None
        if fid:
            figs.append(fid)
        sec = c["section"] or default_section
        body = c["body"] + ("\n\n" + "\n".join(f"> {x}" for x in c["callout"].splitlines() if x.strip()) if c["callout"] else "")
        _insert_step(lesson_id, pos, "card", {"title": c["title"], "body": body}, c["page"], sec, fid)
        pos += 1
        for q in [q for q in qs if q["after"] == ci or (ci == len(cards) - 1 and q["after"] >= len(cards))]:
            _insert_step(lesson_id, pos, "question", _question_data({k: v for k, v in q.items() if k != "after"}),
                         q["page"], q["section"] or default_section)
            pos += 1
    return tests, figs, pos


def add_hotspot_questions(course_id, job=None):
    """'Find it on the schematic' questions for figures used in the course. Labels come from the PDF text layer;
    a vision model is only called when ENABLE_VISION_HOTSPOTS is on (it sends the image = extra cost)."""
    rows = db.query("""SELECT DISTINCT s.figure_id, s.lesson_id FROM steps s JOIN lessons l ON l.id=s.lesson_id
                       JOIN units u ON u.id=l.unit_id WHERE u.course_id=%s AND s.figure_id IS NOT NULL""", [course_id])
    if not rows:
        return
    course = db.one("SELECT document_id FROM courses WHERE id=%s", [course_id])
    doc = fitz.open(db.one("SELECT path FROM documents WHERE id=%s", [course["document_id"]])["path"])
    for r in rows[: config.MAX_HOTSPOT_FIGURES]:
        fig = db.one("SELECT * FROM figures WHERE id=%s", [r["figure_id"]])
        page = doc[fig["page"] - 1]
        if not fig["hotspots"]:
            try:
                fig["hotspots"] = local_hotspots(fig["id"], page)
                if len(fig["hotspots"]) < 2 and config.ENABLE_VISION_HOTSPOTS:
                    fig["hotspots"] = propose_hotspots(fig["id"], page.get_text(), page)
            except Exception as e:
                if job:
                    job.update(message=f"Hotspots failed for figure {fig['id']}: {e}")
                continue
        q = hotspot_question(fig)
        if q and not db.one("SELECT 1 FROM steps WHERE lesson_id=%s AND qtype='hotspot' AND figure_id=%s", [r["lesson_id"], fig["id"]]):
            card = db.one("SELECT position FROM steps WHERE lesson_id=%s AND figure_id=%s AND type='card' ORDER BY position LIMIT 1",
                          [r["lesson_id"], fig["id"]])
            pos = (card["position"] + 1) if card else db.one("SELECT COALESCE(MAX(position),0)+1 AS p FROM steps WHERE lesson_id=%s", [r["lesson_id"]])["p"]
            db.execute("UPDATE steps SET position=position+1 WHERE lesson_id=%s AND position>=%s", [r["lesson_id"], pos])
            _insert_step(r["lesson_id"], pos, "question", q, fig["page"], "Figure", fig["id"])


# ---------- jobs ----------

def _doc_and_analysis(d, job=None):
    """Return (analysis, pages) for a document, running the local analysis once and caching it."""
    pages = None
    if d.get("analysis") and d.get("sha256"):
        cached = analyze.load_pages(d["sha256"])
        if cached and cached["analysis"].get("version") == analyze.ANALYSIS_VERSION:
            return cached["analysis"], cached["pages"]
    if job:
        job.update(2, "Analyzing the PDF locally (text layer; OCR only for pages without text)")
    analysis, pages = analyze.analyze(d["path"], detect_sections,
                                      (lambda i: job.update(2 + int(8 * i / max(1, d.get("page_count") or 500)),
                                                            f"Reading page {i + 1}")) if job else None)
    db.execute("UPDATE documents SET sha256=%s, analysis=%s, page_count=%s WHERE id=%s",
               [analysis["sha256"], analysis, analysis["page_count"], d["id"]])
    return analysis, pages


def estimate_for(analysis, selection):
    segs, _ = analyze.selected_segments(analysis, selection or {})
    chunks = analyze.make_chunks(analysis, segs)
    return analyze.estimate(analysis, selection or {}, cached_chunk_count(analysis["sha256"], chunks))


def run_analyze_document(job: Job, payload):
    """Free, local step: no LLM. Leaves the course waiting for the admin to pick sections."""
    d = db.one("SELECT * FROM documents WHERE id=%s", [payload["document_id"]])
    analysis, _ = _doc_and_analysis(d, job)
    c = analysis["counts"]
    course_id = payload.get("course_id")
    est = estimate_for(analysis, payload.get("selection"))
    if payload.get("auto_generate") and course_id:
        db.execute("UPDATE courses SET gen_state='queued' WHERE id=%s", [course_id])
        enqueue("process_document", {k: v for k, v in payload.items() if k != "auto_generate"})
    elif course_id:
        db.execute("UPDATE courses SET gen_state='awaiting_selection' WHERE id=%s", [course_id])
        if payload.get("request_id"):
            db.execute("UPDATE aircraft_requests SET status='in_review', course_id=%s, admin_flag='Choose sections and generate', "
                       "updated_at=now() WHERE id=%s", [course_id, payload["request_id"]])
    job.update(100, f"Analyzed {analysis['page_count']} pages: {c['content']} content, {c['blank']} blank, "
                    f"{c['boilerplate']} boilerplate, {c['duplicate']} duplicate, OCR on {analysis['ocr_pages']}; "
                    f"{len(analysis['sections'])} sections. Default selection: {est['selected_pages']} pages, "
                    f"{est['calls']['cheap']} cheap + {est['calls']['author']} author calls. "
                    + ("Generation queued." if payload.get("auto_generate") else "Waiting for the admin to choose sections."))


def _chunk_text(pages, chunk, limit=None):
    text = "\n\n".join(f"[PAGE {p}]\n{pages[p - 1].strip()}" for p in chunk["pages"])
    return text[:limit] if limit else text


def _digest_line(ch, facts):
    fl = "; ".join(f["fact"] for f in facts.get("facts", [])[:4])[:420]
    return (f"{ch['id']} | p{ch['pages'][0]}-{ch['pages'][-1]} | {ch['section'][:60]} | {facts.get('topic', 'other')} | "
            f"{str(facts.get('summary', ''))[:160]} | {fl}")


def fallback_plan_chunks(chunks, facts, max_lessons):
    """Deterministic teaching-flow plan (used if the planner fails): chunks grouped by topic into the stages."""
    by_topic = {}
    for ch in chunks:
        t = facts[ch["id"]].get("topic") if facts[ch["id"]].get("topic") in TOPIC_STAGE else ch.get("topic", "other")
        by_topic.setdefault(t if t in TOPIC_STAGE else "other", []).append(ch)
    groups = {}
    per = min(3, max(1, -(-len(chunks) // max(1, max_lessons))))  # chunks per lesson so every topic fits the budget
    for t in sorted(by_topic, key=lambda t: (TOPIC_STAGE[t], list(TOPIC_STAGE).index(t))):
        st = TOPIC_STAGE[t]
        chs = by_topic[t]
        unit = {"title": analyze.TOPICS[t].split(",")[0].capitalize(), "category": CATEGORY[t],
                "description": f"{analyze.TOPICS[t].capitalize()} as described in the manual.",
                "lessons": [{"title": (facts[chs[i]["id"]].get("summary") or chs[i]["section"])[:70],
                             "chunks": [ch["id"] for ch in chs[i:i + per]]} for i in range(0, len(chs), per)]}
        groups.setdefault(st, {"title": STAGES[st][0], "units": []})["units"].append(unit)
    plan = {"groups": [groups[k] for k in sorted(groups)]}
    return _cap_plan(plan, max_lessons)


def _cap_plan(plan, max_lessons, valid_ids=None):
    total, out = 0, []
    used = set()
    for g in plan.get("groups") or []:
        if not isinstance(g, dict):
            continue
        units = []
        for u in g.get("units") or []:
            if not isinstance(u, dict):
                continue
            lessons = []
            for l in u.get("lessons") or []:
                if not isinstance(l, dict) or total >= max_lessons:
                    continue
                ids = [c for c in (l.get("chunks") or []) if isinstance(c, str) and (valid_ids is None or c in valid_ids) and c not in used]
                if ids:
                    used.update(ids)
                    lessons.append({"title": str(l.get("title") or "Lesson")[:120], "chunks": ids[:3]})
                    total += 1
            if lessons:
                units.append({**u, "lessons": lessons})
        if units:
            out.append({"title": str(g.get("title") or "")[:80], "units": units})
    return {**plan, "groups": out}


def run_process_document(job: Job, payload):
    d = db.one("SELECT * FROM documents WHERE id=%s", [payload["document_id"]])
    course_id = payload["course_id"]
    c = db.one("SELECT * FROM courses WHERE id=%s", [course_id])
    analysis, pages = _doc_and_analysis(d, job)
    sha, n = analysis["sha256"], analysis["page_count"]
    selection = payload.get("selection") or c.get("selection") or {}
    segs, truncated = analyze.selected_segments(analysis, selection)
    chunks = analyze.make_chunks(analysis, segs)
    if not chunks:
        db.execute("UPDATE courses SET gen_state='awaiting_selection' WHERE id=%s", [course_id])
        raise ValueError("The selection contains no content pages")
    sec_topic = {s["title"]: s["topic"] for s in analysis["sections"]}
    for ch in chunks:
        ch["topic"] = sec_topic.get(ch["section"], "other")
    db.execute("UPDATE courses SET gen_state='generating', selection=%s, status='draft' WHERE id=%s", [selection, course_id])
    sel_pages = sum(len(p) for _, p in segs)
    job.update(10, f"{sel_pages} content pages selected in {len(chunks)} chunks"
                   + (f"; {truncated} pages over MAX_PAGES_PER_JOB={config.MAX_PAGES_PER_JOB} skipped" if truncated else ""))
    usage = Usage()
    aircraft = " ".join(x for x in (c["make"], c["model"], c["variant"]) if x)

    # 1) cheap model: cited facts per chunk (cached per document hash + pages)
    facts, failures = {}, 0
    topics = ", ".join(analyze.TOPICS)
    for k, ch in enumerate(chunks):
        job.update(10 + int(35 * k / len(chunks)), f"Extracting facts {k + 1}/{len(chunks)} (p{ch['pages'][0]}-{ch['pages'][-1]})")
        try:
            out = cached_llm("extract", "cheap", [sha, ch["pages"]], EXTRACT_SYSTEM.format(topics=topics),
                             f"Aircraft: {aircraft}\nManual section: {ch['section']}\n\nSOURCE TEXT:\n{_chunk_text(pages, ch)}",
                             usage, validate=lambda o: isinstance(o, dict) and o.get("facts"))
            out = out if isinstance(out, dict) else {}
            out["facts"] = [f for f in out.get("facts") or [] if isinstance(f, dict) and f.get("fact") and _cite_ok(f, n)]
            facts[ch["id"]] = out
            failures = 0
        except Exception as e:
            failures += 1
            job.update(message=f"Fact extraction failed for {ch['id']}: {e}")
            facts[ch["id"]] = {"facts": [], "topic": ch["topic"], "summary": ch["section"]}
            if failures >= 3 or (isinstance(e, llm.LLMError) and ("not configured" in str(e) or "credit" in str(e).lower() or "quota" in str(e).lower())):
                db.execute("UPDATE courses SET gen_state='failed' WHERE id=%s", [course_id])
                raise

    # 2) strong model: teaching-flow plan from a compact digest (no page text)
    max_lessons = analyze.lesson_budget(sel_pages)
    job.update(47, f"Planning the course ({max_lessons} lessons max)")
    digest = "\n".join(_digest_line(ch, facts[ch["id"]]) for ch in chunks)
    stages = "\n".join(f"{i + 1}. {t}: {desc}" for i, (t, desc) in enumerate(STAGES))
    ids = {ch["id"] for ch in chunks}
    try:
        plan = cached_llm("plan", "author", [sha, [ch["pages"] for ch in chunks], aircraft, max_lessons],
                          PLAN_SYSTEM.format(stages=stages, lessons=max_lessons),
                          f"Aircraft: {aircraft}\nDIGEST:\n{digest}", usage)
        plan = _cap_plan(plan if isinstance(plan, dict) else {}, max_lessons, ids)
    except Exception as e:
        job.update(message=f"Planner failed: {e}")
        plan = {}
    if not plan.get("groups"):
        job.update(message="Planner returned no lessons; using the topic-based teaching-flow plan")
        plan = {**plan, **fallback_plan_chunks(chunks, facts, max_lessons)}
    if plan.get("short_code"):
        db.execute("UPDATE courses SET short_code=%s WHERE id=%s AND short_code=''", [str(plan["short_code"])[:12], course_id])

    db.execute("DELETE FROM units WHERE course_id=%s", [course_id])
    by_id = {ch["id"]: ch for ch in chunks}
    specs, ui = [], 0
    for g in plan["groups"]:
        for u in g["units"]:
            unit = db.one("INSERT INTO units(course_id,position,title,category,description,group_title) "
                          "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                          [course_id, ui, str(u.get("title", "Unit"))[:120], str(u.get("category", ""))[:30].upper(),
                           str(u.get("description", ""))[:300], g["title"]])
            ui += 1
            for li, l in enumerate(u["lessons"]):
                lp = sorted({p for cid in l["chunks"] for p in by_id[cid]["pages"]})
                les = db.one("INSERT INTO lessons(unit_id,position,title,kind,page_start,page_end) "
                             "VALUES (%s,%s,%s,'lesson',%s,%s) RETURNING id", [unit["id"], li, l["title"], lp[0], lp[-1]])
                specs.append((unit["id"], les["id"], l["title"], u, g["title"], l["chunks"]))
            db.execute("INSERT INTO lessons(unit_id,position,title,kind) VALUES (%s,%s,'Unit test','unit_test')", [unit["id"], 999])

    # 3) strong model: each lesson from its facts + a short excerpt (cached)
    doc = fitz.open(d["path"])
    unit_tests = {}
    for k, (unit_id, lesson_id, title, u, stage, cids) in enumerate(specs):
        job.update(50 + int(38 * k / max(1, len(specs))), f"Writing lesson {k + 1}/{len(specs)}: {title}")
        try:
            lesson_pages = sorted({p for cid in cids for p in by_id[cid]["pages"]})
            # only diagrams the extractor saw (captioned figures/schematics) that are really drawn on the page
            named = {f.get("page") for cid in cids for f in facts[cid].get("figures") or [] if isinstance(f, dict)}
            fig_pages = [p for p in lesson_pages if p in named and has_figure(doc[p - 1])][:4]
            fl = "\n".join(f"- (p{f['page']}) {f['fact']}" for cid in cids for f in facts[cid].get("facts", []))
            excerpt = "\n\n".join(_chunk_text(pages, by_id[cid]) for cid in cids)[:config.MAX_AUTHOR_SOURCE_CHARS]
            figs = "\n".join(f"- page {p}" for p in fig_pages) or "none"
            gen = cached_llm("lesson", "author", [sha, [by_id[c]["pages"] for c in cids], title, u.get("title"), aircraft],
                             LESSON_SYSTEM,
                             f"Aircraft: {aircraft} ({c['short_code'] or plan.get('short_code') or ''})\nStage: {stage}\n"
                             f"Unit: {u.get('title')} [{u.get('category')}]\nLesson: {title}\n\nFACTS:\n{fl or '(none)'}\n\n"
                             f"FIGURE PAGES:\n{figs}\n\nSOURCE EXCERPT:\n{excerpt}", usage,
                             validate=lambda o: isinstance(o, dict) and o.get("cards"))
            tests, _, count = write_lesson(doc, d["id"], lesson_id, n, gen, fig_pages, by_id[cids[0]]["section"])
            if count == 0:
                db.execute("UPDATE lessons SET title=title || ' [EMPTY - review]' WHERE id=%s", [lesson_id])
            unit_tests.setdefault(unit_id, []).extend(tests)
        except Exception as e:
            job.update(message=f"Lesson '{title}' failed: {e}")
            db.execute("UPDATE lessons SET title=title || ' [FAILED - regenerate]' WHERE id=%s", [lesson_id])
            if isinstance(e, llm.LLMError) and "not configured" in str(e):
                raise

    for unit_id, tests in unit_tests.items():
        test = db.one("SELECT id FROM lessons WHERE unit_id=%s AND kind='unit_test'", [unit_id])
        for i, q in enumerate(tests[:12]):
            _insert_step(test["id"], i, "question", _question_data(q), q["page"], q["section"])
    job.update(90, "Adding 'find it on the schematic' items")
    add_hotspot_questions(course_id, job)
    db.execute("DELETE FROM lessons l WHERE kind='unit_test' AND NOT EXISTS (SELECT 1 FROM steps s WHERE s.lesson_id=l.id) "
               "AND unit_id IN (SELECT id FROM units WHERE course_id=%s)", [course_id])
    db.execute("UPDATE courses SET gen_state='generated' WHERE id=%s", [course_id])
    if payload.get("request_id"):
        db.execute("UPDATE aircraft_requests SET status='in_review', course_id=%s, admin_flag=NULL, updated_at=now() WHERE id=%s",
                   [course_id, payload["request_id"]])
    job.update(100, f"Draft course ready for review. {usage.text()}")


def run_regenerate_lesson(job: Job, payload):
    l = db.one("""SELECT l.*, u.course_id, u.title AS unit_title, u.category, u.group_title, c.make, c.model, c.variant,
                  c.short_code, c.document_id FROM lessons l
                  JOIN units u ON u.id=l.unit_id JOIN courses c ON c.id=u.course_id WHERE l.id=%s""", [payload["lesson_id"]])
    d = db.one("SELECT * FROM documents WHERE id=%s", [l["document_id"]])
    analysis, pages = _doc_and_analysis(d, job)
    n = len(pages)
    doc = fitz.open(d["path"])
    a, b = int(payload.get("page_start") or l["page_start"] or 1), int(payload.get("page_end") or l["page_end"] or 1)
    a, b = max(1, min(a, n)), max(1, min(b, n))
    db.execute("UPDATE lessons SET page_start=%s, page_end=%s, title=regexp_replace(title,' \\[(FAILED|EMPTY)[^]]*\\]','') WHERE id=%s", [a, b, l["id"]])
    job.update(20, f"Regenerating '{l['title']}' from pages {a}-{b}")
    flags = analysis["flags"]
    lp = [p for p in range(a, b + 1) if flags[p - 1] == "c"] or list(range(a, b + 1))
    fig_pages = [p for p in lp if has_figure(doc[p - 1])][:4]
    excerpt = "\n\n".join(f"[PAGE {p}]\n{pages[p - 1].strip()}" for p in lp)[:max(config.MAX_AUTHOR_SOURCE_CHARS, config.MAX_SECTION_CHARS)]
    aircraft = " ".join(x for x in (l["make"], l["model"], l["variant"]) if x)
    gen = _llm_json(LESSON_SYSTEM, f"Aircraft: {aircraft} ({l['short_code']})\nStage: {l['group_title']}\nUnit: {l['unit_title']} "
                                   f"[{l['category']}]\nLesson: {l['title']}\n\nFACTS:\n(none - use the excerpt)\n\nFIGURE PAGES:\n"
                                   + ("\n".join(f"- page {p}" for p in fig_pages) or "none") + f"\n\nSOURCE EXCERPT:\n{excerpt}",
                    model=None if config.MOCK_LLM else config.ABACUS_AUTHOR_MODEL)
    section = next((s["title"] for s in reversed(analysis["sections"]) if s["page_start"] <= a), "")
    write_lesson(doc, d["id"], l["id"], n, gen, fig_pages, section)
    add_hotspot_questions(l["course_id"], job)
    job.update(100, "Lesson regenerated")


def _search_note(tried, chosen_url=None):
    """Human-readable summary of what the manual search tried (shown to the admin)."""
    head = f"Selected: {chosen_url}\n" if chosen_url else ""
    rows = [t for t in tried if not t.get("chosen")]
    if not rows:
        return (head or "The web search returned no candidate PDFs. Please upload the POH/PIM manually.")[:4000]
    lines = []
    for t in rows:
        if t.get("error"):
            lines.append(f"- Search error: {t['error']}")
        else:
            lines.append(f"- {t.get('url', '?')}: {t.get('reason') or 'rejected'}")
    return (head + "Rejected candidates:\n" + "\n".join(lines))[:4000]


def run_find_manual(job: Job, payload):
    from . import search
    r = db.one("SELECT * FROM aircraft_requests WHERE id=%s", [payload["request_id"]])
    db.execute("UPDATE aircraft_requests SET status='searching', updated_at=now() WHERE id=%s", [r["id"]])
    job.update(5, f"Searching for a manual for {r['make']} {r['model']} {r['variant']}")
    try:
        path, url, tried, report = search.find_manual_report(r["make"], r["model"], r["variant"],
                                                             lambda m: job.update(message=m))
    except Exception as e:
        path, url, tried = None, None, [{"error": str(e)}]
        report = {"provider": config.MANUAL_SEARCH_PROVIDERS, "candidates": [], "chosen": None,
                  "verdict": f"Search failed: {type(e).__name__}: {str(e)[:200]}. Manual upload required."}
    if not path:
        db.execute("UPDATE aircraft_requests SET status='pending', admin_flag='Manual upload required', admin_note=%s, "
                   "search_report=%s, updated_at=now() WHERE id=%s", [_search_note(tried), report, r["id"]])
        job.update(100, "No acceptable manual found - flagged for manual upload")
        return
    chosen = next((t for t in tried if t.get("chosen")), {})
    d = db.one("INSERT INTO documents(filename,path,title,source_url,quality) VALUES (%s,%s,%s,%s,%s) RETURNING id",
               [urllib.parse.unquote(os.path.basename(url.split("?")[0])) or "manual.pdf", path,
                f"{r['make']} {r['model']} {r['variant']}".strip(), url, chosen])
    course_id = create_course(r["make"], r["model"], r["variant"], d["id"])
    db.execute("UPDATE aircraft_requests SET status='processing', document_id=%s, course_id=%s, admin_note=%s, "
               "search_report=%s, updated_at=now() WHERE id=%s", [d["id"], course_id, _search_note(tried, url), report, r["id"]])
    # free local analysis only; the admin chooses sections (and sees the cost estimate) before any LLM call
    enqueue("analyze_document", {"document_id": d["id"], "course_id": course_id, "request_id": r["id"]})
    job.update(100, f"Found {url}; local analysis queued")


def create_course(make, model, variant, document_id):
    title = " ".join(x for x in (make, model, variant) if x)
    return db.one("INSERT INTO courses(make,model,variant,title,document_id) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                  [make, model, variant, title, document_id])["id"]


def enqueue(job_type, payload):
    return db.one("INSERT INTO jobs(type,payload) VALUES (%s,%s) RETURNING id", [job_type, payload])["id"]


HANDLERS = {"analyze_document": run_analyze_document, "process_document": run_process_document, "regenerate_lesson": run_regenerate_lesson, "find_manual": run_find_manual}
