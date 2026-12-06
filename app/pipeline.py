"""Manual -> draft course pipeline.

extract text per page (OCR fallback) -> detect sections -> LLM plans units/lessons
-> LLM writes cards + quizzes per lesson (strictly from source text, with page citations)
-> validate & drop uncited items -> extract real figures -> vision LLM proposes hotspots
-> "find it on the schematic" questions from hotspots -> draft course for admin review.
"""
import json
import os
import re
import urllib.parse
import uuid

import fitz

from . import config, db, llm, mock_llm

SKELETON = [
    "General / aircraft overview & dimensions", "Limitations", "Emergency procedures (incl. memory items)",
    "Normal procedures (preflight/walkaround through shutdown)", "Performance", "Weight & balance / loading",
    "Systems: airframe, flight controls, powerplant, propeller, fuel, electrical, hydraulics, landing gear & brakes, "
    "ice & rain protection, environmental/pressurization, oxygen, avionics & instruments, lighting, fire protection "
    "(only those present in the manual; may be split into several units)",
    "Handling, servicing & maintenance",
]

PLAN_SYSTEM = """You design training courses from an aircraft PIM/POH. You only see the manual's outline.
Rules:
- Build units in THIS order (omit any topic the manual does not cover, split large ones, keep names short):
{skeleton}
- Each unit has 2-8 lessons. Every lesson covers a contiguous page range that exists in the outline.
- Cover every important topic of the manual. Do not add topics that are not in the manual.
- "category" is a short uppercase label for the unit (e.g. GENERAL, LIMITATIONS, ELECTRICAL).
- Each outline line is "pages: heading :: text snippet". If headings are generic, infer the topic from the snippet.
- The document may be a partial manual or an FAA handbook chapter; still plan units for the topics it does contain.
  Never return an empty unit list when the document has content.
Return ONLY JSON:
{{"short_code":"short aircraft code as used in the manual","units":[{{"title":"","category":"","description":"one sentence",
"lessons":[{{"title":"","page_start":1,"page_end":3}}]}}]}}"""

LESSON_SYSTEM = """You write a lesson for pilots learning an aircraft, using ONLY the SOURCE TEXT provided
(pages are marked [PAGE n]). Strict rules:
- Use only facts stated in the source text. Never use outside knowledge. If something is not in the source, leave it out.
- Every card and every question must cite the page number ("page") where its facts appear and the section heading ("section").
- Keep numbers, limits, units and wording exactly as in the source.
- Cards: 3-8 concise read-through cards. "body" uses light markdown: **bold**, "- " bullet lists, "1. " numbered lists,
  and "> " lines for an important callout (cautions/warnings from the manual). Set "figure_page" to the page of a figure
  in the source that the card discusses, otherwise null.
- Questions: after every 2-3 cards add 1-2 questions ("after_card" = 0-based index of the card they follow).
  Types: "tf" (statement; "answer": true/false), "single" (options + one correct index), "multi" (select all that apply,
  3-6 options, list of correct indexes), "scenario" (realistic situation: "scenario":{{"facts":[["Phase","Preflight"],...],
  "situation":"..."}}, "prompt" like "What do you do?", options + one correct index), "match" ("pairs":[["left","right"],...], 3-5 pairs).
  Wrong options must be plausible but clearly wrong according to the source.
- Every question has an "explanation" stating why the correct answer is correct, citing the source fact.
- Also write 2-3 harder "test_questions" (same format, no after_card) for the end-of-unit test.
Return ONLY JSON:
{{"cards":[{{"title":"","body":"","page":1,"section":"","figure_page":null}}],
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


def _llm_json(system, user):
    if config.MOCK_LLM:
        return mock_llm.respond(system, user)
    return llm.chat_json(system, user)


# ---------- extraction ----------

def extract_pages(doc) -> list[str]:
    pages = []
    for page in doc:
        text = page.get_text()
        if len(text.strip()) < 40:  # scanned page -> OCR fallback
            try:  # needs tesseract (installed in the Docker image)
                text = page.get_text(textpage=page.get_textpage_ocr(full=True, dpi=200)) or text
            except Exception:
                pass
        pages.append(text)
    return pages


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


def outline_text(sections, pages, limit=600) -> str:
    """Outline lines with a short text snippet so the planner knows what each range covers."""
    rows = []
    for s in sections[:limit]:
        snippet = re.sub(r"\s+", " ", pages[s["page_start"] - 1])[:160]
        rows.append(f"p{s['page_start']}-{s['page_end']}: {s['title']}  ::  {snippet}")
    return "\n".join(rows)


def fallback_plan(sections, n) -> dict:
    """Deterministic plan used only if the LLM returns no usable units: one unit, lessons by section."""
    lessons, seen = [], set()
    for s in sections:
        key = (s["page_start"], s["page_end"])
        if key not in seen:
            seen.add(key)
            lessons.append({"title": s["title"][:80], "page_start": s["page_start"], "page_end": s["page_end"]})
    return {"units": [{"title": "Manual overview", "category": "GENERAL", "description": "Generated from the manual sections.",
                       "lessons": lessons[:8] or [{"title": "Overview", "page_start": 1, "page_end": min(n, 3)}]}]}


def section_for(sections, page) -> str:
    best = ""
    for s in sections:
        if s["page_start"] <= page:
            best = s["title"]
    return best


def source_text(pages, a, b) -> str:
    parts = [f"[PAGE {p}]\n{pages[p - 1].strip()}" for p in range(a, b + 1)]
    return "\n\n".join(parts)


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
            "section": str(c.get("section", "")).strip(),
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
    return {"qtype": "hotspot", "prompt": f"Find it on the figure: tap the {label}.", "correct": [i],
            "explanation": f"The {label} is marked on this figure from page {fig['page']} of the manual."}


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


def attach_figure_pages(doc, cards, page_range=None, limit=2):
    """The model often leaves figure_page empty. If the lesson's pages hold real figures,
    attach each one to the card citing that page (or the nearest card), up to `limit` per lesson."""
    if not cards or any(c["figure_page"] for c in cards):
        return
    a, b = page_range or (min(c["page"] for c in cards), max(c["page"] for c in cards))
    figs = [p for p in range(a, b + 1) if p <= doc.page_count and has_figure(doc[p - 1])]
    used = set()
    for p in figs:
        if len(used) >= limit:
            break
        best = min((i for i in range(len(cards)) if i not in used), key=lambda i: abs(cards[i]["page"] - p), default=None)
        if best is None:
            break
        cards[best]["figure_page"] = p
        used.add(best)


def write_lesson(doc, document_id, lesson_id, pages, sections, gen, page_range=None):
    """Store generated cards/questions for a lesson; returns validated test questions."""
    n = len(pages)
    cards = [c for c in (normalize_card(c, n) for c in gen.get("cards", [])) if c]
    qs = []
    for q in gen.get("questions", []):
        nq = normalize_question(q, n)
        if nq:
            nq["after"] = q.get("after_card") if isinstance(q.get("after_card"), int) else len(cards) - 1
            qs.append(nq)
    tests = [t for t in (normalize_question(q, n) for q in gen.get("test_questions", [])) if t]
    attach_figure_pages(doc, cards, page_range)
    db.execute("DELETE FROM steps WHERE lesson_id=%s", [lesson_id])
    pos = 0
    figs = []
    for ci, c in enumerate(cards):
        fid = extract_figure(doc, document_id, c["figure_page"]) if c["figure_page"] else None
        if fid:
            figs.append(fid)
        sec = c["section"] or section_for(sections, c["page"])
        _insert_step(lesson_id, pos, "card", {"title": c["title"], "body": c["body"]}, c["page"], sec, fid)
        pos += 1
        for q in [q for q in qs if q["after"] == ci or (ci == len(cards) - 1 and q["after"] >= len(cards))]:
            _insert_step(lesson_id, pos, "question", _question_data({k: v for k, v in q.items() if k != "after"}),
                         q["page"], q["section"] or section_for(sections, q["page"]))
            pos += 1
    return tests, figs, pos


def add_hotspot_questions(course_id, job=None):
    """Propose hotspots for figures used in the course and add 'find it' questions."""
    rows = db.query("""SELECT DISTINCT s.figure_id, s.lesson_id FROM steps s JOIN lessons l ON l.id=s.lesson_id
                       JOIN units u ON u.id=l.unit_id WHERE u.course_id=%s AND s.figure_id IS NOT NULL""", [course_id])
    course = db.one("SELECT document_id FROM courses WHERE id=%s", [course_id])
    doc = fitz.open(db.one("SELECT path FROM documents WHERE id=%s", [course["document_id"]])["path"])
    for k, r in enumerate(rows[: config.MAX_HOTSPOT_FIGURES]):
        fig = db.one("SELECT * FROM figures WHERE id=%s", [r["figure_id"]])
        if not fig["hotspots"]:
            try:
                fig["hotspots"] = propose_hotspots(fig["id"], doc[fig["page"] - 1].get_text(),
                                                   doc[fig["page"] - 1])
            except Exception as e:
                if job:
                    job.update(message=f"Hotspots failed for figure {fig['id']}: {e}")
                continue
        q = hotspot_question(fig)
        if q and not db.one("SELECT 1 FROM steps WHERE lesson_id=%s AND qtype='hotspot' AND figure_id=%s", [r["lesson_id"], fig["id"]]):
            pos = db.one("SELECT COALESCE(MAX(position),0)+1 AS p FROM steps WHERE lesson_id=%s", [r["lesson_id"]])["p"]
            _insert_step(r["lesson_id"], pos, "question", q, fig["page"], "Figure", fig["id"])


# ---------- jobs ----------

def run_process_document(job: Job, payload):
    d = db.one("SELECT * FROM documents WHERE id=%s", [payload["document_id"]])
    doc = fitz.open(d["path"])
    job.update(2, f"Extracting text from {doc.page_count} pages")
    pages = extract_pages(doc)
    n = len(pages)
    db.execute("UPDATE documents SET page_count=%s WHERE id=%s", [n, d["id"]])
    sections = detect_sections(doc, pages)
    job.update(10, f"Detected {len(sections)} sections")

    course_id = payload.get("course_id")
    db.execute("DELETE FROM units WHERE course_id=%s", [course_id])
    db.execute("UPDATE courses SET status='draft' WHERE id=%s", [course_id])
    c = db.one("SELECT * FROM courses WHERE id=%s", [course_id])

    outline = outline_text(sections, pages)
    plan = _llm_json(PLAN_SYSTEM.format(skeleton="\n".join(f"{i + 1}. {s}" for i, s in enumerate(SKELETON))),
                     f"Aircraft: {c['make']} {c['model']} {c['variant']}\nManual pages: {n}\nOUTLINE:\n{outline}")
    if not any(u.get("lessons") for u in plan.get("units", []) if isinstance(u, dict)):
        job.update(message="Planner returned no lessons; using the section-based fallback plan")
        plan = {**plan, **fallback_plan(sections, n)}
    if plan.get("short_code"):
        db.execute("UPDATE courses SET short_code=%s WHERE id=%s AND short_code=''", [str(plan["short_code"])[:12], course_id])

    lesson_specs = []
    for ui, u in enumerate(plan.get("units", [])):
        unit = db.one("INSERT INTO units(course_id,position,title,category,description) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                      [course_id, ui, str(u.get("title", "Unit"))[:120], str(u.get("category", ""))[:30].upper(), str(u.get("description", ""))[:300]])
        li = 0
        for l in u.get("lessons", []):
            try:
                a, b = max(1, int(l["page_start"])), min(n, int(l["page_end"]))
            except (KeyError, TypeError, ValueError):
                continue
            if a > b:
                continue
            # split ranges that exceed the per-call source budget
            chunks, start, size = [], a, 0
            for p in range(a, b + 1):
                size += len(pages[p - 1])
                if size > config.MAX_LESSON_SOURCE_CHARS and p > start:
                    chunks.append((start, p - 1)); start, size = p, len(pages[p - 1])
            chunks.append((start, b))
            for k, (ca, cb) in enumerate(chunks):
                title = str(l.get("title", "Lesson"))[:120] + (f" (part {k + 1})" if len(chunks) > 1 else "")
                les = db.one("INSERT INTO lessons(unit_id,position,title,kind,page_start,page_end) VALUES (%s,%s,%s,'lesson',%s,%s) RETURNING id",
                             [unit["id"], li, title, ca, cb])
                lesson_specs.append((unit["id"], les["id"], title, ca, cb))
                li += 1
        db.execute("INSERT INTO lessons(unit_id,position,title,kind) VALUES (%s,%s,'Unit test','unit_test')", [unit["id"], 999])

    unit_tests = {}
    for k, (unit_id, lesson_id, title, a, b) in enumerate(lesson_specs):
        job.update(15 + int(70 * k / max(1, len(lesson_specs))), f"Writing lesson {k + 1}/{len(lesson_specs)}: {title}")
        try:
            gen = _llm_json(LESSON_SYSTEM, f"Aircraft: {c['make']} {c['model']} {c['variant']}\nLesson: {title}\n\nSOURCE TEXT:\n{source_text(pages, a, b)}")
            tests, _, count = write_lesson(doc, d["id"], lesson_id, pages, sections, gen, (a, b))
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
            _insert_step(test["id"], i, "question", _question_data(q), q["page"], q["section"] or section_for(sections, q["page"]))
    job.update(88, "Extracting figures and proposing hotspots")
    add_hotspot_questions(course_id, job)
    # remove empty unit tests
    db.execute("DELETE FROM lessons l WHERE kind='unit_test' AND NOT EXISTS (SELECT 1 FROM steps s WHERE s.lesson_id=l.id) "
               "AND unit_id IN (SELECT id FROM units WHERE course_id=%s)", [course_id])
    if payload.get("request_id"):
        db.execute("UPDATE aircraft_requests SET status='in_review', course_id=%s, admin_flag=NULL, updated_at=now() WHERE id=%s",
                   [course_id, payload["request_id"]])
    job.update(100, "Draft course ready for review")


def run_regenerate_lesson(job: Job, payload):
    l = db.one("""SELECT l.*, u.course_id, c.make, c.model, c.variant, c.document_id FROM lessons l
                  JOIN units u ON u.id=l.unit_id JOIN courses c ON c.id=u.course_id WHERE l.id=%s""", [payload["lesson_id"]])
    d = db.one("SELECT * FROM documents WHERE id=%s", [l["document_id"]])
    doc = fitz.open(d["path"])
    pages = [p.get_text() for p in doc]
    sections = detect_sections(doc, pages)
    a, b = int(payload.get("page_start") or l["page_start"] or 1), int(payload.get("page_end") or l["page_end"] or 1)
    db.execute("UPDATE lessons SET page_start=%s, page_end=%s, title=regexp_replace(title,' \\[(FAILED|EMPTY)[^]]*\\]','') WHERE id=%s", [a, b, l["id"]])
    job.update(20, f"Regenerating '{l['title']}' from pages {a}-{b}")
    gen = _llm_json(LESSON_SYSTEM, f"Aircraft: {l['make']} {l['model']} {l['variant']}\nLesson: {l['title']}\n\nSOURCE TEXT:\n{source_text(pages, a, min(b, len(pages)))}")
    write_lesson(doc, d["id"], l["id"], pages, sections, gen, (a, min(b, len(pages))))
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
    enqueue("process_document", {"document_id": d["id"], "course_id": course_id, "request_id": r["id"]})
    job.update(100, f"Found {url}; processing queued")


def create_course(make, model, variant, document_id):
    title = " ".join(x for x in (make, model, variant) if x)
    return db.one("INSERT INTO courses(make,model,variant,title,document_id) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                  [make, model, variant, title, document_id])["id"]


def enqueue(job_type, payload):
    return db.one("INSERT INTO jobs(type,payload) VALUES (%s,%s) RETURNING id", [job_type, payload])["id"]


HANDLERS = {"process_document": run_process_document, "regenerate_lesson": run_regenerate_lesson, "find_manual": run_find_manual}
