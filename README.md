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
6. Figures referenced by cards are extracted from the real page (largest embedded image, or the largest cluster of vector drawing paths). A vision model names the labelled components (only labels printed on the figure); for text-based PDFs each hotspot is then snapped to the exact position of its printed label in the PDF. Labels that cannot be located (scanned figures) keep the model's estimated box and are flagged `approx` for admin review. During "Find it on the figure" questions the printed labels are covered with blank chips; Explore mode shows them. If the vision model refuses or returns no JSON, it retries once with `ABACUS_VISION_FALLBACK_MODEL`.
7. Result is a DRAFT course. Admin › Courses › Review/edit: edit/reorder/delete units, lessons, cards, questions (JSON editor incl. explanations and citations), draw/adjust hotspots, add figures from any page, regenerate a lesson, preview as learner, Publish/Unpublish.

### Aircraft requests
Users request make/model/variant. Admin approves → `find_manual` job asks a search-capable Abacus.AI model for candidate PDF URLs, downloads each and runs a quality gate (≥30 pages, ≥60% text pages, model named, standard POH sections). If none passes, the request stays **Pending** for the user and gets the admin flag **"Manual upload required"**; the admin uploads the PDF against that request in Admin › Upload.

## Environment variables (set in docker-compose.yml / .env)
| Var | Purpose |
|---|---|
| `APP_NAME` | Placeholder product name shown everywhere |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Initial admin, created on first start if no admin exists |
| `SESSION_SECRET` | Cookie signing key (long random string) |
| `DATABASE_URL` / `POSTGRES_*` | Database |
| `ABACUS_API_KEY` | Abacus.AI API key (AI jobs fail with a clear error without it; the rest of the app works) |
| `ABACUS_BASE_URL` | default `https://routellm.abacus.ai/v1` |
| `ABACUS_TEXT_MODEL`, `ABACUS_VISION_MODEL`, `ABACUS_VISION_FALLBACK_MODEL`, `ABACUS_SEARCH_MODEL` | model names (defaults `route-llm`, `gpt-4o`, `gpt-4.1`, `route-llm`) |
| `MANUAL_SEARCH_PROVIDER` | `abacus_llm` (add others in `search.py`) |
| `SECURE_COOKIES` | `true` when served over HTTPS |
| `MOCK_LLM` | **testing only** – deterministic offline generator that copies manual sentences. Never enable in production. |
| `APP_PORT` | host port (default 8000) |

## Users
Invite only. Admin › Users: create accounts with a temporary password, reset passwords, enable/disable, change role (`user`/`admin`). No email service.

## Known limitations
- Tested against the real Abacus.AI RouteLLM API on a public FAA handbook excerpt (generation, citations, vision hotspots, draft state). In testing, the RouteLLM models returned no candidate URLs (they do not appear to browse the web live), so the automatic manual finder usually finds nothing and the request falls back to **"Manual upload required"** (this was verified). To get real automatic discovery, add a web-search provider (for example a search API) in `search.py`.
- Figure detection is heuristic; admins can add any page as a figure.
- The review editor edits item content as JSON (functional, not polished).
- All lessons are open; learners can take them in any order.

## Future ideas
Clickable citations deep-linking into an embedded PDF viewer (data already stored: `/files/doc/{id}#page=N` links exist), email-based password resets, richer WYSIWYG editor, per-unit analytics, spaced repetition.
