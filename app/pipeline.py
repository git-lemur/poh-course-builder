"""Manual -> draft course pipeline.

extract text per page (OCR fallback) -> detect sections -> LLM plans units/lessons
-> LLM writes cards + quizzes per lesson (strictly from source text, with page citations)
-> validate & drop uncited items -> extract real figures -> vision LLM proposes hotspots
-> "find it on the schematic" questions from hotspots -> draft course for admin review.
"""
import json
import os
import re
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


def detect_sections(doc, pages) -> list[dict]:
    """Return [{title, page_start, page_end}] using the PDF outline, else headings, else page blocks."""
    n = len(pages)
    marks = [(t.strip(), p) for lvl, t, p in doc.get_toc() if lvl <= 3 and 1 <= p <= n]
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
        if len(drawings) >= 15:  # vector schematic: crop to drawing area
            kind = "vector"
            clip = fitz.Rect()
            for d in drawings:
                clip |= d["rect"]
            clip = (clip + (-12, -12, 12, 12)) & page.rect
            if clip.width * clip.height < 0.05 * page.rect.width * page.rect.height:
                clip = None
    if clip is None:
        return None
    pix = page.get_pixmap(clip=clip, dpi=150)
    pix.save(path)
    row = db.one("INSERT INTO figures(document_id,page,path,width,height,kind) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                 [document_id, page_no, path, pix.width, pix.height, kind])
    return row["id"]


def propose_hotspots(figure_id, page_text=""):
    f = db.one("SELECT * FROM figures WHERE id=%s", [figure_id])
    if config.MOCK_LLM:
        data = mock_llm.hotspots(f)
    else:
        data = llm.vision_json(HOTSPOT_SYSTEM, f"Text printed on the same manual page:\n{page_text[:3000]}", f["path"])
    spots = []
    for h in data.get("hotspots", [])[:8]:
        try:
            x, y, w, hh = (max(0.0, min(1.0, float(h[k]))) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            continue
        if h.get("label") and w > 0.005 and hh > 0.005:
            spots.append({"label": str(h["label"])[:80], "x": x, "y": y, "w": min(w, 1 - x), "h": min(hh, 1 - y)})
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


def write_lesson(doc, document_id, lesson_id, pages, sections, gen):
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
                fig["hotspots"] = propose_hotspots(fig["id"], doc[fig["page"] - 1].get_text())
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

    outline = "\n".join(f"p{s['page_start']}-{s['page_end']}: {s['title']}" for s in sections[:600])
    plan = _llm_json(PLAN_SYSTEM.format(skeleton="\n".join(f"{i + 1}. {s}" for i, s in enumerate(SKELETON))),
                     f"Aircraft: {c['make']} {c['model']} {c['variant']}\nManual pages: {n}\nOUTLINE:\n{outline}")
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
            tests, _, count = write_lesson(doc, d["id"], lesson_id, pages, sections, gen)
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
    write_lesson(doc, d["id"], l["id"], pages, sections, gen)
    add_hotspot_questions(l["course_id"], job)
    job.update(100, "Lesson regenerated")


def run_find_manual(job: Job, payload):
    from . import search
    r = db.one("SELECT * FROM aircraft_requests WHERE id=%s", [payload["request_id"]])
    db.execute("UPDATE aircraft_requests SET status='searching', updated_at=now() WHERE id=%s", [r["id"]])
    job.update(5, f"Searching for a manual for {r['make']} {r['model']} {r['variant']}")
    try:
        path, url, tried = search.find_manual(r["make"], r["model"], r["variant"], lambda m: job.update(message=m))
    except Exception as e:
        path, url, tried = None, None, [{"error": str(e)}]
    if not path:
        db.execute("UPDATE aircraft_requests SET status='pending', admin_flag='Manual upload required', admin_note=%s, updated_at=now() WHERE id=%s",
                   [json.dumps(tried)[:4000], r["id"]])
        job.update(100, "No acceptable manual found - flagged for manual upload")
        return
    d = db.one("INSERT INTO documents(filename,path,title,source_url,quality) VALUES (%s,%s,%s,%s,%s) RETURNING id",
               [os.path.basename(url.split("?")[0]) or "manual.pdf", path, f"{r['make']} {r['model']} {r['variant']}".strip(), url, tried[-1]])
    course_id = create_course(r["make"], r["model"], r["variant"], d["id"])
    db.execute("UPDATE aircraft_requests SET status='processing', document_id=%s, course_id=%s, updated_at=now() WHERE id=%s", [d["id"], course_id, r["id"]])
    enqueue("process_document", {"document_id": d["id"], "course_id": course_id, "request_id": r["id"]})
    job.update(100, f"Found {url}; processing queued")


def create_course(make, model, variant, document_id):
    title = " ".join(x for x in (make, model, variant) if x)
    return db.one("INSERT INTO courses(make,model,variant,title,document_id) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                  [make, model, variant, title, document_id])["id"]


def enqueue(job_type, payload):
    return db.one("INSERT INTO jobs(type,payload) VALUES (%s,%s) RETURNING id", [job_type, payload])["id"]


HANDLERS = {"process_document": run_process_document, "regenerate_lesson": run_regenerate_lesson, "find_manual": run_find_manual}
