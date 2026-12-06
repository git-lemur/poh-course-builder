# POH Course Builder (placeholder name: AirframeAcademy)

Turns an aircraft Pilot Information Manual (PIM) / Pilot's Operating Handbook (POH) PDF into an interactive, mobile-first course: course map, read-through lesson cards with real manual figures, quizzes after every few cards, unit tests, missed-question review, reports, and an admin review editor.

**Content rule:** every course item is generated *only* from the uploaded/found manual (or an official FAA publication), carries a page citation, and stays a DRAFT until an admin reviews and publishes it. The app ships with no aircraft content.

## Quick start
The image is built by GitHub Actions (`.github/workflows/docker-publish.yml`; until it is added, the file lives at `deploy/docker-publish.yml`, see below) for `linux/amd64` and `linux/arm64` and published to `ghcr.io/git-lemur/poh-course-builder`. The host only pulls it.
```bash
cp .env.example .env      # set ADMIN_PASSWORD, SESSION_SECRET, POSTGRES_PASSWORD, ABACUS_API_KEY
docker compose pull
docker compose up -d
```
Open http://localhost:8000 and sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

To build locally instead of pulling: `docker compose -f docker-compose.yml -f docker-compose.build.yml up --build`.

## Deployment (Portainer, pull-only)
**Enable the workflow (one time):** copy `deploy/docker-publish.yml` to `.github/workflows/docker-publish.yml` and push it. On GitHub: Add file → Create new file → name `.github/workflows/docker-publish.yml` → paste the contents → commit to `feature/initial-app`. Automated tools without the `workflow` token scope cannot push this path.

**Image tags:** every push to `feature/initial-app` or `main` (or a manual "Run workflow") publishes `latest`, the short commit SHA (e.g. `50615f4`) and the branch name (`feature-initial-app`, `main`). Pick one with `IMAGE_TAG` (default `latest`). Pin a SHA for reproducible deploys.

**Registry access** (pick one):
- **Public package:** GitHub → your profile → Packages → `poh-course-builder` → Package settings → Danger Zone → Change visibility → Public. No credentials are needed after that.
- **Private package:** create a classic GitHub PAT with only `read:packages`. In Portainer go to Registries → Add registry → Custom registry: URL `ghcr.io`, Authentication on, username = your GitHub user, password = the PAT.

**Create the stack:** Portainer → Stacks → Add stack → Web editor. Name it `airframeacademy` and paste `docker-compose.yml`. Under Environment variables set `ABACUS_API_KEY`, `SESSION_SECRET`, `POSTGRES_PASSWORD`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and optionally `APP_PORT` (default 8000) and `IMAGE_TAG`. Then Deploy. Nothing is built on the host.

**Build version:** every image build gets a version like `2026.12.06-0149ccb` (commit date in UTC + 7-char SHA). A small `version` stage in the Dockerfile reads the build context's `.git` (works with the shallow checkout of `actions/checkout`) and writes `/srv/VERSION`. `.git` never reaches the final image. Priority at runtime: env `APP_VERSION` > `VERSION` file > `dev`. A `--build-arg APP_VERSION=...` overrides it at build time. The version is shown in the page footer, returned by `GET /api/version` and `/api/config`, and appended as `?v=` to `app.js`/`app.css` so caches (e.g. Cloudflare) fetch new assets after each release; `index.html` is served with `Cache-Control: no-cache`.

**Update:** push to the branch, then wait for the Actions run "Build and publish Docker image" to go green. In Portainer open the stack → Editor → **Update the stack** with "Re-pull image and redeploy" enabled. Or from a shell: `docker compose pull && docker compose up -d`. Database migrations run automatically on start.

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
Users request make/model/variant. The admin approves, which queues a `find_manual` job. The default provider, `abacus_agent` (`app/search_agent.py`), works like a ChatLLM conversation with web search: it searches, opens the candidates and vets them before trusting anything.
1. **Designation.** The LLM gives background on the type (official designation, e.g. "PC-12 NG" = PC-12/47E; MSN ranges; usual manual titles and report numbers; variants it could be confused with). This is only used as a hint and is never reported as verified.
2. **Search.** Several targeted queries run through Abacus.AI web search (the same backend as ChatLLM's Web Search, using `ABACUS_API_KEY`): `<model> POH PDF`, `<model> AFM PDF`, `<model> Pilot's Information Manual PDF`, plus manufacturer-domain and FAA-domain variants. If the results are weak, the LLM suggests refined queries.
3. **Triage.** The LLM orders the candidate URLs and skips obvious non-manuals (registry pages, TCDS, MMEL web pages, marketing pages, other variants). Landing pages (e.g. sprinkle.com, manualslib) are only followed to look for direct PDF links. Document-sharing sites (Scribd, pdfcoffee, ...) are skipped.
4. **Fetch and read.** Up to `MANUAL_SEARCH_MAX_CANDIDATES` (default 8) direct PDFs, plus up to 4 PDFs found via landing pages, are streamed. The file must start with `%PDF-`, and the download stops at `MANUAL_MAX_PDF_MB` (default 150). PyMuPDF then reads the page count, metadata, outline, how much of the text is extractable (vs image-only scans), and the cover/front pages: model, MSN applicability, report number, revision and date, list of effective pages, and any temporary-revision or flight-sim wording.
5. **Judge.** Code rules reject flight-sim documents, temporary revisions, files under 40 pages and mostly scanned files. The LLM then judges each remaining file against the request, rejecting temporary revisions, single supplements, checklists, simulator documents, other variants and incomplete files. A complete PIM is acceptable (its "familiarization only" status is recorded as a caveat). Only POH/PIM/AFM or official FAA publications qualify.
6. **Rank and report.** Accepted files are ranked (document type, score, completeness, legibility, manufacturer/FAA host). The best one is kept and a draft course is generated. The full **search report** is stored on the request (`aircraft_requests.search_report`) and shown in Admin › Requests: the verdict, **verified facts** (measured from the PDF, or LLM statements whose quote was found in the PDF text), **unverified facts and caveats**, and every candidate with its status and reason.

If nothing qualifies, the request stays **Pending** for the user and gets the admin flag **"Manual upload required"** (the report explains what was rejected). The admin then uploads the PDF in Admin › Upload. Some hosts block data-centre IPs (for example, pilatus-aircraft.com tech_pub PDFs return HTTP 403 and sprinkle.com returns HTTP 429 from our test machine). These show up as rejected candidates with the HTTP status.

Search providers (`SEARCH_PROVIDER`, alias `MANUAL_SEARCH_PROVIDERS`, default `abacus_agent`):
| Provider | Key | Notes |
|---|---|---|
| `abacus_agent` | `ABACUS_API_KEY` | LLM search + vet agent described above. Extra providers listed after it (e.g. `abacus_agent,brave`) are used as additional search backends. |
| `abacus` | `ABACUS_API_KEY` | Plain Abacus.AI web search with the simpler checks in `app/search.py` (structural gate + one LLM check). |
| `duckduckgo` | none | DuckDuckGo HTML endpoint. May be rate-limited or blocked from some data-centre IPs. |
| `brave` | `BRAVE_API_KEY` | Brave Search API. |
| `tavily` | `TAVILY_API_KEY` | Tavily search API. |

The plain providers can also be combined, e.g. `SEARCH_PROVIDER=abacus,duckduckgo`, or set to `auto` (brave/tavily if keyed, then abacus, then duckduckgo). Politeness: one request per query and provider, capped downloads, timeouts, an identifying User-Agent, and no retry loops. In mock mode no network search runs. Admins should confirm that the source is legitimate before publishing a course.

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
| `SEARCH_PROVIDER` | `abacus_agent` (default), or `auto` / a list of `abacus,duckduckgo,brave,tavily` (see above) |
| `BRAVE_API_KEY`, `TAVILY_API_KEY` | optional search API keys (empty = provider off) |
| `MANUAL_SEARCH_MAX_CANDIDATES`, `MANUAL_MAX_PDF_MB` | direct-PDF vetting cap (default 8) and per-PDF download cap (default 150 MB) |
| `SECURE_COOKIES` | `true` when served over HTTPS |
| `MOCK_LLM` | **testing only** – deterministic offline generator that copies manual sentences. Never enable in production. |
| `APP_PORT` | host port (default 8000) |
| `IMAGE_TAG` | GHCR image tag to deploy (default `latest`; or a short SHA / branch name) |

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
