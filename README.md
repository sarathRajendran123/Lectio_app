# Lectio — course alignment workbench

An improved implementation of the supplied FastAPI / Streamlit / LangGraph project (implementation revision 2). It audits four educational alignment dimensions, links findings to uploaded sources, generates reviewable drafts, and preserves lecturer decisions. The supplied Lectio exposé informed this implementation; see `docs/REQUIREMENTS_TRACEABILITY.md`.

**Status:** local end-to-end workflow tested. This is a research prototype with substantial hardening, not a certified production release. Generation now goes through OpenRouter and embeddings use multilingual BGE-M3; see `docs/COST_AND_MODELS.md` and `docs/VERIFICATION.md` for what has and has not been verified. Local API, SQL vector retrieval, browser interactions and the installed dependency set were verified. See `docs/VERIFICATION.md` for exact results and remaining limits.

## Quick start — no API key or Docker required

Use Python 3.11 or 3.12. From this directory:

```bash
python -m venv .venv
```

Activate it on Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Or on macOS/Linux:

```bash
source .venv/bin/activate
```

Then:

```bash
python -m pip install -r requirements-local.txt
python scripts/setup_local.py
python scripts/run_local.py
```

Open **http://127.0.0.1:8501**. Sign in as `admin@example.org` with the generated `ADMIN_PASSWORD` stored in your private `.env`. API documentation: http://127.0.0.1:8000/docs. Stop both services with Ctrl+C.

This mode stores data in `data/lectio.db` and uploads in `data/uploads`. It uses deterministic source extraction, lexical hash-vector retrieval and visibly labelled draft templates. **No LLM inference takes place in local_test mode.** It is intended for demonstrations, regression tests and development; do not use its scores to claim AI research results.

`setup_local.py` never overwrites an existing `.env`. To switch configurations, back up your current configuration and data first. No original credentials, Git history, generated test database or uploaded source files are included in this deliverable.

## Lecturer workflow

The sidebar has a course picker and five pages: **Home**, **1 · Documents**, **2 · Audit**, **3 · Drafts** and **Course setup** (plus **Admin** for admins and department heads).

1. **Home** shows the three steps and where the course stands. Create a course there.
2. **1 · Documents**: upload files with their type and wait until each is ready. Press **Review this file** on any file: Lectio checks that one file against the course plan and lists where it falls short, why (with the passages it read) and whether new content would fix it. Points that need new content have a **Draft a …** button.
3. **2 · Audit**: press **Run audit**. The four checking agents report to the Course Director, cross-check each other's serious findings, and the drafting agent writes fixes. **What to fix** lists every finding with its evidence; **How the agents worked it out** shows the messages the agents sent each other.
4. **3 · Drafts**: approve, edit or reject drafts, write a new one, and apply approved drafts to the course model. Your uploaded files never change.
5. **Course setup**: the course intent (goals, intended Bloom levels, audience) and the structure Lectio read from your files (objectives, weeks, assessments). Correct anything that was read wrongly, then audit again.

Supported formats: PDF, DOCX, PPTX, Markdown, UTF-8 TXT, VTT. Corrupt/encrypted PDFs and invalid or active Office archives fail safely. OCR needs the optional Python `pytesseract` package and a Tesseract executable; empty scans without successful OCR remain errors.

## Explicit demo dataset

With the local API running, in another activated terminal:

```bash
python scripts/seed_demo.py
```

The sample is clearly named and contains an intentional missing graph-traversal teaching section. It is synthetic and must not be described as a real university evaluation corpus. Nothing is seeded automatically.

## Live deployment configuration

Copy `.env.example` to a private `.env` and set fresh database and JWT secrets, an optional bootstrap admin password (at least 12 characters), and `OPENROUTER_API_KEY`. Set `RUNTIME_MODE=live`. `OPENROUTER_MODEL` defaults to the free `nvidia/nemotron-3.5-super-vl:free`; free models are rate-limited and can be withdrawn, so check <https://openrouter.ai/models> and override if needed. Set `ARTIFACT_STORAGE_PATH=/app/uploads` for the supplied Docker volume.

```bash
docker compose up --build
```

The live stack is PostgreSQL, multilingual BGE-M3 embeddings (German + English), transactional SQL vector storage, BM25, a multilingual cross-encoder reranker, LangGraph and OpenRouter. Model weights download once into the `hf_cache` volume. Changing `EMBEDDING_MODEL` makes stored vectors stale (they are ignored, not mixed): run `python scripts/reembed.py` once. ChromaDB was removed from the supported runtime because the audited release had four advisories without listed fixes. Source text and vectors now commit together in the existing database; retrieval enforces course ownership and source status. API keys are never shown by system status. Docker Compose binds services to loopback. Live model output is parsed and schema-checked; citations are restricted to retrieved sources. A valid citation proves source identity, not claim entailment: lecturers must still verify conclusions.

Audit percentages are heuristic evidence indicators, not measurements of teaching quality or proof that an outcome is absent. Changes to source files, chunking, retrieval, or scoring can change results; compare the underlying evidence, not just percentages between runs. A model review can fail independently of the heuristic checks, and a check may be unscorable when supporting material is missing. Correcting code does not retroactively alter an existing audit report.

Use **one API worker** for this prototype's in-process scheduler and restart recovery. Audit admission uses database locks, but dispatch/cancellation/restart recovery remain local to an API worker. Multi-instance deployment still requires a durable external job queue before use. Use a reverse proxy with TLS, bounded request bodies (including chunked requests), authentication rate limits and network isolation before any public deployment. Refresh/revoke behaviour and deployment dependencies need a release security review.

Existing databases: the changes reuse existing ORM tables; portable JSON compiles to PostgreSQL JSONB. Startup creates missing tables but is not a schema-migration system. Back up existing data; run a PostgreSQL migration rehearsal before deployment. Current access policy is admin-global and course-owner for other roles; department-wide sharing must be explicitly modelled before enabling it.

## Paperclip and evaluation

Paperclip is the outer layer: a Paperclip company whose Course Director agent runs Lectio audits as governed tasks and hands each one to the lecturer for review. Set-up (`scripts/paperclip_setup.py`), what was verified and what was not: `docs/PAPERCLIP.md`. The inner LangGraph workflow is unchanged.

See `docs/EVALUATION.md` for labelling and metric collection. Run `python scripts/evaluate.py reviewed-data.csv` to calculate precision, recall, acceptance rate and instructor quality from real labels. No research measurements have been fabricated.

## Checks

```bash
python -m pytest -q          # set LECTIO_SKIP_MODEL_TESTS=1 to skip the real-model German retrieval tests
python -m compileall -q backend frontend scripts
python scripts/check_local_integration.py
```

For real browser QA, install `requirements-qa.txt`, run `python -m playwright install chromium`, then `python scripts/check_browser.py`. Screenshots remain in disposable `data/`, not in the delivered archive.

The last command requires `.env`, starts a localhost API, creates an explicit `UI-SMOKE` fixture, runs Streamlit AppTest over every page and stops its API process. It is a functional screen test. The separate browser script checks login, generation, approval and a fresh mobile session; it is not a full screen-reader/accessibility audit. Use it against a disposable development database only.

Documentation: baseline assessment, requirements matrix, verification results, known limitations and research evaluation protocol are in `docs/`.

## Live inference without a neural-model download

OpenRouter is configured with a private `OPENROUTER_API_KEY` and an
`OPENROUTER_MODEL` in `.env`. Live requests can incur charges and send selected
course excerpts to the configured provider. Use course material only with the
appropriate permission; do not commit or share `.env`.

In live mode, German-looking objectives in the metadata-content audit may use
one additional model request to create an English search query. Both original
and translated wording are searched, and the generated wording is shown for
lecturer review. It is a search aid, not source evidence or a verified
translation. A failed translation is flagged as needing review. Local test mode
does not call a model. This heuristic does not support all languages or ensure
cross-language coverage; real-course evaluation remains necessary.

To verify real OpenRouter generation while using the lightweight local retrieval path, install `requirements-local.txt` and configure:

```dotenv
RUNTIME_MODE=live
RETRIEVAL_BACKEND=lexical
OPENROUTER_API_KEY=<your private OpenRouter key>
OPENROUTER_MODEL=<an available model>
```

Run `python scripts/verify_live.py`. It requires actual provider inference and strict source quotations; it refuses local_test mode. This lexical retrieval option is explicitly identified and does not claim neural semantics. Use `RETRIEVAL_BACKEND=neural` with `requirements.txt` for BGE-M3 and semantic boundary detection. On CPU-only machines install CPU PyTorch first to avoid CUDA downloads, as the backend Dockerfile does.

Configured variants can be supplied as `OPENROUTER_MODEL_VARIANTS=["model-a","model-b"]`; only allow-listed models may be selected in the UI. Model availability is checked separately; configuring a name does not verify it.

## Screenshots

`docs/screenshots/` holds current views of the interface (login, dashboard, documents, alignment reports with projected scores, approval center, course workbench), taken on the demo course from `datasets/en_algorithms`.

