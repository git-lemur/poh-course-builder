# POH Course Builder (placeholder name: AirframeAcademy)

Turns an aircraft Pilot Information Manual (PIM) / Pilot's Operating Handbook (POH) PDF into an interactive, mobile-first course: course map, read-through lesson cards with real manual figures, quizzes after every few cards, unit tests, missed-question review, reports, and an admin review editor.

**Content rule:** every generated course item comes only from the uploaded/found manual (or an official FAA publication), carries a page citation, and stays a DRAFT until an admin reviews and publishes it. No course is imported or published automatically; the included CJ4 seed is an explicit draft-only import.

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

**Version (`v0.MINOR.PATCH` while in testing):** the version lives in the one-line `VERSION` file at the repo root (currently `0.2.0`, shown as `v0.2.0`). To release a new version, edit `VERSION` in the same commit as the change: bump **MINOR** for new features (`0.2.0` → `0.3.0`) and **PATCH** for fixes (`0.2.0` → `0.2.1`). Leave MAJOR at 0 until the app leaves testing. The Dockerfile copies `VERSION` into the image (`/srv/VERSION`). The version is shown in the page footer (hidden inside the lesson player), returned by `GET /api/version` and `/api/config`, and appended as `?v=` to `app.js`/`app.css` so caches (e.g. Cloudflare) fetch new assets after each release; `index.html` is served with `Cache-Control: no-cache`. The git commit SHA is recorded only as an internal `sha` field in `GET /api/version` (for support); it is never shown in the UI. An env `APP_VERSION` overrides the file (rarely needed).

**Update:** push to the branch, then wait for the Actions run "Build and publish Docker image" to go green. In Portainer open the stack → Editor → **Update the stack** with "Re-pull image and redeploy" enabled. Or from a shell: `docker compose pull && docker compose up -d`. Database migrations run automatically on start.

## Architecture
| Service | What |
|---|---|
| `db` | PostgreSQL 16 (volume `pgdata`) |
| `app` | FastAPI (`app/main.py`) serving the JSON API and the static SPA (`app/static/`). Migrations (`app/migrations/*.sql`) run automatically on start. |
| `worker` | `python -m app.worker` – DB-backed job queue (`jobs` table, `FOR UPDATE SKIP LOCKED`) running the pipeline |

Uploaded PDFs and extracted figures live in the `appdata` volume (`/data`). All files and APIs except the sign-in page require a session (signed HttpOnly cookie, bcrypt password hashes).

Modules: `config.py` (env), `db.py` (pool + migrations), `auth.py`, `llm.py` (Abacus.AI RouteLLM, OpenAI-compatible `/chat/completions`), `search.py` (manual finder behind a `ManualSearchProvider` interface + PDF quality gate), `pipeline.py` (processing), `stage1_outline_generator.py` and `stage2_card_quiz_generator.py` (reusable six-phase prompts), `import_course.py` (draft course JSON importer), `mock_llm.py` (testing only).

## Pipeline
Generation runs in two jobs so that nothing is spent on AI before the admin has seen what will be processed.

**1. `analyze_document` – local, free (no AI).** Runs automatically after an upload or a found manual.
1. Text per page from the PDF text layer (PyMuPDF). Tesseract OCR runs only for pages without a text layer that contain images/drawings, capped by `OCR_MAX_PAGES`.
2. Running headers/footers (lines repeated at the top/bottom of many pages) are stripped.
3. Every page is classified: content, blank / "intentionally left blank", boilerplate (table of contents, list of effective pages, revision logs, index pages, mostly dot-leader reference lines) or duplicate (identical text seen before). Only content pages can ever be sent to a model.
4. A readable section outline (≈10–60 rows) comes from the PDF outline (TOC), else from large-font headings ("SECTION 7: AIRPLANE & SYSTEMS DESCRIPTION"); optional-equipment supplements get one row each. Each row has page range, content pages and a topic. Supplements, handling/servicing and boilerplate sections are unticked by default.
5. Results are cached on disk per document SHA-256 (`/data/cache/<sha>/`), so re-analysis and later jobs never re-extract.

**2. Admin › Courses › Sections & cost.** The admin ticks sections and/or types page ranges (`12-40, 77`) and sees a live estimate (content pages, chunks, low-cost and author model calls, tokens, optional credits, cached chunks that are free, and pages over the cap). Nothing is generated until **Confirm & generate**.

**3. `process_document` – AI, in the teaching-flow order.**
1. Selected content pages are cut into chunks of up to `MAX_SECTION_CHARS`. At most `MAX_PAGES_PER_JOB` content pages are processed per job (the rest is reported as skipped).
2. **Low-cost model** (`ABACUS_CHEAP_MODEL`) extracts up to 20 cited facts, a topic and a summary per chunk. This is where most of the tokens go.
3. **Author model** (`ABACUS_AUTHOR_MODEL`) plans the course from a compact digest (one line per chunk, no page text) into the six-phase type-rating framework: Preflight → Power and Propulsion → Air, Ice and Pressure → Moving Parts and Avionics → Limitations, Performance and Memory Items → Single-Pilot Resource Management. Units do not follow the manual order. At most `MAX_LESSONS_PER_JOB` lessons (≈1 per 10 content pages).
4. **Author model** writes each lesson from its facts plus a short excerpt (`MAX_AUTHOR_SOURCE_CHARS`): short concept cards (kicker `CODE · CATEGORY`, headline, **bold** key figures, optional callout) interleaved with True or false, Choose one, Select all that apply, Scenario (Phase/item tags + "What do you do?"), Match the pairs, and unit-test questions. Every answer shows "✓ Correct / Why it works:" with the cited source.
5. Validation drops any card/question without a valid page citation, explanation, or well-formed answer.
6. **No page images by default.** A figure is attached only when the lesson model points one card at a real figure page of that lesson (a schematic), at most one per lesson. "Find it on the schematic" questions are built from component labels printed in the figure (PDF text layer), so no image is sent to an AI model. Only with `ENABLE_VISION_HOTSPOTS=true` is a vision model asked to label figures that have no usable text labels. The admin can still add any page as a figure and draw hotspots by hand.
7. Every model result is cached in the `llm_cache` table, keyed by document hash + pages + prompt version + model. Re-running a job, or regenerating a course with the same selection, re-uses the cached results instead of paying again.
8. The result is a DRAFT course. Admin › Courses › Review/edit: edit/reorder/delete units (incl. their stage), lessons, cards, questions (JSON editor incl. explanations and citations), draw/adjust hotspots, add figures from any page, regenerate a lesson, preview as learner, Publish/Unpublish. **Regenerate course (new draft)** creates a new draft course from the same manual and selection and leaves the existing course untouched. **Remove page images from cards** clears figures from the cards of an older course (figures used by "find it on the schematic" questions stay).

### Generation cost
Typical numbers for the 499-page Cessna 172S Information Manual (local analysis, default selection): 448 content pages, 28 blank, 23 boilerplate; the default selection (without supplements and servicing) is 189 content pages → 27 low-cost calls (~110k tokens) + 20 author calls (~115k tokens), versus ~385k author-model tokens to send the whole manual to the strong model. A 1,000+ page manual is bounded by `MAX_PAGES_PER_JOB` and `MAX_LESSONS_PER_JOB` per job; generate it in several passes (different sections) if needed.

| Var | Default | Purpose |
|---|---|---|
| `ABACUS_CHEAP_MODEL` | `gpt-4o-mini` | per-chunk fact extraction (most tokens) |
| `ABACUS_AUTHOR_MODEL` | `ABACUS_TEXT_MODEL` | course plan + lesson writing only |
| `MAX_PAGES_PER_JOB` | `400` | content pages per generation job (hard cap) |
| `MAX_LESSONS_PER_JOB` | `40` | author-model lesson calls per job |
| `MAX_SECTION_CHARS` | `16000` | source characters per low-cost extraction call |
| `MAX_AUTHOR_SOURCE_CHARS` | `3000` | raw excerpt sent with the facts to the author model |
| `OCR_ENABLED`, `OCR_MAX_PAGES` | `true`, `300` | local Tesseract OCR, only for pages without a text layer |
| `ENABLE_VISION_HOTSPOTS` | `false` | allow sending figure images to a vision model |
| `CREDITS_PER_1M_CHEAP`, `CREDITS_PER_1M_AUTHOR` | `0` | optional: credits per 1M tokens, to show a credit figure in the estimate (0 = tokens only) |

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
| `ABACUS_CHEAP_MODEL`, `ABACUS_AUTHOR_MODEL`, `MAX_*`, `OCR_*`, `ENABLE_VISION_HOTSPOTS` | generation cost controls, see "Generation cost" |
| `MOCK_LLM` | **testing only** – deterministic offline generator that copies manual sentences. Never enable in production. |
| `APP_PORT` | host port (default 8000) |
| `IMAGE_TAG` | GHCR image tag to deploy (default `latest`; or a short SHA / branch name) |

## Users
Invite only. Admin › Users: create accounts with a temporary password, reset passwords, enable/disable, change role (`user`/`admin`). No email service.

## Tests
Offline unit tests (no database or LLM needed): `pip install pytest && python3 -m pytest -q tests`.
For an end-to-end run without spending credits, start the app and worker with `MOCK_LLM=true` and upload a PDF.

### Importing a seed course
The included CJ4 course JSON can be imported as a **draft** for admin review:
```bash
docker compose exec app python -m app.import_course
```
The importer validates the six-phase structure, stores the course, units, lessons, cards, and multiple-choice quizzes, and is idempotent for identical JSON content. It retains each item's POH reference; references without a page number are marked for citation verification. The JSON path may also be supplied as an argument to `python -m app.import_course`.

## Known limitations
- Tested with real Abacus.AI calls: course generation from an FAA handbook excerpt and from a 64-page excerpt of the Pilatus PC-12/47E PIM, and the manual finder (abacus provider) for a Cessna 172S and a Pilatus PC-12 NG. The DuckDuckGo provider could not be verified from the development machine (its IP was blocked); Brave and Tavily were not tested (no keys).
- Very large manuals (1,000+ pages): the local analysis reads every page (a few minutes; OCR only where needed), but generation is limited to the selected sections and capped per job.
- Token estimates are approximate; actual usage is shown in the job message after generation.
- Figure detection is heuristic; admins can add any page as a figure.
- The review editor edits item content as JSON (functional, not polished).
- All lessons are open; learners can take them in any order.

## Future ideas
Clickable citations deep-linking into an embedded PDF viewer (data already stored: `/files/doc/{id}#page=N` links exist), email-based password resets, richer WYSIWYG editor, per-unit analytics, spaced repetition.

## v0.3.0 — Docling conversion, cheaper generation, type-rating format

- **Conversion:** `CONVERTER=auto|docling|pymupdf`. Docling turns the PDF into Markdown with tables. It is cached per file sha256 and runs in the worker with progress shown. If Docling is missing or fails, conversion falls back to PyMuPDF plus local tesseract OCR. Other settings: `DOCLING_OCR`, `DOCLING_TABLE_MODE`, `DOCLING_THREADS`, `DOCLING_BATCH_PAGES`, `DOCLING_ARTIFACTS_PATH`.
- **Build:** `docker build --build-arg WITH_DOCLING=1 .` includes Docling, with the models downloaded at build time. The default `WITH_DOCLING=0` is a slim image that uses the fallback. `docker-compose.build.yml` defaults to `WITH_DOCLING=1`.
- **Resources:** expect roughly 2–4 GB+ RAM while converting. Set this with `WORKER_MEM_LIMIT` (default 4g) and `WORKER_CPUS` (default 2).
- **Splitting:** bookmarks → Docling headings → GAMA/ATA "SECTION n" → size. Admins can preview each section's Markdown before paying.
- **Non-AI facts:** speeds, weights, fuel and engine limits are extracted with page and section. Numeric quiz questions come from templates (`origin: template`) and are never invented.
- **Cost:** stage 1 is one strong-model call that builds the outline. In stage 2 the admin picks which lessons to generate with the cheap model. Each call gets only its own section Markdown plus facts, capped by `MAX_CALL_INPUT_TOKENS`. Output is compact JSON, results are cached by content hash, and the hard cap `JOB_BUDGET_TOKENS` pauses the job; Resume continues it. `REVIEW_PASS` turns on the optional review pass. No images are sent to the LLM.
- **Course format:** follows a type-rating style (phases → units → lessons of up to 19 cards). Card types: info cards with callouts, TF, choose-one, select-all, scenarios (A/B/C), match, find-on-schematic, and a final review question. Units are adapted to the aircraft class.
- **Remote worker:** run `docker-compose.worker.yml` on another Portainer host. Give it the same `DATABASE_URL` (reachable from that host), `APP_URL` pointing to the web app, and a shared `WORKER_TOKEN` set on both sides. Files move over `/api/worker/file`, or you can mount a shared volume instead.

## v0.4.0 — Six-phase generation and CJ4 seed import

- POH uploads now use the standard six-phase outline framework and source-grounded lesson-card/quiz generation.
- `python -m app.import_course` imports the included CJ4 JSON as an idempotent draft for admin review.
