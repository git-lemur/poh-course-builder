# POH Course Builder (placeholder name: AirframeAcademy)

Turns an aircraft Pilot Information Manual (PIM) / Pilot's Operating Handbook (POH) PDF into an interactive, mobile-first course: course map, read-through lesson cards with real manual figures, quizzes after every few cards, unit tests, missed-question review, reports, and an admin review editor.

**Content rule:** every course item is generated *only* from the uploaded/found manual (or an official FAA publication), carries a page citation, and stays a DRAFT until an admin reviews and publishes it. The app ships with no aircraft content.

## Quick start
```bash
cp .env.example .env      # set ADMIN_PASSWORD, SESSION_SECRET, ABACUS_API_KEY
docker compose up --build
```
Open http://localhost:8000 and sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

## Architecture
| Service | What |
|---|---|
| `db` | PostgreSQL 16 (volume `pgdata`) |
| `app` | FastAPI (`app/main.py`) serving the JSON API and the static SPA (`app/static/`). Migrations (`app/migrations/*.sql`) run automatically on start. |
| `worker` | `python -m app.worker` – DB-backed job queue (`jobs` table, `FOR UPDATE SKIP LOCKED`) running the pipeline |

Uploaded PDFs and extracted figures live in the `appdata` volume (`/data`). All files and APIs except the sign-in page require a session (signed HttpOnly cookie, bcrypt password hashes).

Modules: `config.py` (env), `db.py` (pool + migrations), `auth.py`, `llm.py` (Abacus.AI RouteLLM, OpenAI-compatible `/chat/completions`), `search.py` (manual finder behind a `ManualSearchProvider` interface + PDF quality gate), `pipeline.py` (processing), `mock_llm.py` (testing only).

## Pipeline
1. Text per page with PyMuPDF (Tesseract OCR fallback for scanned pages).
2. Sections from the PDF outline, else uppercase headings, else 5-page blocks.
3. LLM plans units/lessons in a fixed skeleton order (General, Limitations, Emergency, Normal, Performance, W&B, Systems…, Handling) using only the outline; it omits topics the manual does not have.
4. Per lesson (page ranges chunked to `MAX_LESSON_SOURCE_CHARS`), the LLM writes cards + quiz questions + unit-test questions as JSON from the source text only, citing page + section.
5. Validation drops any card/question without a valid page citation, explanation, or well-formed answer.
6. Figures referenced by cards (or, when the model cites none, up to two figure pages found in the lesson's page range: large images or dense vector drawings) are extracted from the real page (largest embedded image, or the largest cluster of vector drawing paths). A vision model names the labelled components (only labels printed on the figure); for text-based PDFs each hotspot is then snapped to the exact position of its printed label in the PDF. Labels that cannot be located (scanned figures, or labels drawn as vector outlines as in the PC-12 PIM) keep the model's estimated box and are flagged `approx` for admin review. During "Find it on the figure" questions the printed labels are covered with blank chips; Explore mode shows them. If the vision model refuses or returns no JSON, it retries once with `ABACUS_VISION_FALLBACK_MODEL`.
7. Result is a DRAFT course. Admin › Courses › Review/edit: edit/reorder/delete units, lessons, cards, questions (JSON editor incl. explanations and citations), draw/adjust hotspots, add figures from any page, regenerate a lesson, preview as learner, Publish/Unpublish.

### Aircraft requests and the manual finder
Users request make/model/variant. The admin approves, which queues a `find_manual` job (`app/search.py`):
1. Three queries are built, e.g. `<make> <model> <variant> pilot operating handbook pdf`, `... pilot information manual pdf`, `... POH AFM filetype:pdf`.
2. The queries go to the configured search providers (below) until enough unique URLs are collected; URLs ending in `.pdf` are checked first.
3. Up to `MANUAL_SEARCH_MAX_CANDIDATES` (default 6) candidates are downloaded: HEAD + streamed GET, content type must be PDF/binary, the file must start with `%PDF-`, size ≤ `MANUAL_MAX_PDF_MB`.
4. Structural gate: ≥30 pages, ≥60% legible text pages (rejects poor scans), model named in the text, standard POH sections present.
5. The LLM reads the first pages and confirms it is the POH / PIM / AFM for that aircraft (or an official FAA publication), rejecting excerpts, checklists, supplements and other models, with a 0–100 score.
6. Accepted candidates are ranked (LLM score + completeness + legibility + manufacturer/FAA host) and the best is kept with its source URL. The request's admin note lists the selected URL and every rejected candidate with its reason. A draft course is generated automatically.

If nothing qualifies, the request stays **Pending** for the user and gets the admin flag **"Manual upload required"** (the note explains what was rejected); the admin uploads the PDF in Admin › Upload.

Search providers (`MANUAL_SEARCH_PROVIDERS`, default `auto`):
| Provider | Key | Notes |
|---|---|---|
| `abacus` | uses `ABACUS_API_KEY` (no extra key) | Abacus.AI web search, the same backend ChatLLM uses for its Web Search tool. Default in `auto` when the key is set. |
| `duckduckgo` | none | DuckDuckGo HTML endpoint. Zero-configuration fallback; may be rate-limited or blocked from some data-centre IPs. |
| `brave` | `BRAVE_API_KEY` | Brave Search API. |
| `tavily` | `TAVILY_API_KEY` | Tavily search API. |

`auto` uses brave and tavily if their keys are set, then abacus, then duckduckgo. Or set an explicit order, e.g. `MANUAL_SEARCH_PROVIDERS=abacus,duckduckgo`. Politeness: one request per query and provider, a capped number of downloads, timeouts, an identifying User-Agent, no retry loops. Admins should confirm the source is legitimate before publishing a course.

## Environment variables (set in docker-compose.yml / .env)
| Var | Purpose |
|---|---|
| `APP_NAME` | Placeholder product name shown everywhere |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Initial admin, created on first start if no admin exists |
| `SESSION_SECRET` | Cookie signing key (long random string) |
| `DATABASE_URL` / `POSTGRES_*` | Database |
| `ABACUS_API_KEY` | Abacus.AI API key (AI jobs fail with a clear error without it; the rest of the app works) |
| `ABACUS_BASE_URL` | default `https://routellm.abacus.ai/v1` |
| `ABACUS_TEXT_MODEL`, `ABACUS_VISION_MODEL`, `ABACUS_VISION_FALLBACK_MODEL` | model names (defaults `route-llm`, `gpt-4o`, `gpt-4.1`) |
| `MANUAL_SEARCH_PROVIDERS` | `auto` or a list of `abacus,duckduckgo,brave,tavily` (see above) |
| `BRAVE_API_KEY`, `TAVILY_API_KEY` | optional search API keys (empty = provider off) |
| `MANUAL_SEARCH_MAX_CANDIDATES`, `MANUAL_MAX_PDF_MB` | candidate download cap (default 6) and per-PDF size limit (default 80 MB) |
| `SECURE_COOKIES` | `true` when served over HTTPS |
| `MOCK_LLM` | **testing only** – deterministic offline generator that copies manual sentences. Never enable in production. |
| `APP_PORT` | host port (default 8000) |

## Users
Invite only. Admin › Users: create accounts with a temporary password, reset passwords, enable/disable, change role (`user`/`admin`). No email service.

## Known limitations
- Tested with real Abacus.AI calls: course generation from an FAA handbook excerpt and from a 64-page excerpt of the Pilatus PC-12/47E PIM, and the manual finder (abacus provider) for a Cessna 172S and a Pilatus PC-12 NG. The DuckDuckGo provider could not be verified from the development machine (its IP was blocked); Brave and Tavily were not tested (no keys).
- Very large manuals (1,000+ pages) are processed in full; this takes a long time and costs more AI usage.
- Figure detection is heuristic; admins can add any page as a figure.
- The review editor edits item content as JSON (functional, not polished).
- All lessons are open; learners can take them in any order.

## Future ideas
Clickable citations deep-linking into an embedded PDF viewer (data already stored: `/files/doc/{id}#page=N` links exist), email-based password resets, richer WYSIWYG editor, per-unit analytics, spaced repetition.
