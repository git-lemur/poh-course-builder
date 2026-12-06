"""Manual -> draft course pipeline (v0.3, cost-aware, type-rating format).

0. analyze_document (no LLM, worker): Docling (or PyMuPDF fallback) -> per-page Markdown cached per file hash;
   blank/boilerplate/duplicate pages removed; sections split by bookmarks -> Docling headings -> GAMA/ATA -> size;
   numeric facts (V-speeds, weights, engine limits, ...) extracted with regex/table parsing. Admin picks sections.
1. plan_course (stage 1, ONE strong-model call): course outline in the type-rating teaching flow (phases -> units ->
   lessons) from a compact digest (section titles, headings, fact keys; no page text). Admin sees the outline with a
   per-lesson estimate and picks which lessons to generate.
2. generate_lessons (stage 2, cheap model, one call per lesson): only that lesson's Markdown (capped) + its facts.
   The model writes prose, scenarios and explanations in a compact JSON schema; numeric questions are templates
   (0 tokens). Cached by content hash; hard per-job token budget with clean pause/resume. No image is ever sent.
"""
import hashlib
import json
import os
import re
import urllib.parse
import uuid

import fitz

from . import analyze, config, db, facts as factlib, llm, mock_llm, storage

PROMPT_VERSION = 4

# Type-rating teaching flow (phases of the course map, like the reference CJ4 course).
STAGES = [
    ("Preflight", "what you are flying, crew, nose-to-tail walkaround, cockpit; power and propulsion; electrical; fuel; "
                  "powerplant; fire protection"),
    ("Air, ice and pressure", "pneumatics / bleed air, ice and rain protection, heating, air conditioning, pressurization, oxygen"),
    ("Moving parts and avionics", "hydraulics, landing gear and brakes, flight controls, avionics / autoflight, lighting, doors"),
    ("Operating the airplane", "normal procedures from preflight to shutdown, weight and balance and loading"),
    ("Limitations, performance and memory items", "limitations, performance, emergency and abnormal procedures, memory items"),
    ("Single-pilot resource management", "checklist discipline, workload, automation and decision making (only where the manual covers it)"),
]
# (stage, unit title, category, topics, applies(class) -> bool)
UNITS = [
    (0, "General", "GENERAL", ["general", "crew", "cockpit", "ramp_safety", "handling_servicing", "other"], None),
    (0, "Power and propulsion", "PROPULSION", ["propeller"], None),
    (0, "Electrical", "ELECTRICAL", ["electrical"], None),
    (0, "Fuel", "FUEL", ["fuel"], None),
    (0, "Powerplant", "POWERPLANT", ["powerplant"], None),
    (0, "Fire protection", "FIRE", ["fire_protection"], None),
    (1, "Pneumatics", "PNEUMATICS", ["pneumatics"], lambda k: k.get("engine") != "piston"),
    (1, "Ice and rain", "ICE & RAIN", ["ice_rain"], None),
    (1, "Air conditioning and pressurization", "ENVIRONMENTAL", ["air_conditioning_pressurization"], None),
    (1, "Oxygen", "OXYGEN", ["oxygen"], None),
    (2, "Hydraulics", "HYDRAULICS", ["hydraulics"], None),
    (2, "Landing gear and brakes", "GEAR & BRAKES", ["landing_gear_brakes"], None),
    (2, "Flight controls", "FLIGHT CONTROLS", ["flight_controls"], None),
    (2, "Avionics", "AVIONICS", ["avionics"], None),
    (2, "Lighting", "LIGHTING", ["lighting"], None),
    (3, "Normal procedures", "PROCEDURES", ["normal_procedures"], None),
    (3, "Weight and balance", "LOADING", ["weight_balance"], None),
    (4, "Limitations", "LIMITATIONS", ["limitations"], None),
    (4, "Performance", "PERFORMANCE", ["performance"], None),
    (4, "Emergency and abnormal procedures", "EMERGENCY", ["emergency_procedures", "abnormal_procedures"], None),
    (4, "Memory items", "MEMORY ITEMS", ["memory_items"], None),
    (5, "Single-pilot resource management", "SRM", ["srm"], None),
]
TOPIC_UNIT = {t: i for i, u in enumerate(UNITS) for t in u[3]}
TOPIC_STAGE = {t: UNITS[i][0] for t, i in TOPIC_UNIT.items()}
CATEGORY = {t: UNITS[i][2] for t, i in TOPIC_UNIT.items()}


def unit_title(i, klass):
    title = UNITS[i][1]
    if title.startswith("Air conditioning") and not (klass or {}).get("pressurized"):
        return "Heating and ventilation"
    return title


def class_line(k):
    k = k or {}
    bits = [("multi-engine " if k.get("multi_engine") else "single-engine ") + {"jet": "jet", "turboprop": "turboprop"}.get(k.get("engine"), "piston"),
            "pressurized" if k.get("pressurized") else "unpressurized"]
    for key, word in (("turbocharged", "turbocharged"), ("fuel_injected", "fuel injected"), ("retractable", "retractable gear"),
                      ("vacuum", "vacuum system / standby instruments")):
        if k.get(key):
            bits.append(word)
    if k.get("glass"):
        bits.append(k["glass"] + " avionics")
    return ", ".join(bits)


def catalog(klass):
    """Units that apply to this aircraft class (the planner may only use these)."""
    rows = []
    for i, (st, _t, cat, topics, ok) in enumerate(UNITS):
        if ok and not ok(klass or {}):
            continue
        rows.append(f"{STAGES[st][0]} > {unit_title(i, klass)} [{cat}] <- topics: {', '.join(topics)}")
    return "\n".join(rows)


PLAN_SYSTEM = """Design a type-rating ground-school course (short mobile lessons) for a pilot preparing for a checkride.
Input: aircraft class and a DIGEST, one line per source chunk: "id | pages | section | topic | headings | facts".
Use ONLY these phases > units, in this order (skip units with no chunks; never invent content):
{catalog}
Rules: 2-5 lessons per unit, {lessons} lessons in total at most; a lesson uses 1-2 related chunks, each chunk once;
drop chunks with nothing for a pilot. Cover systems (how it works, controls, indications, failures), limitations,
normal procedures, emergencies/memory items and performance. Titles short and plain ("Fuel system", "Engine fire").
JSON only: {{"code":"short aircraft code e.g. T182T","units":[{{"phase":"","unit":"","lessons":[{{"t":"","c":["c1"]}}]}}]}}"""

LESSON_SYSTEM = """Write one lesson of a type-rating ground-school app from the SOURCE (Markdown from the POH, pages
marked [PAGE n]) and FACTS. Never use outside knowledge; copy numbers and limits exactly; omit anything not in the source.
Audience: pilot preparing for a checkride. Second person, operational, short.
- 4-6 cards: "t" headline, "b" 1-3 short sentences or up to 5 "- " bullets, key numbers in **bold**; optional callout
  "ch" small-caps heading (e.g. CAUTION, MEMORY ITEM, WHY IT MATTERS) + "c" one sentence; "fig" a FIGURE PAGE only for
  a schematic that helps, else omit.
- After each card 2-3 questions ("a" = card index), mostly "scenario": "sc":{{"title":"short","chips":[["Phase","Climb"],
  ["Indication","..."]],"sit":"one line"}}, "q" (e.g. "What do you do?"), 3 "o" options each "decision - reason",
  "k":[index]. Also "tf" ("ans":true/false), "single" (4 "o"), "multi" (6 "o", several "k"), "match" ("pairs" 4).
- Do NOT write questions that only test a number from FACTS (those are added automatically).
- Every item has "p" (page). Every question has "why" (the source fact, shown as "Why it works:").
- "tq": 2 harder questions for the unit test (same format, no "a").
JSON only: {{"cards":[{{"t":"","b":"","ch":"","c":"","p":1}}],"qs":[{{"a":0,"type":"scenario","sc":{{}},"q":"","o":[],
"k":[0],"why":"","p":1}}],"tq":[]}}"""

REVIEW_SYSTEM = """You check quiz items of a pilot-training lesson against the SOURCE. Return JSON {"drop":[indexes]} for
items whose answer is wrong or not supported by the source; [] if all are fine."""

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


class BudgetExceeded(Exception):
    pass


def _llm_json(system, user, model=None, max_tokens=8000):
    if config.MOCK_LLM:
        return mock_llm.respond(system, user)
    return llm.chat_json(system, user, model=model, max_tokens=max_tokens)


def tokens(text):
    return (len(text) + 3) // 4


class Usage:
    """Tokens in/out per call and per tier for one job, plus the hard budget check."""
    def __init__(self, budget=None):
        self.calls = {"cheap": 0, "author": 0}
        self.cached = {"cheap": 0, "author": 0}
        self.tin = {"cheap": 0, "author": 0}
        self.tout = {"cheap": 0, "author": 0}
        self.log = []
        self.budget = config.JOB_BUDGET_TOKENS if budget is None else budget
        self.template_questions = 0

    @property
    def total(self):
        return sum(self.tin.values()) + sum(self.tout.values())

    def check(self, est_in, est_out):
        if self.budget and self.total + est_in + est_out > self.budget:
            raise BudgetExceeded(f"budget {self.budget:,} tokens reached ({self.total:,} used, next call ~{est_in + est_out:,})")

    def add(self, kind, tier, tin, tout):
        self.calls[tier] += 1
        self.tin[tier] += tin
        self.tout[tier] += tout
        self.log.append({"kind": kind, "tier": tier, "in": tin, "out": tout})

    def as_dict(self):
        return {"calls": self.calls, "cached": self.cached, "tokens_in": self.tin, "tokens_out": self.tout,
                "total_tokens": self.total, "budget": self.budget, "template_questions": self.template_questions,
                "template_tokens_saved": self.template_questions * analyze.TEMPLATE_SAVED_TOKENS, "per_call": self.log[-200:]}

    def text(self):
        return (f"LLM calls: cheap {self.calls['cheap']} (+{self.cached['cheap']} cached), author {self.calls['author']} "
                f"(+{self.cached['author']} cached); tokens in/out: cheap {self.tin['cheap']:,}/{self.tout['cheap']:,}, "
                f"author {self.tin['author']:,}/{self.tout['author']:,}; template questions {self.template_questions} "
                f"(~{self.template_questions * analyze.TEMPLATE_SAVED_TOKENS:,} tokens saved)")


def _model(tier):
    return "mock" if config.MOCK_LLM else (config.ABACUS_CHEAP_MODEL if tier == "cheap" else config.ABACUS_AUTHOR_MODEL)


def cache_key(kind, tier, *parts):
    raw = json.dumps([kind, PROMPT_VERSION, _model(tier), *parts], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def content_hash(*texts):
    return hashlib.sha256("\x1e".join(map(str, texts)).encode()).hexdigest()


def cached_llm(kind, tier, key_parts, system, user, usage=None, validate=None, max_out=4000, fresh=False, job=None):
    """LLM JSON call through llm_cache (key = content hash of what is sent + prompt version + model), with token
    accounting and the job budget check before every paid call."""
    key = cache_key(kind, tier, *key_parts)
    if not fresh:
        row = db.one("SELECT result FROM llm_cache WHERE key=%s", [key])
        if row:
            if usage:
                usage.cached[tier] += 1
            return row["result"]
    tin = tokens(system) + tokens(user)
    if usage:
        usage.check(tin, max_out)
    out = _llm_json(system, user, model=None if config.MOCK_LLM else _model(tier), max_tokens=max_out)
    rep = dict(llm.LAST_USAGE) if not config.MOCK_LLM else {}
    tin = rep.get("prompt_tokens") or tin
    tout = rep.get("completion_tokens") or tokens(json.dumps(out))
    if usage:
        usage.add(kind, tier, tin, tout)
    if job:
        job.update(message=f"  call {kind} [{tier}] in={tin:,} out={tout:,} tokens")
    if not validate or validate(out):
        db.execute("INSERT INTO llm_cache(key,kind,model,result) VALUES (%s,%s,%s,%s) ON CONFLICT (key) DO UPDATE SET result=EXCLUDED.result",
                   [key, kind, _model(tier), out])
    return out


# ---------- section outline helpers (kept for callers of the v0.2 API) ----------

toc_marks = analyze.toc_marks
font_headings = analyze.font_headings


def detect_sections(doc, pages) -> list[dict]:
    return analyze.split_sections(doc, pages, pages)[0]


# ---------- validation (accepts the compact schema and the long one) ----------

SHORT = {"t": "title", "b": "body", "ch": "callout_heading", "c": "callout", "p": "page", "fig": "figure_page",
         "a": "after_card", "type": "qtype", "q": "prompt", "o": "options", "k": "correct", "ans": "answer",
         "why": "explanation", "sc": "scenario"}


def _expand(d):
    if not isinstance(d, dict):
        return d
    out = {SHORT.get(k, k): v for k, v in d.items()}
    sc = out.get("scenario")
    if isinstance(sc, dict):
        out["scenario"] = {"title": sc.get("title", ""), "facts": sc.get("facts") or sc.get("chips") or [],
                           "situation": sc.get("situation") or sc.get("sit") or ""}
    return out


def _cite_ok(item, n):
    try:
        p = int(item.get("page"))
    except (TypeError, ValueError):
        return False
    item["page"] = p
    return 1 <= p <= n


def normalize_question(q, n):
    """Validate one generated question; return a clean dict or None (dropped)."""
    q = _expand(q)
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
        out.update(options=opts[:6], correct=[c for c in corr if c < 6])
        if t == "scenario":
            sc = q.get("scenario") or {}
            out["scenario"] = {"title": str(sc.get("title") or "").strip()[:60],
                               "facts": [[str(a), str(b)] for a, b in (x for x in (sc.get("facts") or []) if isinstance(x, (list, tuple)) and len(x) == 2) if a and b][:4],
                               "situation": str(sc.get("situation", "")).strip()}
            if not out["scenario"]["situation"]:
                return None
    elif t == "match":
        pairs = [[str(a).strip(), str(b).strip()] for a, b in (x for x in (q.get("pairs") or []) if isinstance(x, (list, tuple)) and len(x) == 2)
                 if str(a).strip() and str(b).strip()]
        if len(pairs) < 2:
            return None
        out["pairs"] = pairs[:6]
    else:
        return None
    return out


def normalize_card(c, n):
    c = _expand(c)
    if not isinstance(c, dict) or not _cite_ok(c, n) or not str(c.get("body", "")).strip():
        return None
    fp = c.get("figure_page")
    return {"title": str(c.get("title", "")).strip() or "Overview", "body": c["body"].strip(), "page": c["page"],
            "section": str(c.get("section", "")).strip(), "callout": str(c.get("callout") or "").strip(),
            "callout_heading": str(c.get("callout_heading") or "").strip().upper()[:40],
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
    storage.publish(path)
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

def _insert_step(lesson_id, pos, typ, data, page, section, figure_id=None, origin="llm"):
    db.execute("INSERT INTO steps(lesson_id,position,type,qtype,data,source_page,source_section,figure_id,origin) "
               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
               [lesson_id, pos, typ, data.get("qtype"), data, page, section, figure_id, origin])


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


def _template_mix(qs, limit):
    """Pick a varied set of template questions (single, tf, match/multi first)."""
    order = {"single": 0, "match": 1, "multi": 2, "tf": 3}
    seen, out = set(), []
    for q in sorted(qs, key=lambda q: (order.get(q["qtype"], 9), q["page"])):
        if len(out) >= limit:
            break
        if q["qtype"] in ("single", "tf") and q["fact_keys"][0] in seen:
            continue
        seen.update(q["fact_keys"][:1])
        out.append(q)
    return out


def review_question(q):
    """The last card re-asks an earlier key question with the options shuffled."""
    r = json.loads(json.dumps(q))
    r["review"] = True
    if r.get("options") and r["qtype"] in ("single", "scenario", "multi"):
        opts = r["options"]
        perm = sorted(range(len(opts)), key=lambda i: hashlib.md5(f"{i}{opts[i]}".encode()).hexdigest())
        if perm == list(range(len(opts))):
            perm = perm[1:] + perm[:1]
        r["options"] = [opts[i] for i in perm]
        r["correct"] = sorted(perm.index(c) for c in q["correct"])
    elif r["qtype"] == "match":
        r["pairs"] = r["pairs"][::-1]
    return r


def assemble_lesson(cards, qs, tqs, tcard, cap):
    """Type-rating rhythm: info card -> 2-4 questions (LLM scenarios), then the template numbers card with its
    questions, then a review of an earlier key question. Returns [(type, data, page, section, origin, figure_page)]."""
    tail = ([tcard] if tcard else []) + tqs
    room = max(len(cards), cap - len(tail) - 1)
    seq, used = [], 0
    for ci, c in enumerate(cards):
        seq.append(("card", c, "llm"))
        used += 1
        mine = [q for q in qs if q["after"] == ci or (ci == len(cards) - 1 and q["after"] >= len(cards))][:4]
        for q in mine:
            if used + (len(cards) - ci - 1) < room:
                seq.append(("question", q, "llm"))
                used += 1
    if tcard:
        seq.append(("card", tcard, "template"))
    seq += [("question", q, "template") for q in tqs]
    key = next((d for t, d, _ in seq if t == "question" and d["qtype"] == "scenario"), None) or \
        next((d for t, d, _ in seq if t == "question" and d["qtype"] in ("single", "multi", "match")), None)
    if key and len([1 for t, _, _ in seq if t == "question"]) >= 2:
        seq.append(("question", review_question(key), "review"))
    return seq[:max(cap, len(cards))]


def write_lesson(doc, document_id, lesson_id, n, gen, allowed_figures=(), default_section="", lesson_facts=(), aircraft=""):
    """Validate the LLM output, merge template cards/questions, store the steps. Returns (tests, figs, count, tq_used).

    No page images by default: a figure is attached only when the model points a card at one of the lesson's real
    figure pages (schematics), at most one per lesson."""
    gen = gen if isinstance(gen, dict) else {}
    cards = [c for c in (normalize_card(c, n) for c in gen.get("cards", [])) if c][:6]
    qs = []
    for q in gen.get("qs", gen.get("questions", [])):
        nq = normalize_question(q, n)
        if nq:
            a = _expand(q).get("after_card")
            nq["after"] = a if isinstance(a, int) else len(cards) - 1
            qs.append(nq)
    tests = [t for t in (normalize_question(q, n) for q in gen.get("tq", gen.get("test_questions", []))) if t]
    allowed, used = set(allowed_figures), False
    for c in cards:
        if c["figure_page"] and (used or c["figure_page"] not in allowed):
            c["figure_page"] = None
        elif c["figure_page"]:
            used = True
    lesson_facts = list(lesson_facts)
    tqs = _template_mix(factlib.template_questions(lesson_facts, aircraft), 3 if cards else 6) if lesson_facts else []
    tcard = factlib.info_card(lesson_facts) if len(lesson_facts) >= 2 or (lesson_facts and not cards) else None
    seq = assemble_lesson(cards, qs, tqs, tcard, config.MAX_CARDS_PER_LESSON)
    db.execute("DELETE FROM steps WHERE lesson_id=%s", [lesson_id])
    figs = []
    for pos, (typ, d, origin) in enumerate(seq):
        sec = d.get("section") or default_section
        if typ == "card":
            fid = extract_figure(doc, document_id, d["figure_page"]) if d.get("figure_page") and doc is not None else None
            if fid:
                figs.append(fid)
            data = {"title": d["title"], "body": d["body"]}
            if d.get("callout"):
                data["callout"] = d["callout"]
                data["callout_heading"] = d.get("callout_heading") or ""
            _insert_step(lesson_id, pos, "card", data, d["page"], sec, fid, origin)
        else:
            data = {k: v for k, v in d.items() if k not in ("page", "section", "after", "topic", "origin")}
            _insert_step(lesson_id, pos, "question", data, d["page"], sec, None, origin)
    tests += [q for q in factlib.template_questions(lesson_facts, aircraft) if q["qtype"] in ("single", "match")][:2]
    return tests, figs, len(seq), len(tqs)


def add_hotspot_questions(course_id, job=None):
    """'Find it on the schematic' questions for figures used in the course. Labels come from the PDF text layer;
    a vision model is only called when ENABLE_VISION_HOTSPOTS is on (it sends the image = extra cost)."""
    rows = db.query("""SELECT DISTINCT s.figure_id, s.lesson_id FROM steps s JOIN lessons l ON l.id=s.lesson_id
                       JOIN units u ON u.id=l.unit_id WHERE u.course_id=%s AND s.figure_id IS NOT NULL""", [course_id])
    if not rows:
        return
    course = db.one("SELECT document_id FROM courses WHERE id=%s", [course_id])
    doc = fitz.open(storage.ensure_local(db.one("SELECT path FROM documents WHERE id=%s", [course["document_id"]])["path"]))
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
            _insert_step(r["lesson_id"], pos, "question", q, fig["page"], "Figure", fig["id"], "template")


# ---------- jobs ----------

def _doc_and_analysis(d, job=None):
    """Return (analysis, pages) for a document, running the local conversion/analysis once and caching it."""
    if d.get("sha256"):
        cached = analyze.load_pages(d["sha256"])
        if cached and cached["analysis"].get("version") == analyze.ANALYSIS_VERSION:
            return cached["analysis"], cached["pages"]
    path = storage.ensure_local(d["path"])
    conv = "Docling" if analyze.convert.docling_available() else "PyMuPDF (+ local OCR for pages without text)"
    if job:
        job.update(2, f"Converting the PDF to Markdown with {conv} - runs once per file; slow is normal")
    last = [0]

    def progress(done, total, converter):
        if job and (done - last[0] >= 10 or done >= total):
            last[0] = done
            job.update(2 + int(85 * done / max(1, total)), f"Converting ({converter}): page {done}/{total}")
    analysis, pages = analyze.analyze(path, None, progress if job else None)
    db.execute("UPDATE documents SET sha256=%s, analysis=%s, page_count=%s WHERE id=%s",
               [analysis["sha256"], analysis, analysis["page_count"], d["id"]])
    return analysis, pages


def estimate_for(analysis, selection, outline=None):
    lessons = None
    if outline:
        lessons = sum(1 for u in outline.get("units", []) for l in u["lessons"] if not l.get("template_only"))
    return analyze.estimate(analysis, selection or {}, 0, lessons)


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
            db.execute("UPDATE aircraft_requests SET status='in_review', course_id=%s, admin_flag='Choose sections and build the outline', "
                       "updated_at=now() WHERE id=%s", [course_id, payload["request_id"]])
    job.update(100, f"Converted with {analysis['converter']} in {analysis.get('convert_seconds')}s: {analysis['page_count']} pages "
                    f"({c['content']} content, {c['blank']} blank, {c['boilerplate']} boilerplate, {c['duplicate']} duplicate; "
                    f"{analysis.get('tables', 0)} tables; OCR on {analysis['ocr_pages']}); split by {analysis['split_method']} "
                    f"into {len(analysis['sections'])} sections; {len(analysis.get('facts') or [])} numeric facts. "
                    f"Default selection: {est['selected_pages']} pages, ~{est['total_tokens']:,} tokens. "
                    + ("Generation queued." if payload.get("auto_generate") else "Waiting for the admin to choose sections."))


def _chunk_text(pages, chunk, limit=None):
    text = "\n\n".join(f"[PAGE {p}]\n{pages[p - 1].strip()}" for p in chunk["pages"])
    return text[:limit] if limit else text


def _headings(md, k=4):
    hs = [re.sub(r"^#+\s*", "", l).strip() for l in md.splitlines() if l.startswith("#")]
    return "; ".join(dict.fromkeys(h[:40] for h in hs if analyze._heading_ok(h)))[:160] if hs else ""


def chunk_topic(ch, sec_topic):
    t = sec_topic.get(ch["section"], "other")
    if t in ("general", "other"):
        for s in ch.get("sections", [])[1:]:
            if sec_topic.get(s, "other") not in ("general", "other"):
                return sec_topic[s]
    return t


def _digest_line(ch, pages, facts):
    keys = ",".join(f["key"] for f in facts if f["page"] in ch["pages"])[:80]
    return (f"{ch['id']} | p{ch['pages'][0]}-{ch['pages'][-1]} | {' + '.join(ch.get('sections', [ch['section']]))[:70]} | "
            f"{ch['topic']} | {_headings(_chunk_text(pages, ch))} | {keys}")


def fallback_outline(chunks, max_lessons, klass=None):
    """Deterministic outline (planner failure / mock): chunks grouped by topic into the type-rating units."""
    by_unit = {}
    for ch in chunks:
        ui = TOPIC_UNIT.get(ch.get("topic"), 0)
        ok = UNITS[ui][4]
        if ok and not ok(klass or {}):
            ui = 0
        by_unit.setdefault(ui, []).append(ch)
    per = min(2, max(1, -(-len(chunks) // max(1, max_lessons))))
    units = []
    for ui in sorted(by_unit, key=lambda i: (UNITS[i][0], i)):
        chs = by_unit[ui]
        lessons = []
        for i in range(0, len(chs), per):
            sec = re.sub(r"^(section|chapter)\s+\d+\s*:\s*", "", chs[i]["section"], flags=re.I).strip()
            title = sec if analyze._heading_ok(sec) and sec.lower() not in {l["t"].lower() for l in lessons} else f"{unit_title(ui, klass)} {len(lessons) + 1}"
            lessons.append({"t": title[:60], "c": [c["id"] for c in chs[i:i + per]]})
        units.append({"phase": STAGES[UNITS[ui][0]][0], "unit": unit_title(ui, klass), "lessons": lessons})
    return cap_outline({"units": units}, max_lessons, {c["id"] for c in chunks}, klass)


def cap_outline(plan, max_lessons, valid_ids=None, klass=None):
    """Clean the planner output: known phases/units in course order, each chunk once, lesson cap."""
    unit_idx = {}
    for i, u in enumerate(UNITS):
        unit_idx[u[1].lower()] = i
        unit_idx[unit_title(i, klass).lower()] = i
    total, used, merged = 0, set(), {}
    for u in plan.get("units") or []:
        if not isinstance(u, dict):
            continue
        ui = unit_idx.get(str(u.get("unit", "")).strip().lower())
        if ui is None:
            ui = next((i for i, x in enumerate(UNITS) if str(u.get("unit", "")).lower()[:6] in x[1].lower()), 0)
        for l in u.get("lessons") or []:
            if not isinstance(l, dict) or total >= max_lessons:
                continue
            ids = [c for c in (l.get("c") or l.get("chunks") or []) if isinstance(c, str) and (valid_ids is None or c in valid_ids) and c not in used][:2]
            if ids:
                used.update(ids)
                merged.setdefault(ui, []).append({"t": str(l.get("t") or l.get("title") or "Lesson")[:80], "c": ids})
                total += 1
    units = [{"phase": STAGES[UNITS[ui][0]][0], "unit": unit_title(ui, klass), "category": UNITS[ui][2], "lessons": merged[ui]}
             for ui in sorted(merged, key=lambda i: (UNITS[i][0], i))]
    return {**{k: v for k, v in plan.items() if k != "units"}, "units": units}


fallback_plan_chunks = fallback_outline  # v0.2 name


def _cap_plan(plan, max_lessons, valid_ids=None):  # v0.2 helper kept for tests/back-compat
    total, out, used = 0, [], set()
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


def _lesson_source(pages, chunks, cap_chars):
    """The lesson's own Markdown, capped per call (each chunk gets an equal share)."""
    share = max(800, cap_chars // max(1, len(chunks)))
    return "\n\n".join(_chunk_text(pages, ch, share) for ch in chunks)[:cap_chars]


def _fact_line(f):
    return f"- (p{f['page']}) {f['label']}: {f['value']}"


def _aircraft(c):
    return " ".join(x for x in (c["make"], c["model"], c["variant"]) if x)


def run_plan_course(job: Job, payload):
    """Stage 1: outline only (one strong-model call, cached). Creates units + pending lessons for the admin to pick."""
    d = db.one("SELECT * FROM documents WHERE id=%s", [payload["document_id"]])
    course_id = payload["course_id"]
    c = db.one("SELECT * FROM courses WHERE id=%s", [course_id])
    analysis, pages = _doc_and_analysis(d, job)
    selection = payload.get("selection") or c.get("selection") or {}
    segs, truncated = analyze.selected_segments(analysis, selection)
    chunks = analyze.make_chunks(analysis, segs)
    if not chunks:
        db.execute("UPDATE courses SET gen_state='awaiting_selection' WHERE id=%s", [course_id])
        raise ValueError("The selection contains no content pages")
    sec_topic = {s["title"]: s["topic"] for s in analysis["sections"]}
    for ch in chunks:
        ch["topic"] = chunk_topic(ch, sec_topic)
    klass = analysis.get("aircraft_class") or {}
    facts = analyze.selected_facts(analysis, segs)
    sel_pages = sum(len(p) for _, p in segs)
    max_lessons = analyze.lesson_budget(sel_pages)
    db.execute("UPDATE courses SET gen_state='planning', selection=%s, status='draft' WHERE id=%s", [selection, course_id])
    job.update(10, f"{sel_pages} content pages in {len(chunks)} chunks; class: {class_line(klass)}; {len(facts)} facts"
                   + (f"; {truncated} pages over MAX_PAGES_PER_JOB={config.MAX_PAGES_PER_JOB} skipped" if truncated else ""))
    usage = Usage(payload.get("budget_tokens"))
    aircraft = _aircraft(c)
    digest = "\n".join(_digest_line(ch, pages, facts) for ch in chunks)
    system = PLAN_SYSTEM.format(catalog=catalog(klass), lessons=max_lessons)
    user = f"Aircraft: {aircraft} ({class_line(klass)})\nDIGEST:\n{digest}"
    ids = {ch["id"] for ch in chunks}
    try:
        plan = cached_llm("plan", "author", [content_hash(system, user)], system, user, usage, max_out=1500, job=job)
        plan = cap_outline(plan if isinstance(plan, dict) else {}, max_lessons, ids, klass)
    except BudgetExceeded:
        raise
    except Exception as e:
        job.update(message=f"Planner failed: {e}")
        plan = {}
    if not plan.get("units"):
        job.update(message="Planner returned no lessons; using the topic-based type-rating outline")
        plan = {**plan, **fallback_outline(chunks, max_lessons, klass)}
    # facts not covered by any lesson's pages -> a template-only "numbers to know" lesson (0 tokens)
    by_id = {ch["id"]: ch for ch in chunks}
    covered = {p for u in plan["units"] for l in u["lessons"] for cid in l["c"] for p in by_id[cid]["pages"]}
    left = [f for f in facts if f["page"] not in covered]
    if len(left) >= 2:
        lim = next((u for u in plan["units"] if u["unit"] == "Limitations"), None)
        if not lim:
            lim = {"phase": STAGES[4][0], "unit": "Limitations", "category": "LIMITATIONS", "lessons": []}
            plan["units"].append(lim)
            plan["units"].sort(key=lambda u: (next(s for s, x in enumerate(STAGES) if x[0] == u["phase"]),
                                              next((i for i, x in enumerate(UNITS) if x[1] == u["unit"]), 99)))
        lim["lessons"].append({"t": "Numbers to know", "c": [], "template_only": True, "facts": [f["key"] for f in left]})
    if plan.get("code"):
        db.execute("UPDATE courses SET short_code=%s WHERE id=%s AND short_code=''", [str(plan["code"])[:12], course_id])

    db.execute("DELETE FROM units WHERE course_id=%s", [course_id])
    per_lesson = analyze.LESSON_PROMPT_TOKENS + analyze.LESSON_FACT_TOKENS + analyze.LESSON_OUT_TOKENS
    for ui, u in enumerate(plan["units"]):
        unit = db.one("INSERT INTO units(course_id,position,title,category,description,group_title) "
                      "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                      [course_id, ui, u["unit"][:120], (u.get("category") or "")[:30].upper(),
                       f"{u['unit']} as described in the POH.", u["phase"]])
        for li, l in enumerate(u["lessons"]):
            lp = sorted({p for cid in l["c"] for p in by_id[cid]["pages"]}) or sorted(
                {f["page"] for f in facts if f["key"] in l.get("facts", [])}) or [1]
            src_tokens = min(config.MAX_CALL_INPUT_TOKENS, sum(by_id[cid]["chars"] for cid in l["c"]) // 4)
            est = 0 if l.get("template_only") else per_lesson + src_tokens
            source = {"chunks": [by_id[cid] for cid in l["c"]], "est_tokens": est, "template_only": bool(l.get("template_only")),
                      "fact_keys": l.get("facts") or [f["key"] for f in facts if f["page"] in lp]}
            les = db.one("INSERT INTO lessons(unit_id,position,title,kind,page_start,page_end,gen_state,source) "
                         "VALUES (%s,%s,%s,'lesson',%s,%s,'pending',%s) RETURNING id",
                         [unit["id"], li, l["t"], lp[0], lp[-1], source])
            l["id"] = les["id"]
            l["est_tokens"] = est
    outline = {"code": plan.get("code", ""), "units": plan["units"], "class": klass, "class_line": class_line(klass),
               "facts": len(facts), "usage": usage.as_dict(),
               "estimate": {"lessons": sum(len(u["lessons"]) for u in plan["units"]),
                            "tokens": sum(l["est_tokens"] for u in plan["units"] for l in u["lessons"]),
                            "template_questions": len(factlib.template_questions(facts)),
                            "budget_tokens": config.JOB_BUDGET_TOKENS}}
    db.execute("UPDATE courses SET outline=%s, gen_state='outline_ready' WHERE id=%s", [outline, course_id])
    db.execute("UPDATE jobs SET usage=%s WHERE id=%s", [usage.as_dict(), job.id])
    if payload.get("request_id"):
        db.execute("UPDATE aircraft_requests SET status='in_review', course_id=%s, admin_flag='Pick lessons to generate', "
                   "updated_at=now() WHERE id=%s", [course_id, payload["request_id"]])
    job.update(100, f"Outline ready: {outline['estimate']['lessons']} lessons in {len(plan['units'])} units, "
                    f"~{outline['estimate']['tokens']:,} tokens to generate all. {usage.text()}")
    return outline


def generate_one(doc, d, analysis, pages, lesson, course, usage, job=None, fresh=False):
    """Stage 2 for one lesson: its own Markdown + its facts -> cheap model (cached by content hash) -> steps."""
    n = analysis["page_count"]
    src = lesson.get("source") or {}
    chunks = src.get("chunks") or []
    all_facts = analysis.get("facts") or []
    keys = set(src.get("fact_keys") or [])
    lesson_facts = [f for f in all_facts if f["key"] in keys]
    aircraft = _aircraft(course)
    default_section = chunks[0]["section"] if chunks else (lesson_facts[0]["section"] if lesson_facts else "")
    gen = {}
    fig_pages = []
    if chunks and not src.get("template_only"):
        lesson_pages = sorted({p for ch in chunks for p in ch["pages"]})
        cap = config.MAX_CALL_INPUT_TOKENS * 4
        source = _lesson_source(pages, chunks, cap)
        fig_pages = [p for p in lesson_pages if re.search(r"(?i)\b(figure \d+-\d+|schematic)\b", pages[p - 1])
                     and doc is not None and has_figure(doc[p - 1])][:3]
        user = (f"Aircraft: {aircraft} ({course.get('short_code') or ''}); {class_line(analysis.get('aircraft_class'))}\n"
                f"Unit: {lesson['unit_title']} | Lesson: {lesson['title']}\nFACTS:\n"
                + ("\n".join(_fact_line(f) for f in lesson_facts) or "(none)")
                + f"\nFIGURE PAGES: {', '.join(map(str, fig_pages)) or 'none'}\nSOURCE:\n{source}")
        key = [content_hash(LESSON_SYSTEM, user)]
        gen = cached_llm("lesson", "cheap", key, LESSON_SYSTEM, user, usage,
                         validate=lambda o: isinstance(o, dict) and o.get("cards"), max_out=config.LESSON_MAX_OUTPUT_TOKENS,
                         fresh=fresh, job=job)
        if config.REVIEW_PASS and isinstance(gen, dict) and gen.get("qs"):
            rv = cached_llm("review", "author", key, REVIEW_SYSTEM,
                            f"SOURCE:\n{source}\n\nITEMS:\n" + json.dumps(gen["qs"]), usage, max_out=200, job=job)
            drop = {i for i in (rv or {}).get("drop", []) if isinstance(i, int)}
            gen = {**gen, "qs": [q for i, q in enumerate(gen["qs"]) if i not in drop]}
    tests, _, count, tq = write_lesson(doc, d["id"], lesson["id"], n, gen, fig_pages, default_section, lesson_facts, aircraft)
    usage.template_questions += tq
    state = "generated" if count else "empty"
    db.execute("UPDATE lessons SET gen_state=%s WHERE id=%s", [state, lesson["id"]])
    return tests, count


def _rebuild_unit_tests(course_id, tests_by_unit):
    for unit_id, tests in tests_by_unit.items():
        test = db.one("SELECT id FROM lessons WHERE unit_id=%s AND kind='unit_test'", [unit_id])
        if not test:
            test = db.one("INSERT INTO lessons(unit_id,position,title,kind,gen_state) VALUES (%s,999,'Unit test','unit_test','generated') "
                          "RETURNING id", [unit_id])
        start = db.one("SELECT COALESCE(MAX(position)+1,0) AS p FROM steps WHERE lesson_id=%s", [test["id"]])["p"]
        for i, q in enumerate(tests[:max(0, 12 - start)]):
            data = {k: v for k, v in q.items() if k not in ("page", "section", "topic", "origin")}
            _insert_step(test["id"], start + i, "question", data, q["page"], q["section"], None, q.get("origin", "llm"))


def run_generate_lessons(job: Job, payload):
    """Stage 2: generate the lessons the admin picked (all pending ones if none given). Stops cleanly at the job budget:
    the course goes to 'paused' and Resume continues with the remaining lessons (finished ones are never re-paid)."""
    course_id = payload["course_id"]
    c = db.one("SELECT * FROM courses WHERE id=%s", [course_id])
    d = db.one("SELECT * FROM documents WHERE id=%s", [c["document_id"]])
    analysis, pages = _doc_and_analysis(d, job)
    want = payload.get("lesson_ids")
    rows = db.query("""SELECT l.*, u.title AS unit_title, u.id AS unit_id FROM lessons l JOIN units u ON u.id=l.unit_id
                       WHERE u.course_id=%s AND l.kind='lesson' AND l.gen_state IN ('pending','failed','paused')
                       ORDER BY u.position, l.position""", [course_id])
    if want is not None:
        rows = [r for r in rows if r["id"] in set(want)]
    usage = Usage(payload.get("budget_tokens"))
    db.execute("UPDATE courses SET gen_state='generating' WHERE id=%s", [course_id])
    doc = fitz.open(storage.ensure_local(d["path"]))
    tests_by_unit = {}
    for k, l in enumerate(rows):
        job.update(5 + int(85 * k / max(1, len(rows))), f"Writing lesson {k + 1}/{len(rows)}: {l['title']} "
                                                         f"({usage.total:,} tokens used)")
        try:
            tests, _ = generate_one(doc, d, analysis, pages, l, c, usage, job)
            tests_by_unit.setdefault(l["unit_id"], []).extend(tests)
        except BudgetExceeded as e:
            rest = [r["id"] for r in rows[k:]]
            db.execute("UPDATE lessons SET gen_state='paused' WHERE id = ANY(%s)", [rest])
            _rebuild_unit_tests(course_id, tests_by_unit)
            db.execute("UPDATE courses SET gen_state='paused' WHERE id=%s", [course_id])
            db.execute("UPDATE jobs SET usage=%s WHERE id=%s", [usage.as_dict(), job.id])
            job.update(100, f"Paused: {e}. {k} of {len(rows)} lessons done, {len(rest)} waiting - press Resume "
                            f"(raise JOB_BUDGET_TOKENS or the budget field to continue). {usage.text()}")
            return
        except Exception as e:
            job.update(message=f"Lesson '{l['title']}' failed: {e}")
            db.execute("UPDATE lessons SET gen_state='failed' WHERE id=%s", [l["id"]])
            if isinstance(e, llm.LLMError) and ("not configured" in str(e) or "credit" in str(e).lower() or "429" in str(e)):
                db.execute("UPDATE courses SET gen_state='paused' WHERE id=%s", [course_id])
                raise
    _rebuild_unit_tests(course_id, tests_by_unit)
    job.update(92, "Adding 'find it on the schematic' items")
    add_hotspot_questions(course_id, job)
    pending = db.one("""SELECT count(*) AS n FROM lessons l JOIN units u ON u.id=l.unit_id WHERE u.course_id=%s
                        AND l.kind='lesson' AND l.gen_state<>'generated'""", [course_id])["n"]
    db.execute("UPDATE courses SET gen_state=%s WHERE id=%s", ["generated" if not pending else "partial", course_id])
    db.execute("UPDATE jobs SET usage=%s WHERE id=%s", [usage.as_dict(), job.id])
    if payload.get("request_id"):
        db.execute("UPDATE aircraft_requests SET status='in_review', course_id=%s, admin_flag=NULL, updated_at=now() WHERE id=%s",
                   [course_id, payload["request_id"]])
    job.update(100, f"{len(rows)} lessons written ({pending} lessons not generated yet). {usage.text()}")


def run_process_document(job: Job, payload):
    """Back-compat / auto-generate: stage 1 then stage 2 for every lesson."""
    run_plan_course(job, payload)
    run_generate_lessons(job, {"course_id": payload["course_id"], "request_id": payload.get("request_id"),
                               "budget_tokens": payload.get("budget_tokens")})


def run_regenerate_lesson(job: Job, payload):
    l = db.one("""SELECT l.*, u.course_id, u.title AS unit_title, c.document_id FROM lessons l
                  JOIN units u ON u.id=l.unit_id JOIN courses c ON c.id=u.course_id WHERE l.id=%s""", [payload["lesson_id"]])
    c = db.one("SELECT * FROM courses WHERE id=%s", [l["course_id"]])
    d = db.one("SELECT * FROM documents WHERE id=%s", [l["document_id"]])
    analysis, pages = _doc_and_analysis(d, job)
    n = len(pages)
    a, b = int(payload.get("page_start") or l["page_start"] or 1), int(payload.get("page_end") or l["page_end"] or 1)
    a, b = max(1, min(a, n)), max(1, min(b, n))
    flags = analysis["flags"]
    lp = [p for p in range(a, b + 1) if flags[p - 1] == "c"] or list(range(a, b + 1))
    section = next((s["title"] for s in reversed(analysis["sections"]) if s["page_start"] <= a), "")
    src = dict(l.get("source") or {})
    src["chunks"] = [{"id": "r1", "section": section, "sections": [section], "pages": lp, "chars": sum(len(pages[p - 1]) for p in lp)}]
    src["template_only"] = False
    src["fact_keys"] = [f["key"] for f in analysis.get("facts") or [] if f["page"] in lp] or src.get("fact_keys") or []
    db.execute("UPDATE lessons SET page_start=%s, page_end=%s, source=%s, title=regexp_replace(title,' \\[(FAILED|EMPTY)[^]]*\\]','') "
               "WHERE id=%s", [a, b, src, l["id"]])
    l["source"] = src
    job.update(20, f"Regenerating '{l['title']}' from pages {a}-{b}")
    usage = Usage(payload.get("budget_tokens"))
    generate_one(fitz.open(storage.ensure_local(d["path"])), d, analysis, pages, l, c, usage, job, fresh=True)
    add_hotspot_questions(l["course_id"], job)
    job.update(100, f"Lesson regenerated. {usage.text()}")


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


HANDLERS = {"analyze_document": run_analyze_document, "process_document": run_process_document, "regenerate_lesson": run_regenerate_lesson, "find_manual": run_find_manual,
            "plan_course": run_plan_course, "generate_lessons": run_generate_lessons}
