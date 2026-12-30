# Tasks

Status: Done, In progress, Open. Update this file with every change (see `Rules.md`).

## Done
| Area | Task |
|---|---|
| Ingestion | Parsers for PDF, DOCX, PPTX, MD, TXT, VTT with safety limits; headings kept with their text |
| Retrieval | BGE-M3 embeddings, BM25, multilingual reranker; embedding cache; stale-vector guard; `scripts/reembed.py` |
| LLM | OpenRouter client, validated-result cache, one fallback, daily-quota handling, reasoning hint |
| Course model | Outcome and schedule extraction in English and German; derived outcomes when none are stated |
| Audit | Four dimensions; concurrent model reviews; confirmations separated from problems; unverifiable findings dropped |
| Scores | "Not assessable" with a reason instead of "Unknown"; excluded from averages |
| Drafts | Automatic drafts for the worst gaps (capped); model findings that need an objective or an assessment get draftable types; no duplicate drafts |
| Projection | Projected scores from approved drafts, shown on Alignment Reports |
| Frontend | Page speed fix (`localhost`, connection reuse, short read cache); larger type |
| Study tooling | Issue sheet, blind export of findings and drafts, precision / recall / F1 per dimension, rater agreement, draft ratings (`scripts/study.py`); no study run yet |
| Experiments | Runner with one isolated server per condition, ablation spec, comparison report (`scripts/run_experiment.py`); run in test mode only |
| Drafts | Built from the objective's wording, grounded in teaching material only, written in the course's language (2026-11-16) |
| Drafts | One draft per distinct objective or topic with a gap, cap 20 per audit (was 4), four written at a time (2026-11-16; test mode and mocks only) |
| Upload and reports | Several files per upload with a type guessed from the name (German and English); report pages read the nested findings, show assessment statistics and every check's real reason; admin can set a new password (lifts a lockout) (2026-11-18) |
| Upload | Wrong file types caught: default "slides", numbered files guessed as slides, type can be changed after upload, pre-check before an audit, "Not checked" with a reason instead of 0% when slides or a transcript are missing (2026-12-08) |
| Navigation | Four steps in the sidebar (1. Upload files, 2. Run check, 3. Results, 4. Improve), every other page under More with a plain name; Results shows scores, every objective with how it was found and its source file, and a findings board where each check agent's findings can be answered and the answers are remembered as rules; Improve shows each draft's effect on the scores before approval (2026-12-08; test mode and Docker, not in a real browser) |
| Upload | File type judged from the file's text (page layout, repeated footer, course-description words, numbered tasks and points, time stamps; German and English); a file whose text disagrees with its type gets a note and a "Use ..." button on 1. Upload files and a warning on 2. Run check; never changed without a click (2026-12-08) |
| Admin | Admin can delete a course from Admin Panel, Courses tab (two clicks); refused while an audit is running or paused; uploaded files removed from disk (2026-12-08) |
| Team branch | `testing` merged locally (13 commits); one integration fix; review findings in `DEVELOPMENT_PROGRESS.md` (2026-11-18) |
| Paperclip | Real Paperclip (2026.1117.0) as the outer layer: company, goal, Course Director on the process adapter, audit tasks handed to the lecturer through a human-only confirmation; `scripts/paperclip_setup.py`; three defects of the adapter found by the first real run and fixed (2026-11-20; Lectio in test mode) |
| Retrieval speed | Each course's passages and vectors read once and reused until the course changes; cosine search with numpy; reranker scores reused (2026-11-16) |
| Live model | claude-sonnet-5.5 with gpt-6.1-terra as fallback, chosen after a three-model comparison on the real course (2026-11-16) |
| Model review | Searches every listed objective instead of the first three and names searches that found nothing (2026-12-30) |
| Search cut-off | An objective whose passages the reranker all dropped is scored on the closest ones and reported as "unclear, please check"; the model review gets them too (2026-12-30; checked live on two small courses, one false alarm is milder but not gone) |
| Course build | Uploads that finish together no longer save the exam questions twice; existing copies are removed at the next audit start (2026-12-30) |
| Audit start | No longer holds the database lock while the model is asked, which cost 15 seconds and a trace event (2026-12-30) |
| Slide and exam layout | Page footers and agenda slides are no planned content, every bullet is a point of its own, the title of an exam is no question, exam findings quote their question, "discuss" is a soft skill only for one's own results (2026-12-30) |
| Live feedback | Provisional check of text being edited (level, objectives, evidence, uncertainty) in the Approval Center and the workbench; rules only |
| Creation | Slide-outline drafts; brief, standard and detailed variants (2026-11-14; test mode only) |
| Lecturer control | Pause, change intent or rules, continue a running audit; pause limit (2026-11-14) |
| Log analysis | Goal propagation, delegation, traceability and quality-loop indicators per run, lecturer decisions per course (`scripts/analyse_trace.py`) |
| Defect suite | 28 broken files and three courses with planted misalignments (`scripts/run_defect_suite.py`); seven defects found and fixed; all 13 planted defects found, no finding on the aligned course (test mode) |
| Load test | `scripts/load_test.py`; 20 simulated users on one process and SQLite without errors |
| Quality | 292 tests passing (416 on SQLite, 2026-11-18); live provider and German retrieval checks recorded |
| Safety tests | Every endpoint checked for login and course isolation; approval transitions; parallel audit starts and applies; upload and model-output fuzzing; injected instructions in a document; cancel; restart recovery (`tests/test_phase2_resilience.py`, `tests/test_phase2_access.py`) |
| Interface | Five pages in working order (Home, Documents, Audit, Drafts, Course setup); knowledge graph, analytics and workbench pages removed (supervisor feedback, 2026-12-08) |
| File review | "Review this file" on the Documents page: per-file points with why, evidence and a draft button; model review in live mode (2026-12-08) |
| Agent communication | Agents send each other messages in the trace; cross-check of serious findings; conversation view on the Audit page (2026-12-08) |
| Docs | PRD, Architecture, Design, Rules, Memory, Tasks, roadmap, progress, security checklist, testing report, schema, release checklist |

## Open
| Priority | Task | Notes |
|---|---|---|
| High | Verify `docker compose up --build` in live mode | built and run end to end in test mode on 2026-11-13; live mode (models, provider) not run |
| Done 2026-11-13 | PostgreSQL rehearsal | whole suite passes on PostgreSQL 15 (299); three defects found and fixed |
| High | First run of `.github/workflows/ci.yml` | written without access to GitHub Actions |
| High | Evaluation with real MAAI course materials | labels and metrics: `docs/EVALUATION.md` |
| High | Run the file review and the cross-check once in live mode on the team's machine before 13 Jan | only test mode verified (2026-12-08) |
| High | Run the Paperclip set-up on the team's Windows machine with Lectio in live mode, before the December meeting | done here on Linux in test mode (2026-11-20); steps in `docs/PAPERCLIP.md` |
| High | Record the supervisor's confirmation that option B meets the exposé | `docs/PAPERCLIP.md`, last section |
| Low | Paperclip in `authenticated` mode with a board key; scheduled audits through Paperclip routines | not needed for a local demo |
| Medium | Durable job queue for multi-instance deployment | scheduler is single-worker; restart recovery assumes one backend process |
| Medium | Injection test against a live model | only run in test mode and with a stand-in model so far |
| Medium | Real migration system (Alembic) | needs approval for a new dependency; schema file now complete and checked by a test |
| High | Lecturer judgement of the findings on the MWI Deep Learning course | 17 objectives, 15 findings without a model; `scripts/study.py` can export the sheets |
| Done 2026-11-16 | Search speed on large courses | course cache: the MWI audit without a model took 142 s instead of 516 s; live audit time with 20 drafts not measured yet |
| Medium | Slide titles with a leading "I" (e.g. "I Part 1 Context Engineering") in "taught but not in the manual" findings | seen on the MWI course on 2026-11-16; probably a bullet glyph read as a letter; not investigated |
| Partly done 2026-11-18 | Chunk slides per slide instead of per bullet | 3,121 passages for 13 decks; needs re-embedding |
| Medium | Coverage score across languages | the 30 % word-overlap share penalises German objectives against English slides; decide with real labels, not by tuning |
| High | Defect courses written independently of the fixes | the current three were used to develop the fixes, so their perfect result is weak evidence |
| Medium | Paraphrased exam questions reported as weakly supported in test mode | word-overlap search; check with the embedding search |
| Medium | Remove or route `services/llm_provider.py` through `OpenRouterChat` | found in the team-branch review; unused, references settings that do not exist |
| Medium | One model call for all German objective translations instead of one per objective | found in the team-branch review |
| Medium | Check the quality gate's new hard fail on low word overlap with real drafts | found in the team-branch review |
| Medium | "A new user cannot log in" as the user saw it | not reproduced on SQLite, PostgreSQL or the login page; confirm password and admin reset added |
| Medium | Draft for "tested below the stated level" findings | finding type exists; no draft handler yet |
| Medium | Draft generation for model findings that are not about objectives or assessments | none have a handler yet |
| Medium | Accessibility audit with a screen reader | colour contrast measured and fixed (2026-11-13); screen reader and keyboard not tested |
| Medium | Live ablation run (`run_experiment.py --live`) | spends provider quota; needed to see the effect of lecturer rules and gate retries |
| Low | Emergent-behaviour study on real logs | tooling exists (2026-11-14); needs logs from live runs and a case study of two or three chains |
| Low | Optional dark mode in the simple style | a heavier redesign was rejected |

## Ideas not committed to
Side-by-side comparison of two model variants on the same findings; export to PDF; per-course budgets.
