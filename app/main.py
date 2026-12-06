"""HTTP API + static SPA. Everything except the sign-in page/API requires a session."""
import hmac
import os
import urllib.parse
import uuid

import fitz
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
import html as _html

from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import analyze, auth, config, db, pipeline
from .version import GIT_SHA, VERSION
from .auth import admin_user, current_user

app = FastAPI(title=config.APP_NAME, docs_url=None, redoc_url=None, openapi_url=None)
STATIC = os.path.join(os.path.dirname(__file__), "static")


@app.on_event("startup")
def startup():
    os.makedirs(config.DOCS_DIR, exist_ok=True)
    os.makedirs(config.FIG_DIR, exist_ok=True)
    db.migrate()
    auth.ensure_admin()


# ---------- public ----------

def _index_html():
    """index.html with the app version (v0.x.y) injected: cache-busting ?v= on app.js/app.css and the footer text."""
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        s = f.read()
    v = urllib.parse.quote(VERSION, safe="")
    s = s.replace('/static/app.css"', f'/static/app.css?v={v}"').replace('/static/app.js"', f'/static/app.js?v={v}"')
    return s.replace("{{APP_NAME}}", _html.escape(config.APP_NAME)).replace("{{VERSION}}", _html.escape(VERSION))


INDEX_HTML = _index_html()
NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}


@app.get("/")
def index():
    return HTMLResponse(INDEX_HTML, headers=NO_CACHE)


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/api/config")
def public_config():
    return {"app_name": config.APP_NAME, "version": VERSION}


@app.get("/api/version")
def api_version():
    return {"version": VERSION, "sha": GIT_SHA or None}


class Login(BaseModel):
    email: str
    password: str


@app.post("/api/login")
def login(body: Login):
    u = db.one("SELECT * FROM users WHERE email=%s", [body.email.strip().lower()])
    if not u or not u["active"] or not auth.verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    r = JSONResponse({"ok": True})
    r.set_cookie(auth.COOKIE, auth.make_token(u["id"]), max_age=auth.MAX_AGE, httponly=True, samesite="lax", secure=config.SECURE_COOKIES)
    return r


@app.post("/api/logout")
def logout():
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE)
    return r


# ---------- helpers ----------

def course_or_404(course_id, user):
    c = db.one("SELECT * FROM courses WHERE id=%s", [course_id])
    if not c or (c["status"] != "published" and user["role"] != "admin"):
        raise HTTPException(404, "Course not found")
    return c


def ordered_lessons(course_id, include_pending=False):
    """Lessons in course order. Learners only see generated lessons (stage-1 outline lessons that were not generated
    yet stay hidden); admins previewing a draft see every lesson. All shown lessons are unlocked."""
    return db.query("""SELECT l.*, u.title AS unit_title, u.category, u.group_title, u.position AS upos FROM lessons l
                       JOIN units u ON u.id=l.unit_id WHERE u.course_id=%s AND (%s OR l.gen_state='generated')
                       ORDER BY u.position, u.id, l.position, l.id""", [course_id, include_pending])


def figure_public(fig_id, with_hotspots=True):
    if not fig_id:
        return None
    f = db.one("SELECT id,page,width,height,caption,hotspots FROM figures WHERE id=%s", [fig_id])
    if not f:
        return None
    f["url"] = f"/files/fig/{f['id']}"
    if not with_hotspots:
        # Quiz view: no labels (that would leave the answer visible), only boxes covering the printed labels.
        f["masks"] = [{k: h[k] for k in ("x", "y", "w", "h")} for h in f["hotspots"] if h.get("approx") is False]
        f["hotspots"] = []
    return f


def citation(step, course):
    doc = db.one("SELECT id,title,filename FROM documents WHERE id=%s", [course["document_id"]]) if course["document_id"] else None
    return {"page": step["source_page"], "section": step["source_section"],
            "document": (doc["title"] or doc["filename"]) if doc else "Manual",
            "url": f"/files/doc/{doc['id']}#page={step['source_page']}" if doc else None}


def public_step(s, course):
    d = dict(s["data"])
    out = {"id": s["id"], "type": s["type"], "qtype": s["qtype"], "citation": citation(s, course)}
    if s["type"] == "card":
        out.update(title=d.get("title", ""), body=d.get("body", ""), figure=figure_public(s["figure_id"]),
                   highlights=d.get("highlights", []), callout=d.get("callout", ""), callout_heading=d.get("callout_heading", ""))
    else:
        out.update(prompt=d.get("prompt", ""), options=d.get("options"), scenario=d.get("scenario"),
                   multi=s["qtype"] == "multi", figure=figure_public(s["figure_id"], with_hotspots=False),
                   review=bool(d.get("review")))
        if s["qtype"] == "match":
            out["left"] = [p[0] for p in d["pairs"]]
            out["right"] = [p[1] for p in d["pairs"]]
    return out


def course_for_step(step_id):
    return db.one("""SELECT s.*, c.id AS course_id, c.status AS course_status, c.document_id FROM steps s
                     JOIN lessons l ON l.id=s.lesson_id JOIN units u ON u.id=l.unit_id JOIN courses c ON c.id=u.course_id
                     WHERE s.id=%s""", [step_id])


# ---------- learner API ----------

@app.get("/api/me")
def me(user=Depends(current_user)):
    return {**user, "app_name": config.APP_NAME}


@app.get("/api/courses")
def courses(user=Depends(current_user)):
    rows = db.query("SELECT id,title,make,model,variant,short_code,status FROM courses WHERE status='published' ORDER BY title")
    for c in rows:
        ls = [l["id"] for l in ordered_lessons(c["id"])]
        done = db.one("SELECT COUNT(*) AS n FROM lesson_progress WHERE user_id=%s AND lesson_id = ANY(%s)", [user["id"], ls or [0]])["n"]
        c["progress"] = round(100 * done / len(ls)) if ls else 0
    return rows


@app.get("/api/courses/{course_id}")
def course_map(course_id: int, user=Depends(current_user)):
    c = course_or_404(course_id, user)
    lessons = ordered_lessons(course_id, user["role"] == "admin")
    done = {r["lesson_id"] for r in db.query("SELECT lesson_id FROM lesson_progress WHERE user_id=%s", [user["id"]])}
    units, by_unit = [], {}
    for l in lessons:
        if l["unit_id"] not in by_unit:
            u = {"id": l["unit_id"], "title": l["unit_title"], "category": l["category"], "group": l["group_title"] or "",
                 "lessons": []}
            by_unit[l["unit_id"]] = u
            units.append(u)
        # All lessons are open: learners may take any lesson in any order.
        state = "completed" if l["id"] in done else "available"
        n = db.one("SELECT COUNT(*) AS n FROM steps WHERE lesson_id=%s", [l["id"]])["n"]
        by_unit[l["unit_id"]]["lessons"].append({"id": l["id"], "title": l["title"], "kind": l["kind"], "state": state, "steps": n,
                                                     "gen_state": l["gen_state"]})
    for u in units:
        u["progress"] = round(100 * sum(x["state"] == "completed" for x in u["lessons"]) / max(1, len(u["lessons"])))
    total = len(lessons)
    missed = len(missed_steps(course_id, user["id"]))
    return {"id": c["id"], "title": c["title"], "short_code": c["short_code"], "status": c["status"], "units": units,
            "progress": round(100 * len([l for l in lessons if l["id"] in done]) / total) if total else 0, "missed": missed}


@app.get("/api/lessons/{lesson_id}")
def lesson(lesson_id: int, user=Depends(current_user)):
    l = db.one("SELECT l.*, u.course_id, u.category, u.title AS unit_title FROM lessons l JOIN units u ON u.id=l.unit_id WHERE l.id=%s", [lesson_id])
    if not l:
        raise HTTPException(404)
    c = course_or_404(l["course_id"], user)
    steps = db.query("SELECT * FROM steps WHERE lesson_id=%s ORDER BY position, id", [lesson_id])
    return {"id": l["id"], "title": l["title"], "kind": l["kind"], "course_id": c["id"], "short_code": c["short_code"] or c["model"],
            "category": l["category"] or l["unit_title"], "steps": [public_step(s, c) for s in steps]}


class Answer(BaseModel):
    answer: object = None
    dont_know: bool = False


def check_answer(s, ans):
    d, t = s["data"], s["qtype"]
    try:
        if t == "match":
            return all(int(r) == i for i, r in enumerate(ans)) and len(ans) == len(d["pairs"])
        if t == "hotspot":
            f = db.one("SELECT hotspots FROM figures WHERE id=%s", [s["figure_id"]])
            h = f["hotspots"][d["correct"][0]]
            x, y = float(ans["x"]), float(ans["y"])
            return h["x"] <= x <= h["x"] + h["w"] and h["y"] <= y <= h["y"] + h["h"]
        return sorted(int(a) for a in ans) == sorted(d["correct"])
    except (TypeError, ValueError, KeyError, IndexError):
        return False


@app.post("/api/steps/{step_id}/answer")
def answer(step_id: int, body: Answer, user=Depends(current_user)):
    s = course_for_step(step_id)
    if not s or s["type"] != "question":
        raise HTTPException(404)
    c = course_or_404(s["course_id"], user)
    ok = False if body.dont_know else check_answer(s, body.answer)
    db.execute("INSERT INTO attempts(user_id,step_id,correct,dont_know,answer) VALUES (%s,%s,%s,%s,%s)",
               [user["id"], step_id, ok, body.dont_know, {"v": body.answer}])
    d = s["data"]
    reveal = {"answer_idx": d.get("correct")}
    if s["qtype"] == "hotspot":
        f = db.one("SELECT hotspots FROM figures WHERE id=%s", [s["figure_id"]])
        reveal["rect"] = f["hotspots"][d["correct"][0]] if f and len(f["hotspots"]) > d["correct"][0] else None
    if s["qtype"] == "match":
        reveal["pairs"] = d["pairs"]
    return {"correct": ok, "explanation": d.get("explanation", ""), "citation": citation(s, c), **reveal}


@app.post("/api/lessons/{lesson_id}/complete")
def complete(lesson_id: int, user=Depends(current_user)):
    db.execute("INSERT INTO lesson_progress(user_id,lesson_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", [user["id"], lesson_id])
    return {"ok": True}


def missed_steps(course_id, user_id):
    return db.query("""SELECT s.* FROM steps s JOIN lessons l ON l.id=s.lesson_id JOIN units u ON u.id=l.unit_id
        JOIN LATERAL (SELECT correct FROM attempts a WHERE a.step_id=s.id AND a.user_id=%s ORDER BY a.id DESC LIMIT 1) last ON TRUE
        WHERE u.course_id=%s AND NOT last.correct ORDER BY u.position, l.position, s.position""", [user_id, course_id])


@app.get("/api/courses/{course_id}/missed")
def missed(course_id: int, user=Depends(current_user)):
    c = course_or_404(course_id, user)
    return {"id": c["id"], "title": "Review missed questions", "kind": "review", "course_id": c["id"],
            "short_code": c["short_code"] or c["model"], "category": "REVIEW",
            "steps": [public_step(s, c) for s in missed_steps(course_id, user["id"])]}


class ReportIn(BaseModel):
    course_id: int | None = None
    step_id: int | None = None
    note: str


@app.post("/api/reports")
def report(body: ReportIn, user=Depends(current_user)):
    if not body.note.strip():
        raise HTTPException(400, "Please describe the problem")
    db.execute("INSERT INTO reports(user_id,course_id,step_id,note) VALUES (%s,%s,%s,%s)", [user["id"], body.course_id, body.step_id, body.note.strip()[:4000]])
    return {"ok": True}


class RequestIn(BaseModel):
    make: str
    model: str
    variant: str = ""
    notes: str = ""


@app.get("/api/requests")
def my_requests(user=Depends(current_user)):
    rows = db.query("SELECT id,make,model,variant,notes,status,course_id,created_at FROM aircraft_requests WHERE user_id=%s ORDER BY id DESC", [user["id"]])
    for r in rows:  # users see a simple status; internal states map to Pending/In progress/Available
        r["status_label"] = {"rejected": "Declined", "published": "Available"}.get(r["status"], "In progress" if r["status"] in ("searching", "processing", "in_review") else "Pending")
    return rows


@app.post("/api/requests")
def create_request(body: RequestIn, user=Depends(current_user)):
    if not body.make.strip() or not body.model.strip():
        raise HTTPException(400, "Make and model are required")
    db.execute("INSERT INTO aircraft_requests(user_id,make,model,variant,notes) VALUES (%s,%s,%s,%s,%s)",
               [user["id"], body.make.strip(), body.model.strip(), body.variant.strip(), body.notes.strip()])
    return {"ok": True}


@app.get("/files/fig/{fig_id}")
def fig_file(fig_id: int, user=Depends(current_user)):
    f = db.one("SELECT path FROM figures WHERE id=%s", [fig_id])
    if not f or not os.path.exists(f["path"]):
        raise HTTPException(404)
    return FileResponse(f["path"], media_type="image/png")


@app.get("/files/doc/{doc_id}")
def doc_file(doc_id: int, user=Depends(current_user)):
    d = db.one("SELECT path, filename FROM documents WHERE id=%s", [doc_id])
    if not d or not os.path.exists(d["path"]):
        raise HTTPException(404)
    return FileResponse(d["path"], media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{d["filename"]}"'})


# ---------- admin API ----------

class UserIn(BaseModel):
    email: str
    name: str = ""
    password: str
    role: str = "user"


@app.get("/api/admin/users")
def list_users(admin=Depends(admin_user)):
    return db.query("SELECT id,email,name,role,active,created_at FROM users ORDER BY id")


@app.post("/api/admin/users")
def create_user(body: UserIn, admin=Depends(admin_user)):
    if len(body.password) < 8 or body.role not in ("user", "admin") or "@" not in body.email:
        raise HTTPException(400, "Valid email, role and a password of at least 8 characters are required")
    if db.one("SELECT 1 FROM users WHERE email=%s", [body.email.strip().lower()]):
        raise HTTPException(400, "Email already exists")
    db.execute("INSERT INTO users(email,name,password_hash,role) VALUES (%s,%s,%s,%s)",
               [body.email.strip().lower(), body.name.strip(), auth.hash_password(body.password), body.role])
    return {"ok": True}


class UserPatch(BaseModel):
    name: str | None = None
    role: str | None = None
    active: bool | None = None
    password: str | None = None


@app.patch("/api/admin/users/{uid}")
def patch_user(uid: int, body: UserPatch, admin=Depends(admin_user)):
    if uid == admin["id"] and (body.active is False or body.role == "user"):
        raise HTTPException(400, "You cannot disable or demote yourself")
    if body.password is not None:
        if len(body.password) < 8:
            raise HTTPException(400, "Password must be at least 8 characters")
        db.execute("UPDATE users SET password_hash=%s WHERE id=%s", [auth.hash_password(body.password), uid])
    if body.role in ("user", "admin"):
        db.execute("UPDATE users SET role=%s WHERE id=%s", [body.role, uid])
    if body.active is not None:
        db.execute("UPDATE users SET active=%s WHERE id=%s", [body.active, uid])
    if body.name is not None:
        db.execute("UPDATE users SET name=%s WHERE id=%s", [body.name, uid])
    return {"ok": True}


@app.post("/api/admin/upload")
async def upload(file: UploadFile = File(...), make: str = Form(...), model: str = Form(...), variant: str = Form(""),
                 request_id: int | None = Form(None), admin=Depends(admin_user)):
    path = os.path.join(config.DOCS_DIR, f"{uuid.uuid4().hex}.pdf")
    with open(path, "wb") as out:
        while chunk := await file.read(1 << 20):
            out.write(chunk)
    try:
        pc = fitz.open(path).page_count
    except Exception:
        os.remove(path)
        raise HTTPException(400, "The file is not a readable PDF")
    d = db.one("INSERT INTO documents(filename,path,title,page_count) VALUES (%s,%s,%s,%s) RETURNING id",
               [file.filename or "manual.pdf", path, f"{make} {model} {variant}".strip() + " POH/PIM", pc])
    course_id = pipeline.create_course(make.strip(), model.strip(), variant.strip(), d["id"])
    if request_id:
        db.execute("UPDATE aircraft_requests SET status='processing', admin_flag=NULL, document_id=%s, course_id=%s, updated_at=now() WHERE id=%s",
                   [d["id"], course_id, request_id])
    # Step 1 is free and local (no LLM): the admin then picks sections and confirms the estimated cost.
    db.execute("UPDATE courses SET gen_state='analyzing' WHERE id=%s", [course_id])
    job = pipeline.enqueue("analyze_document", {"document_id": d["id"], "course_id": course_id, "request_id": request_id})
    return {"course_id": course_id, "job_id": job, "pages": pc}


@app.get("/api/admin/requests")
def admin_requests(admin=Depends(admin_user)):
    return db.query("SELECT r.*, u.email FROM aircraft_requests r LEFT JOIN users u ON u.id=r.user_id ORDER BY (r.admin_flag IS NULL), r.id DESC")


@app.post("/api/admin/requests/{rid}/{action}")
def request_action(rid: int, action: str, admin=Depends(admin_user)):
    if action == "approve":
        db.execute("UPDATE aircraft_requests SET status='approved', updated_at=now() WHERE id=%s", [rid])
        return {"job_id": pipeline.enqueue("find_manual", {"request_id": rid})}
    if action == "reject":
        db.execute("UPDATE aircraft_requests SET status='rejected', admin_flag=NULL, updated_at=now() WHERE id=%s", [rid])
        return {"ok": True}
    raise HTTPException(400)


@app.get("/api/admin/jobs")
def jobs(admin=Depends(admin_user)):
    return db.query("SELECT id,type,payload,status,progress,message,error,log,created_at,finished_at FROM jobs ORDER BY id DESC LIMIT 50")


@app.post("/api/admin/jobs/{jid}/rerun")
def rerun(jid: int, admin=Depends(admin_user)):
    j = db.one("SELECT * FROM jobs WHERE id=%s", [jid])
    if not j:
        raise HTTPException(404)
    return {"job_id": pipeline.enqueue(j["type"], j["payload"])}


# ---------- remote worker file API (worker on another host: shared DB + this API, see README) ----------

def _worker_path(token, path):
    if not config.WORKER_TOKEN or not token or not hmac.compare_digest(token, config.WORKER_TOKEN):
        raise HTTPException(403, "Bad worker token")
    root = os.path.realpath(config.DATA_DIR)
    full = os.path.realpath(os.path.join(root, path or ""))
    if not full.startswith(root + os.sep):
        raise HTTPException(403, "Path outside the data directory")
    return full


@app.get("/api/worker/file")
def worker_file_get(path: str, x_worker_token: str = Header(None)):
    full = _worker_path(x_worker_token, path)
    if not os.path.isfile(full):
        raise HTTPException(404)
    return FileResponse(full)


@app.put("/api/worker/file")
async def worker_file_put(path: str, request: Request, x_worker_token: str = Header(None)):
    full = _worker_path(x_worker_token, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    tmp = full + f".{uuid.uuid4().hex[:6]}.part"
    with open(tmp, "wb") as f:
        async for chunk in request.stream():
            f.write(chunk)
    os.replace(tmp, full)
    return {"ok": True, "bytes": os.path.getsize(full)}


@app.get("/api/admin/courses")
def admin_courses(admin=Depends(admin_user)):
    return db.query("""SELECT c.*, d.filename, d.page_count, (SELECT COUNT(*) FROM reports r WHERE r.course_id=c.id AND r.status='open') AS open_reports
                       FROM courses c LEFT JOIN documents d ON d.id=c.document_id ORDER BY c.id DESC""")


@app.get("/api/admin/courses/{cid}")
def admin_course(cid: int, admin=Depends(admin_user)):
    c = db.one("SELECT * FROM courses WHERE id=%s", [cid])
    if not c:
        raise HTTPException(404)
    c["units"] = db.query("SELECT * FROM units WHERE course_id=%s ORDER BY position, id", [cid])
    for u in c["units"]:
        u["lessons"] = db.query("SELECT * FROM lessons WHERE unit_id=%s ORDER BY position, id", [u["id"]])
        for l in u["lessons"]:
            l["steps"] = db.query("SELECT * FROM steps WHERE lesson_id=%s ORDER BY position, id", [l["id"]])
            for s in l["steps"]:
                s["figure"] = figure_public(s["figure_id"])
    c["figures"] = db.query("SELECT id,page,caption,kind FROM figures WHERE document_id=%s ORDER BY page", [c["document_id"]]) if c["document_id"] else []
    return c


def _course_doc(cid):
    c = db.one("SELECT * FROM courses WHERE id=%s", [cid])
    if not c:
        raise HTTPException(404, "Course not found")
    d = db.one("SELECT * FROM documents WHERE id=%s", [c["document_id"]]) if c["document_id"] else None
    if not d:
        raise HTTPException(400, "This course has no source document")
    return c, d


def _clean_selection(body):
    sel = body.get("selection", body) if isinstance(body, dict) else {}
    secs = sel.get("sections")
    return {"sections": [int(x) for x in secs if isinstance(x, int) or str(x).isdigit()] if isinstance(secs, list) else None,
            "ranges": str(sel.get("ranges") or "")[:500]}


@app.get("/api/admin/courses/{cid}/analysis")
def course_analysis(cid: int, admin=Depends(admin_user)):
    """Local analysis (sections, page classes) + cost estimate for the saved/default selection. No LLM involved."""
    c, d = _course_doc(cid)
    a = d.get("analysis")
    job = db.one("SELECT id,type,status,progress,message,error,usage FROM jobs WHERE type IN "
                 "('analyze_document','process_document','plan_course','generate_lessons') "
                 "AND (payload->>'course_id')::int=%s ORDER BY id DESC LIMIT 1", [cid])
    base = {"course": {k: c[k] for k in ("id", "title", "status", "gen_state", "selection", "short_code")},
            "document": {"id": d["id"], "filename": d["filename"], "page_count": d["page_count"]}, "job": job,
            "settings": {"max_pages_per_job": config.MAX_PAGES_PER_JOB, "max_lessons_per_job": config.MAX_LESSONS_PER_JOB,
                         "cheap_model": config.ABACUS_CHEAP_MODEL, "author_model": config.ABACUS_AUTHOR_MODEL,
                         "vision_hotspots": config.ENABLE_VISION_HOTSPOTS, "mock": config.MOCK_LLM,
                         "converter": "docling" if pipeline.analyze.convert.docling_available() else "pymupdf",
                         "budget_tokens": config.JOB_BUDGET_TOKENS, "review_pass": config.REVIEW_PASS}}
    if not a or a.get("version") != analyze.ANALYSIS_VERSION:
        return {**base, "analysis": None}
    sel = c.get("selection") or {}
    keys = ("page_count", "ocr_pages", "header_footer_lines", "counts", "sections", "converter", "converter_error",
            "convert_seconds", "tables", "fallback_pages", "split_method", "aircraft_class", "facts")
    out = {k: a.get(k) for k in keys}
    out["class_line"] = pipeline.class_line(a.get("aircraft_class"))
    return {**base, "analysis": out, "estimate": pipeline.estimate_for(a, sel), "outline": c.get("outline")}


@app.post("/api/admin/courses/{cid}/estimate")
def course_estimate(cid: int, body: dict, admin=Depends(admin_user)):
    c, d = _course_doc(cid)
    if not d.get("analysis"):
        raise HTTPException(409, "The document has not been analyzed yet")
    return pipeline.estimate_for(d["analysis"], _clean_selection(body))


@app.get("/api/admin/courses/{cid}/sections/{sid}/markdown")
def section_markdown(cid: int, sid: int, admin=Depends(admin_user)):
    """The converted Markdown of one section, so the admin can check it before paying for anything."""
    c, d = _course_doc(cid)
    a = d.get("analysis")
    cached = analyze.load_pages(a["sha256"]) if a and a.get("sha256") else None
    if not cached:
        raise HTTPException(409, "The document has not been converted yet")
    md = analyze.section_markdown(cached["analysis"], cached["pages"], sid)
    if md is None:
        raise HTTPException(404, "Section not found")
    s = next(x for x in cached["analysis"]["sections"] if x["id"] == sid)
    return {"section": s, "markdown": md, "converter": cached["analysis"].get("converter")}


BUSY_SQL = "type IN ('process_document','plan_course','generate_lessons')"


def _busy(cid):
    return db.one(f"SELECT 1 FROM jobs WHERE {BUSY_SQL} AND status IN ('queued','running') AND (payload->>'course_id')::int=%s", [cid])


def _budget(body):
    try:
        b = int((body or {}).get("budget_tokens") or 0)
    except (TypeError, ValueError):
        b = 0
    return b if b > 0 else None


@app.get("/api/admin/courses/{cid}/outline")
def course_outline(cid: int, admin=Depends(admin_user)):
    """Stage-1 outline with per-lesson state, estimate and card mix (llm vs template)."""
    c = db.one("SELECT * FROM courses WHERE id=%s", [cid])
    if not c:
        raise HTTPException(404)
    units = db.query("SELECT id,title,category,group_title,position FROM units WHERE course_id=%s ORDER BY position, id", [cid])
    for u in units:
        u["lessons"] = db.query("""SELECT l.id,l.title,l.kind,l.gen_state,l.page_start,l.page_end,
                                   COALESCE((l.source->>'est_tokens')::int,0) AS est_tokens,
                                   COALESCE((l.source->>'template_only')::boolean,false) AS template_only,
                                   (SELECT COUNT(*) FROM steps s WHERE s.lesson_id=l.id) AS steps,
                                   (SELECT COUNT(*) FROM steps s WHERE s.lesson_id=l.id AND s.origin<>'llm') AS template_steps
                                   FROM lessons l WHERE l.unit_id=%s ORDER BY l.position, l.id""", [u["id"]])
    job = db.one(f"SELECT id,type,status,progress,message,error,usage FROM jobs WHERE {BUSY_SQL} "
                 "AND (payload->>'course_id')::int=%s ORDER BY id DESC LIMIT 1", [cid])
    return {"course": {k: c[k] for k in ("id", "title", "gen_state", "short_code", "status")}, "outline": c.get("outline"),
            "units": units, "job": job, "budget_tokens": config.JOB_BUDGET_TOKENS}


@app.post("/api/admin/courses/{cid}/outline")
def course_build_outline(cid: int, body: dict, admin=Depends(admin_user)):
    """Stage 1: save the section selection and queue the outline (one strong-model call, cached)."""
    c, d = _course_doc(cid)
    if not d.get("analysis"):
        raise HTTPException(409, "The document has not been analyzed yet")
    sel = _clean_selection(body)
    est = pipeline.estimate_for(d["analysis"], sel)
    if not est["selected_pages"]:
        raise HTTPException(400, "Select at least one section or page range with content")
    if _busy(cid):
        raise HTTPException(409, "A generation job is already running for this course")
    db.execute("UPDATE courses SET selection=%s, gen_state='queued' WHERE id=%s", [sel, cid])
    req = db.one("SELECT id FROM aircraft_requests WHERE course_id=%s ORDER BY id DESC LIMIT 1", [cid])
    job = pipeline.enqueue("plan_course", {"document_id": d["id"], "course_id": cid, "selection": sel,
                                           "request_id": req["id"] if req else None, "budget_tokens": _budget(body)})
    return {"job_id": job, "estimate": est}


@app.post("/api/admin/courses/{cid}/generate_lessons")
def course_generate_lessons(cid: int, body: dict, admin=Depends(admin_user)):
    """Stage 2: generate the lessons the admin ticked (all pending ones when lesson_ids is omitted)."""
    c, _d = _course_doc(cid)
    if not c.get("outline"):
        raise HTTPException(409, "Build the outline first")
    if _busy(cid):
        raise HTTPException(409, "A generation job is already running for this course")
    ids = body.get("lesson_ids") if isinstance(body, dict) else None
    ids = [int(x) for x in ids if str(x).isdigit()] if isinstance(ids, list) else None
    if ids is not None and not ids:
        raise HTTPException(400, "Pick at least one lesson")
    req = db.one("SELECT id FROM aircraft_requests WHERE course_id=%s ORDER BY id DESC LIMIT 1", [cid])
    db.execute("UPDATE courses SET gen_state='queued' WHERE id=%s", [cid])
    job = pipeline.enqueue("generate_lessons", {"course_id": cid, "lesson_ids": ids, "budget_tokens": _budget(body),
                                                "request_id": req["id"] if req else None})
    return {"job_id": job}


@app.post("/api/admin/courses/{cid}/resume")
def course_resume(cid: int, body: dict | None = None, admin=Depends(admin_user)):
    """Continue a run that stopped at the budget cap: generates the paused/failed lessons only."""
    ids = [r["id"] for r in db.query("""SELECT l.id FROM lessons l JOIN units u ON u.id=l.unit_id
                                         WHERE u.course_id=%s AND l.gen_state IN ('paused','failed')""", [cid])]
    if not ids:
        raise HTTPException(400, "Nothing to resume")
    return course_generate_lessons(cid, {**(body or {}), "lesson_ids": ids}, admin)


@app.post("/api/admin/courses/{cid}/generate")
def course_generate(cid: int, body: dict, admin=Depends(admin_user)):
    """v0.2 endpoint, kept for compatibility: now queues stage 1 (outline) only. Lessons are generated after the
    admin picks them (POST .../generate_lessons)."""
    return course_build_outline(cid, body, admin)


@app.post("/api/admin/courses/{cid}/{action}")
def course_action(cid: int, action: str, admin=Depends(admin_user)):
    if action == "publish":
        db.execute("UPDATE courses SET status='published', published_at=now() WHERE id=%s", [cid])
        db.execute("UPDATE aircraft_requests SET status='published', updated_at=now() WHERE course_id=%s", [cid])
    elif action == "unpublish":
        db.execute("UPDATE courses SET status='draft' WHERE id=%s", [cid])
    elif action == "delete":
        db.execute("DELETE FROM courses WHERE id=%s", [cid])
    elif action == "analyze":
        c, d = _course_doc(cid)
        db.execute("UPDATE courses SET gen_state='analyzing' WHERE id=%s AND gen_state<>'generated'", [cid])
        return {"job_id": pipeline.enqueue("analyze_document", {"document_id": d["id"], "course_id": cid})}
    elif action in ("regenerate", "reprocess"):
        # Never overwrites the existing course: a NEW draft is created from the same document and selection.
        c, d = _course_doc(cid)
        new_id = db.one("""INSERT INTO courses(make,model,variant,title,document_id,short_code,selection,source_course_id,gen_state)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'analyzing') RETURNING id""",
                        [c["make"], c["model"], c["variant"], f"{c['title']} (regenerated)"[:200], d["id"], c["short_code"],
                         c.get("selection"), cid])["id"]
        job = pipeline.enqueue("analyze_document", {"document_id": d["id"], "course_id": new_id})
        return {"course_id": new_id, "job_id": job}
    elif action == "strip_figures":
        # Remove page images from cards, keeping figures that a "find it on the schematic" question uses.
        rows = db.query("""UPDATE steps s SET figure_id=NULL FROM lessons l, units u
                          WHERE s.lesson_id=l.id AND l.unit_id=u.id AND u.course_id=%s AND s.type='card' AND s.figure_id IS NOT NULL
                          AND NOT EXISTS (SELECT 1 FROM steps q WHERE q.lesson_id=s.lesson_id AND q.qtype='hotspot'
                                          AND q.figure_id=s.figure_id) RETURNING s.id""", [cid])
        return {"ok": True, "updated": len(rows)}
    else:
        raise HTTPException(400)
    return {"ok": True}


@app.get("/api/admin/figure/{fid}")
def get_figure(fid: int, admin=Depends(admin_user)):
    return figure_public(fid) or {}


@app.put("/api/admin/course/{cid}")
def update_course_meta(cid: int, body: dict, admin=Depends(admin_user)):
    db.execute("UPDATE courses SET short_code=%s, title=%s WHERE id=%s", [str(body.get("short_code", ""))[:12], str(body.get("title", "")) or "Untitled", cid])
    return {"ok": True}


EDITABLE = {
    "units": {"title", "category", "description", "position", "group_title"},
    "lessons": {"title", "position", "page_start", "page_end", "kind"},
    "steps": {"data", "position", "source_page", "source_section", "figure_id", "qtype", "type"},
    "figures": {"hotspots", "caption"},
}
PARENT = {"units": ("course_id", "courses"), "lessons": ("unit_id", "units"), "steps": ("lesson_id", "lessons")}


def _validate_step(fields):
    if "source_page" in fields and (not isinstance(fields["source_page"], int) or fields["source_page"] < 1):
        raise HTTPException(400, "Every item needs a valid source page")


@app.post("/api/admin/{kind}")
def create_item(kind: str, body: dict, admin=Depends(admin_user)):
    if kind not in PARENT:
        raise HTTPException(404)
    fields = {k: v for k, v in body.items() if k in EDITABLE[kind] | {PARENT[kind][0]}}
    if kind == "steps":
        _validate_step(fields)
        if "source_page" not in fields:
            raise HTTPException(400, "A source page is required")
    cols = list(fields)
    row = db.one(f"INSERT INTO {kind}({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) RETURNING id", [fields[c] for c in cols])
    return row


@app.put("/api/admin/{kind}/{item_id}")
def update_item(kind: str, item_id: int, body: dict, admin=Depends(admin_user)):
    if kind not in EDITABLE:
        raise HTTPException(404)
    fields = {k: v for k, v in body.items() if k in EDITABLE[kind]}
    if kind == "steps":
        _validate_step(fields)
    if fields:
        db.execute(f"UPDATE {kind} SET {', '.join(f'{k}=%s' for k in fields)} WHERE id=%s", [*fields.values(), item_id])
    return {"ok": True}


@app.delete("/api/admin/{kind}/{item_id}")
def delete_item(kind: str, item_id: int, admin=Depends(admin_user)):
    if kind not in PARENT:
        raise HTTPException(404)
    db.execute(f"DELETE FROM {kind} WHERE id=%s", [item_id])
    return {"ok": True}


@app.post("/api/admin/{kind}/{item_id}/move")
def move_item(kind: str, item_id: int, body: dict, admin=Depends(admin_user)):
    if kind not in PARENT:
        raise HTTPException(404)
    pcol = PARENT[kind][0]
    row = db.one(f"SELECT {pcol} AS p FROM {kind} WHERE id=%s", [item_id])
    ids = [r["id"] for r in db.query(f"SELECT id FROM {kind} WHERE {pcol}=%s ORDER BY position, id", [row["p"]])]
    i = ids.index(item_id)
    j = i + (-1 if body.get("dir") == "up" else 1)
    if 0 <= j < len(ids):
        ids[i], ids[j] = ids[j], ids[i]
    for pos, x in enumerate(ids):
        db.execute(f"UPDATE {kind} SET position=%s WHERE id=%s", [pos if kind != "lessons" or pos < 999 else pos, x])
    return {"ok": True}


@app.post("/api/admin/lessons/{lid}/regenerate")
def regenerate(lid: int, admin=Depends(admin_user)):
    return {"job_id": pipeline.enqueue("regenerate_lesson", {"lesson_id": lid})}


@app.post("/api/admin/figures/{fid}/propose")
def propose(fid: int, admin=Depends(admin_user)):
    f = db.one("SELECT f.*, d.path AS dpath FROM figures f JOIN documents d ON d.id=f.document_id WHERE f.id=%s", [fid])
    if not f:
        raise HTTPException(404, "Figure not found")
    try:
        page = fitz.open(f["dpath"])[f["page"] - 1]
        return {"hotspots": pipeline.propose_hotspots(fid, page.get_text(), page)}
    except Exception as e:
        raise HTTPException(502, f"Hotspot proposal failed: {e}")


@app.post("/api/admin/figures/extract")
def extract(body: dict, admin=Depends(admin_user)):
    d = db.one("SELECT * FROM documents WHERE id=%s", [body["document_id"]])
    fid = pipeline.extract_figure(fitz.open(d["path"]), d["id"], int(body["page"]))
    if not fid:  # no figure detected: store the full page render so the admin can still use it
        doc = fitz.open(d["path"])
        pix = doc[int(body["page"]) - 1].get_pixmap(dpi=130)
        path = os.path.join(config.FIG_DIR, f"{d['id']}_{body['page']}_page_{uuid.uuid4().hex[:6]}.png")
        pix.save(path)
        fid = db.one("INSERT INTO figures(document_id,page,path,width,height,kind) VALUES (%s,%s,%s,%s,%s,'page') RETURNING id",
                     [d["id"], int(body["page"]), path, pix.width, pix.height])["id"]
    return {"figure_id": fid}


@app.get("/api/admin/reports")
def reports(admin=Depends(admin_user)):
    return db.query("""SELECT r.*, u.email, c.title AS course_title, s.data AS step_data, s.lesson_id FROM reports r
                       LEFT JOIN users u ON u.id=r.user_id LEFT JOIN courses c ON c.id=r.course_id LEFT JOIN steps s ON s.id=r.step_id
                       ORDER BY (r.status='resolved'), r.id DESC""")


@app.post("/api/admin/reports/{rid}/resolve")
def resolve(rid: int, admin=Depends(admin_user)):
    db.execute("UPDATE reports SET status='resolved' WHERE id=%s", [rid])
    return {"ok": True}
