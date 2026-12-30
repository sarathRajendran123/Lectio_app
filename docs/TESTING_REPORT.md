# Testing report

Run on 2026-11-05 on Windows, Python 3.13, SQLite, `RUNTIME_MODE=local_test` for the automated suite.

```
python -m pytest -q
60 passed, 1 skipped in 86 s
```

## Results by file
| File | Tests | What it covers |
|---|---|---|
| `test_agents.py` | 6 | director routing, live-review evidence rules, concurrent reviews called once each, confirmations separated from gaps, evaluation maths |
| `test_completion.py` | 8 | schema and quotation validation, broker, Paperclip contract, finding decisions, SQL vector isolation, apply-requires-approval |
| `test_formats.py` | 3 | PDF, Office and empty files; missing evidence is not a pass; encrypted PDF rejected |
| `test_german_retrieval.py` | 3 | real `BAAI/bge-m3` and the multilingual reranker: German to German, German to English, rerank (needs the models; `LECTIO_SKIP_MODEL_TESTS=1` skips offline) |
| `test_journey.py` | 2 | full lecturer journey: upload, extract, audit, generate, revise, approve, export; reviewed extraction and clusters |
| `test_llm_cost.py` | 14 | cache reuse, invalid output never cached, single fallback, quota stop, reasoning hint, embedding cache, stale-vector guard, draft cap |
| `test_multilingual_model.py` | 6 | German extraction, outcome derivation, no unexplained "unknown", client speed-ups, heading chunks |
| `test_postgres_regressions.py` | 4 (1 skipped) | PostgreSQL column and audit-log regressions; the skipped test needs `LECTIO_TEST_POSTGRES_DSN` |
| `test_projection.py` | 8 | gap checks per draft, cognitive-level rule, cap and formula, end-to-end projection after approval |
| `test_security.py` | 7 | untrusted Office and paths, hard limits, citation rejection, course isolation, upload errors, failed-login counter and logout, object isolation |

## Live and real-model checks (not part of the default suite)
| Date | Check | Result |
|---|---|---|
| 2026-11-03 | `scripts/verify_live.py` against OpenRouter | passed (schema-valid draft, citation checked) |
| 2026-11-03 | German retrieval with real models | 3 passed |
| 2026-11-03 | English and German datasets end to end | scores for all four dimensions; first run exposed three defects (below) |
| 2026-11-04 | English dataset after fixes | 4 of 4 live reviews; 3 min 49 s; scores 71 / 64 / 67 / 57% |
| 2026-11-04 | Automatic drafts and projection | 4 drafts; identical re-audit: 0 tokens, no duplicates; 64% to 75% projected |
| 2026-11-05 | Every page renders (Streamlit app test) | no exceptions |

## Failures found by live runs and fixed (each has a regression test)
1. Truncated JSON from a token cap that was too low: cap raised, truncation detected and reported.
2. Invented entity IDs and evidence IDs discarded a whole review: now dropped individually.
3. Rate limits and free-quota exhaustion: one paused second pass; daily limit stops at once with a message.
4. A failed model review erased rule-based findings: now isolated.
5. A duplicate-submission bug in concurrent reviews, found by its own test.
6. A single minor finding projecting 100%: capped at 95% and shared over at least three warning weights.
7. First version let one draft close three level gaps: limited to one.
8. `localhost` costing about 2 s per request: rewritten to `127.0.0.1`.

## Not tested
Docker image build and `docker compose up`; PostgreSQL deployment (one test skipped); external Paperclip; screen-reader accessibility; load; evaluation on real MAAI course data.

## How to run
```bash
python -m pytest -q                       # full suite (416 passed, 2 skipped on SQLite, 2026-11-18; 299 passed on PostgreSQL, 2026-11-13)
LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q   # skip the real-model tests
python scripts/verify_live.py             # needs OPENROUTER_API_KEY
python scripts/run_dataset.py datasets/en_algorithms   # against a running local API
```

## Update 2026-11-12 (Phase 1)

`python -m pytest -q`: **77 passed, 1 skipped** (about 85 s). New file `tests/test_phase1_governance.py` (17 tests): intent versioning and validation; intent on every audit event and hand-over; a changed intent reaching later runs while earlier runs keep theirs; intent and constraints in the model prompt; decisions becoming constraints, supersede, retire, general vs course scope; a rejected draft not passing again; gate scoring; gate retry with adjusted instructions, intent kept and model switched; retry limit and no false pass; failed generations recorded; per-model-call logging without prompt text or secrets; trace order, linkage and hash-chain verification; ORM, SQL and tamper detection; briefing in plain language; per-finding and per-draft trace.
Failures found while writing them and fixed: gate relevance compared singular and plural words as different (now 5-letter stems); a test assumed one start event per director task.

## Update 2026-11-20 (Paperclip against a real server; throttle isolation)

Baseline 410 passed, 1 failed, 6 skipped (`LECTIO_SKIP_MODEL_TESTS=1`, Linux, Python 3.13). After: **421 passed, 6 skipped** (186 s).

| Test | What it shows |
|---|---|
| `test_paperclip.py` (10) | the task is read from the run record; checkout accepts a task already `in_progress`; a finished audit gets a human-only confirmation before `in_review`, with this run's scores only; a failed audit goes to `blocked` without a card; no task means no audit; a paused audit is waited for; an audit over budget is cancelled and handed over once; an expired Lectio session is renewed and the call repeated; a fixed expired token is not retried; the set-up keeps the password in a secret and gives Paperclip more time than the audit |
| `test_user_accounts.py` (+1) | the 31st login attempt within a minute is refused (429) |

Changed tests (assumptions outdated, each for a stated reason):
- `test_paperclip_checkout_and_human_handoff_contract` (`test_completion.py`): a handover is now four calls, not three. The real Paperclip refuses `in_review` without a review path, so the confirmation call comes before the status change.
- `tests/conftest.py`: an autouse fixture empties the login throttle's window before each test. Without it, `test_only_an_admin_can_set_another_users_password` failed whenever the earlier tests made 30 logins within a minute (fast machines); no test or threshold was relaxed.

Run against a real Paperclip 2026.1117.0 and Lectio in test mode: see `docs/PAPERCLIP.md` (Verification). Not run: Lectio in live mode under Paperclip; Windows.

## Update 2026-11-18 (team branch merged; upload, reports, login, reasons)

Baseline 332 passed, 2 skipped (before the merge). After merging `testing` and the fixes: **416 passed, 2 skipped** on SQLite (344 s). The merge brought the team's new tests; the first full run after the merge had 1 failure (412 passed), explained below.

| Test | What it shows |
|---|---|
| `test_user_accounts.py` (6) | a user an admin creates (each role, mixed-case email) logs in and lists courses; an admin's new password works, lifts a lockout after five failed logins and ends old sessions; a lecturer cannot set another user's password |
| `test_report_reasons.py` (6) | a German course without an exam gets the agent's own reason, never the generic text; the reason is read from the stored result including review and translation notices; checks marked for review keep their statistics unless there was nothing to score; the reports list and the report say which; the report page reads nested findings; file names suggest the type in German and English |
| `test_cross_language.py` (+1) | the translation call passes a validator; fenced JSON is accepted; unusable answers are rejected by it, so they are never cached |

Changed tests (assumptions outdated, each for a stated reason):
- `test_drafts_are_written_in_parallel_in_planned_order_each_with_its_own_model`: the team branch stopped automatic drafts for `clo_not_covered`, so the test uses `clo_not_assessed`; its fake draft is now a question, because an assessment draft without one fails the quality check and was retried. This was the one failure after the merge.
- `test_failed_translation_marks_result_needs_review`: its fake model call now accepts the `validate=` argument the call passes; the expectation is unchanged.
- `test_multilingual_model.py` still only checks that a reason exists. It passed while every reason was the generic fallback, which is why the nesting bug went unnoticed; the new tests check the actual wording.

Checked in a browser (test-mode server with the two sample courses and a German course without an exam): two files uploaded at once with their types guessed from German names (schedule, exam) and processed; the Content to Assessment tab shows the assessment table and the untested topics; checks without data show their reason; a create-user form with mismatched passwords is refused and a correct one creates a user who can log in. On the Docker stack (PostgreSQL, live mode): a newly created user logged in through the API and through the login page; the reports of course CA101 return their real reasons after the backend rebuild.

Defect suite on the merged code (`scripts/run_defect_suite.py`, test mode): 28 broken files, 0 with an unexpected outcome; clean course 0 findings; planted defects found 8 of 8 (English) and 5 of 5 (German), as before.

Not verified: the file dialog itself (files were handed to the page by a script); the login problem as the user saw it (not reproduced); the merged code in a live audit.

## Update 2026-11-16 (faster search, more drafts)

Baseline 329 passed, 2 skipped. After: **332 passed, 2 skipped** on SQLite (593 s; the suite took about 10 minutes both before and after the change on this machine, and the same two files took 67 s with the draft cap at 4 and at 20, so the cap is not the cause).

| Test | What it shows |
|---|---|
| the course cache reloads after the course changes | a second read is served from the cache; a new passage changes the fingerprint and is found |
| findings about the same objective get one draft | two checks about one objective give one planned draft, the merged id is recorded, the cap holds |
| drafts are written concurrently and keep their order | several drafts in flight at once; results in planned order |

Changed tests (assumptions outdated by the requested change, not to turn a failure green):
- `test_auto_generation_is_capped_and_spread_over_gap_types`: the default cap is now 20 (was 4), as the user asked; the spread rule is checked unchanged with a limit of 4.
- `test_vectors_from_another_embedding_model_are_ignored`: passages now come from the course cache, so the test supplies the cache instead of the database rows; the expectation (stale vectors ignored) is unchanged.
- `test_run_trace_is_ordered_linked_and_verifies`: `draft_plan` added to the known tool events, with a check that the planned drafts stay within the cap.

Found during the run and fixed: a direct call of the draft writer (without `run`) failed because the per-thread model holder did not exist yet (`test_a_weak_automatic_draft_is_reassigned_to_another_model`).

Defect suite: unchanged (no problems reported; clean course without findings; English and German planted defects found as before, 8 and 5). Real course without a model: audit 142 s instead of 516 s (`docs/DEVELOPMENT_PROGRESS.md`). Not run: a live audit with 20 drafts.

## Update 2026-11-16 (drafts aimed at the objective)

Baseline 324 passed, 2 skipped. After: **329 passed, 2 skipped** on SQLite.

| Test | What it shows |
|---|---|
| the course language is read from the stated objectives | German, English, too little text; the instruction sentence for each |
| a draft for an uncovered objective is built and searched from the objective in its language | search query is the objective; prompt holds the objective and its code; German instruction; German sentence frame for a German course; questions use the objective's own level |
| topic drafts search for the topic, unknown objectives fall back to the finding | exercise search for the week's topic; previous behaviour when the objective is not in the course |
| objective drafts rest on teaching material, not on the module manual | the search filter excludes syllabus and module manual |
| workbench drafts follow the language of the request | a German request gives the German instruction |

Changed expectation: `test_drafts_without_supporting_material_are_reported_as_such_not_as_a_provider_error` failed during the work because the focused search found the objective in the module manual and cited it; this was the circular evidence fixed above, not a test to adjust. It passes unchanged.

Live check: one audit of the MWI course, see `docs/DEVELOPMENT_PROGRESS.md`.

## Update 2026-11-16 (first live-model runs)

Baseline 323 passed, 2 skipped. After: **324 passed, 2 skipped** on SQLite.

| Test | What it shows |
|---|---|
| `test_the_model_is_asked_before_the_extraction_writes_anything` (new) | during the model call another writer gets through at once; run against the previous call order, the second writer waited 16.5 s and failed with "database is locked" |
| `test_extraction_uses_the_model_fallback_only_in_live_mode` (rewritten) | the same three cases for the new function `_model_levels`, which returns levels instead of changing objects |

First runs against a real model (three models, $0.224 in total): see `docs/DEVELOPMENT_PROGRESS.md`. Still open from them: drafts that ignore the objective's wording, drafts in English for a German course, about 9 s per search on a large course, remaining SQLite write contention.

## Update 2026-11-15 (first real course)

Baseline 319 passed, 2 skipped. After: **323 passed, 2 skipped** on SQLite (some earlier files gained tests too; 10 tests added in total).

| Test | What it shows |
|---|---|
| outcome paragraphs under competence headings are read sentence by sentence | German and English manuals in the real layout (written for the test, not the supervisor's text): line-end hyphens joined or kept correctly, a week-bound sentence and a document without a heading give nothing |
| a line-wise copy of a prose outcome is recognised as a duplicate | the table-cell copy and the same sentence again are dropped, other outcomes are not |
| a schedule table is read and ends at the first other line | German and English tables; a holiday row left out; numbered rows without a header are not a schedule |
| reranking changes the order but passages keep their similarity score | the reranker's score is kept in metadata; without reranking the order is the search order |

Found by the suite during the work: the first version of the prose rule glued a bullet list ("Students will be able to:" plus items) into one sentence and dropped the items, which broke three defect-suite tests; fixed before the final run.

Real course (`data/courses/MWI_DL`, not in the repository): see `docs/DEVELOPMENT_PROGRESS.md` for the before and after figures.

Not run: a language model; PostgreSQL.

## Update 2026-11-14 (four open defects from the defect suite)

Baseline 316 passed, 2 skipped. After: **319 passed, 2 skipped** on SQLite. `tests/test_defect_suite.py` now has 8 tests.

| Test | What it shows |
|---|---|
| every planted misalignment is found under the right name | English 8 of 8, German 5 of 5; the extra slide section as "taught outside metadata", the untaught question as "weak support", the too-low task as "level below objective" |
| findings name the question and only true extras remain | the three other findings per defective course are topics really missing from the exam or the slides |
| the aligned course raises no finding at all | 0 findings; every dimension at least as high as on the defective course |
| an exam is audited question by question | of two questions only the untaught one is reported, by number and with its text |
| text without words is refused and short real text is kept | a file of one repeated letter and a file of digits and symbols are refused with a reason; four German words are accepted |

Rewritten (their old assertions recorded the two known gaps, which are now closed): the "planted misalignments" and "aligned course" tests.

Not run: a live model; PostgreSQL; defect courses written independently of the fixes.

## Update 2026-11-14 (defect suite)

Baseline 311 passed, 2 skipped. After: **316 passed, 2 skipped** on SQLite. `tests/test_defect_suite.py`, 5 tests, on `datasets/defects/` (synthetic).

| Test | What it shows |
|---|---|
| topics the exam asks about are not reported as unassessed | none on the aligned course; on the defective courses only the topics truly missing from the exam, English and German |
| planted misalignments are found except the known gap | English 7 of 8, German 4 of 5; the miss (taught but not in the module manual) is asserted as a known limit |
| the aligned course scores higher and raises fewer findings | every dimension at least as high; the two remaining findings are of the two known kinds |
| a failed document shows a reason without paths or error class names | corrupt PDF and cue-less transcript through the API; the message function on a leaked path |
| every broken file has an acceptable outcome defined | guards the suite's own case list |

`scripts/run_defect_suite.py` run by hand: 28 broken files, none with an unexpected outcome.

Changed tests (their setup relied on findings that were false alarms): `test_projection_moves_only_after_approval_and_stays_below_verified_100` rejects a non-quiz draft first; `test_drafts_without_supporting_material_are_reported_as_such_not_as_a_provider_error` now uses a course without teaching material. Their assertions are unchanged.

Not run: the suite with a live model; PostgreSQL.

## Update 2026-11-14 (slide outlines, granularity, pause and resume, log analysis)

Baseline 297 passed, 2 skipped. After: **311 passed, 2 skipped** on SQLite. Not run on PostgreSQL (Docker was not running).

| Area | What the tests show |
|---|---|
| Slide outline | can be requested, is cited and pending; the gate names a missing outline structure; real outlines in English and German pass, a paragraph does not; cannot be applied to the course model |
| Granularity | brief and detailed variants get different numbers of passages and different instructions; level in title, response and trace; default unchanged; unknown level refused |
| Pause | a paused audit runs no step, keeps the course locked and blocks a second audit; an intent changed meanwhile is reloaded and steers the rest (intent findings appear); the trace shows paused, held, continued, resumed in order and verifies; wrong-state calls give 409 |
| Pause limits | a paused audit can be cancelled; one paused beyond the limit is stopped with a clear message and the course is free again; restart recovery closes a paused run |
| Log analysis | hand-built logs: full propagation, missing and foreign intent located, intent changed during a pause, no intent stated (not scored), step without assignment, agent outside the roster, finding without a decision, unretrieved evidence, wrong source agent, failed step, failed model call, repeated assignment, lecturer-side summary |
| Log analysis, real audit | through the API and the script: propagation at least 95 %, the only gap is the Course Director's first step, every recorded finding has an agent decision, no unretrieved evidence |

Both new endpoint pairs are covered by the every-endpoint login and isolation tests automatically.

Checked by hand: all 11 pages against a throwaway server; "Continue audit" clicked on a paused run; "Level of detail" and the slide-outline type present in the form.

Not run: any of this with a live model; PostgreSQL; a real browser.

## Update 2026-11-13 (PostgreSQL and Docker)

The suite now runs on PostgreSQL with `LECTIO_TEST_DATABASE_URL` (plus `LECTIO_TEST_POSTGRES_DSN` for the column-type test). Run against PostgreSQL 15 in Docker, created from `001_initial.sql`.

| Run | Result |
|---|---|
| PostgreSQL, before the fixes | 267 passed, 22 failed, 6 errors; a second attempt hung (lock wait, see below) |
| PostgreSQL, after the fixes | **299 passed**, nothing skipped |
| SQLite, after the fixes | **297 passed, 2 skipped** (the two tests that need PostgreSQL) |

| New test | What it shows |
|---|---|
| `test_task_ids_fit_their_columns` | the longest task-id formats fit `trace_events` and `draft_reviews` with headroom |
| `test_a_trace_write_waiting_on_another_transaction_gives_up_instead_of_hanging` | PostgreSQL only: a second writer of a chain gives up within seconds instead of waiting forever |
| `test_an_audit_still_completes_when_debug_turns_on_sql_echo` | with `DEBUG=true` an audit finishes; without the fix it ends as failed ("Extra data") |
| `test_drafts_without_supporting_material_are_reported_as_such_not_as_a_provider_error` | German course in test mode: the run says no supporting passage was found, not to check an API key |

Changed test: the two tamper tests remove the trace triggers with the statement for the engine in use (they used SQLite syntax).

Docker, checked by hand in test mode: both images build; stack starts; both sample courses upload and audit; `scripts/check_ui.py` passes all 11 pages against the Docker API; traces verify; PostgreSQL refuses a direct trace UPDATE.

Not run: the stack in live mode; the CI workflow on GitHub.

## Update 2026-11-13 (Phase 4: schema file, contrast, closing run)

Baseline 292 passed, 1 skipped. After: **294 passed, 1 skipped**.

| Test | What it shows |
|---|---|
| `test_every_orm_table_and_column_is_in_the_postgres_schema_file` | every ORM table and column appears in `001_initial.sql`; runs without PostgreSQL; failed against the previous file (seven tables missing) |
| `test_text_colours_meet_wcag_aa_contrast` | white text on every Bloom badge, body and grey label text, and button text reach 4.5:1; the focus ring reaches 3:1 |

Not run: the schema file on PostgreSQL; a screen reader or keyboard-only check.

## Update 2026-11-13 (Phase 4: live alignment feedback, load test)

Baseline 280 passed, 1 skipped. After: **292 passed, 1 skipped**. `tests/test_draft_feedback.py`, 11 tests, all in test mode (verb rules and word-overlap search, no model).

| Area | What the tests show |
|---|---|
| Labelling | the answer is marked provisional, says no model was used and that it is not an audit result; every finding states its uncertainty |
| Evidence | a task on a taught topic returns the matching slide passage; only passages of this course are returned; an untaught topic is "insufficient evidence", with no passage |
| Level | below the intended level: warning; at the level: nothing; above: note; no verb recognised: "unclear", never a guess |
| Objectives (German) | a task below the level of its selected objective is flagged; the objective a task addresses is found without being selected; none found is said so |
| New objective | near-duplicate of an existing one, not matched by an exam task, outside the levels of the course intent |
| Empty course | three "not checked" reasons and no finding |
| Side effects | no draft, report or objective changes; the trace holds a fingerprint, not the text, and still verifies |
| Robustness | works during a running audit; too short, too long, unknown type or level, or an objective of another course: 422 |

Also: the new endpoint is part of the every-endpoint login and isolation tests; one test checks the load statistics (it found an off-by-one in the percentile, fixed before the recorded runs).

Checked by hand: both new buttons clicked through Streamlit's test harness against a throwaway server; `scripts/load_test.py` with 5 and 20 users (figures in `docs/DEVELOPMENT_PROGRESS.md`).

Not run: the feedback in live mode; the pages in a real browser; `.github/workflows/ci.yml`; the suite on PostgreSQL.

## Update 2026-11-13 (Phase 3, items 12 and 13: experiment runner)

Baseline 256 passed, 1 skipped. After: **280 passed, 1 skipped** (322 s). `tests/test_experiment.py`, 24 tests. Measurements in the unit tests are made up to check arithmetic.

| Area | What the tests show |
|---|---|
| Spec | the bundled spec is valid; ten malformed specs are refused; a spec cannot change secrets, database, storage, mode or the trace (8 settings tried) |
| Finding identity | the same finding is recognised in another run despite new ids and scores; different documents, dimensions, objective numbers or German verbs stay different |
| Comparison | means, stability, overlap, findings only in one condition and score changes match a hand-computed example; no change is invented for a dimension that was not assessed |
| Honesty | one run cannot show stability (n/a); failed runs are counted and listed; the report states test mode and that it does not judge correctness |
| Real run | two conditions, two runs each, on separate servers: all finish, identical runs give identical findings, trace valid, no model call, the left-out transcript removes the delivery findings, no credential in the saved results |

Also run by hand: the seven-condition spec (14 audits), results in `experiments/results/ablation_test_mode/`.

Not run: any experiment with `--live`; more than one course.

## Update 2026-11-13 (Phase 3, item 11: study pipeline)

Baseline 236 passed, 1 skipped. After: **256 passed, 1 skipped**. `tests/test_study_eval.py`, 20 tests. Every label in these tests is made up to check arithmetic.

| Area | What the tests show |
|---|---|
| Precision, recall, F1 | match a hand-computed example per dimension and in total; two findings for one issue count once for recall |
| Undefined figures | nothing judged or no issue listed gives "n/a", never 100% |
| Abstention | a dimension the system could not assess is shown but left out of the totals |
| Sheet checks | unknown dimension, duplicate issue id, wrong label, match to an unknown or other-dimension issue, match on a rejected finding: refused |
| Agreement | Cohen's kappa matches a hand-computed example; only findings both raters judged count; undefined without variation |
| Blind rating | the sheet contains no model, style, status, quality score or draft id; order is repeatable per seed |
| Draft figures | means per criterion and model, edit burden, decisions and gate cross-table match a hand-computed example; invalid ratings refused |
| Files | CSV round trip with German text, quotes, line breaks and an Excel byte-order mark |
| End to end | export from an audited course through the API, scoring of unfilled sheets (all "n/a"), then of filled sheets |

Not run: a study with lecturers; the export against a live server.

## Update 2026-11-13 (Phase 2, item 9, second part: every endpoint, injection, cancel, restart)

Baseline 225 passed, 1 skipped. After: **236 passed, 1 skipped** (about 195 s). `tests/test_phase2_access.py`, 11 tests.

| Area | What the tests show |
|---|---|
| Login | every endpoint except login and refresh refuses a missing or forged token |
| Course isolation | an outsider gets 403 or 404 on every course-scoped endpoint (50+), with valid input and real identifiers; the owner's export is unchanged |
| Admin routes | 403 for a lecturer on all of them; no self-promotion; a deactivated account is refused at once |
| Injected instructions | audit of a document carrying an instruction: nothing approved, applied or rescored, trace valid; an obedient stand-in model's reply is refused; source text is passed only as marked data |
| Cancel | run ends as cancelled, worker gone, no partial reports, one closing trace event, lock released, new audit runs |
| Restart | interrupted run and document closed as failed; recovery repeatable; finished runs untouched |

Not run: the injection against a live model; killing a real server process; several backend processes; PostgreSQL.

## Update 2026-11-13 (Phase 2, item 9, first part: approval, concurrency, roles, fuzzing)

Baseline 196 passed, 1 skipped. After: **225 passed, 1 skipped** (about 167 s). `tests/test_phase2_resilience.py`, 29 tests, run three times in a row without a failure.

| Area | What the tests show |
|---|---|
| Model output fuzzing | malformed, incomplete, over-long or fabricated drafts (non-verbatim quote, unknown source number) are refused; markup stays plain text |
| Model client, network mocked | one fallback after a temporary error; none after the quota error or a refused request; cut-off output fails; refused output is not cached; an identical validated request costs no second call |
| Upload fuzzing | too many entries, path traversal, macros, embedded objects, compression bomb, corrupt archive: all refused |
| Roles | hierarchy order; lecturer gets 403 on three admin routes; admin cannot deactivate own account |
| Approval transitions | reject then approve kept in order; revise without text 422; apply after reject 409; second apply 409; unknown decision refused |
| Concurrency | 3 parallel audit starts: one 202, others 409; 3 parallel applies: one 200, others 409 |

Not run: a role check for every endpoint; injection text in an uploaded document through a full audit; cancellation and restart recovery; any of this on PostgreSQL (SQLite serialises writers).

## Update 2026-11-13 (Phase 2, item 8: extraction and retrieval)

Baseline 133 passed, 1 skipped. After: **196 passed, 1 skipped** (about 184 s; the retrieval tests load the embedding and reranker models).

`tests/test_extraction_eval.py` (44 tests):

| Area | What the tests show |
|---|---|
| Measured quality | precision and recall of at least 90% for outcomes and schedule on the dev and the held-out cases (currently 100%); the metric code checked on a hand-computed example |
| Realistic phrasing | 11 English and German outcome formulations are found; list items count only under an outcomes heading or opening line |
| Look-alikes | 14 organisational or similar lines are not outcomes (attendance, grades, prerequisites, "the lecturer will be able to", negations, the opening line itself); 10 slide and paper lines are read strictly |
| Schedule | nine notations are read; ten lines that are not teaching weeks are left out (holiday, exam, deadline, running text, out of range); a date inside a sentence no longer cuts it |

`tests/test_retrieval_eval.py` (19 tests):

| Area | What the tests show |
|---|---|
| Set and metrics | 24 passages, 34 paraphrased queries, four language pairs; recall@k and MRR checked on a hand-computed ranking |
| Keyword search | German words stay whole; the tokeniser fix raises German MRR by more than 0.1 and leaves English unchanged; same-language recall@3 is 100% (English) and at least 90% at 5 (German) |
| Known limit | keyword search and the offline test backend find no English passage for a German query: asserted, not hidden |
| Real models (3 tests) | embeddings: recall@5 100%, MRR at least 0.85, each language pair at least 0.8; equal-weight fusion is worse than embeddings alone across languages by more than 0.3 MRR and not worse within a language; reranking 20 candidates brings cross-language top-1 back |

Measured figures are in `docs/EVALUATION.md`. All keys are provisional and synthetic.
Found and fixed: BM25 tokeniser split German words at umlauts; a sentence was cut at "1. Mai"; organisational lines were extracted as outcomes; holiday and exam weeks became schedule topics.

Not run: any of this on real MAAI documents; retrieval through the SQL vector store with a realistic number of chunks (the comparison ranks 24 passages in memory).

## Update 2026-11-12 (Phase 2, item 7: Bloom classifier)

Baseline 97 passed, 1 skipped. After: **133 passed, 1 skipped** (about 119 s). New file `tests/test_bloom.py` (36 tests):

| Area | Tests | What they show |
|---|---|---|
| Accuracy on the labelled set | 4 | set is balanced (8 per level and language) and well formed; English and German each at least 95% on dev and held-out with recall of at least 85% per level; the challenge split stays a measured weakness (between 15% and 45%, with three named failure cases); the metric code is checked on a hand-computed example |
| Rules | 17 | 14 sentence structures (noun traps, inflections, coordination, separable and conjugated German verbs, an idiom); question forms; no level invented when no demand is stated; highest level over several sentences; ambiguous verbs flagged |
| Model-assisted | 15 | the model is asked only for open items, in one call; optional re-ask for ambiguous verbs keeps the rule level on record; ten malformed replies (not JSON, wrong types, unknown level, out-of-range index, provider error) leave the item unclassified; a mixed reply is validated item by item; extraction calls the model only in live mode and when enabled |

Measured figures (agreement with a provisional, not lecturer-reviewed key): old word list 57.5% of 120, new rules 84.2%; by split see `docs/EVALUATION.md`.
Found while testing and fixed: "operating systems" was read as the verb "operate" ("-ing" forms now count only where they act as verbs); German verbs ending in "-ern" ("erläutern") were not matched.

Not run: `scripts/evaluate_bloom.py --llm` (needs a provider key and model calls), so the model-assisted accuracy is unmeasured.

## Update 2026-11-12 (Phase 2, item 6: delivery verification)

Baseline 88 passed, 1 skipped. After: **97 passed, 1 skipped** (about 118 s). New file `tests/test_delivery.py` (9 tests):

| Required case | Test | Result |
|---|---|---|
| Matching transcript is not flagged | `test_a_transcript_that_matches_its_slides_raises_no_delivery_gap` | all sections covered, nothing unplanned |
| Omitted planned topic is flagged | `test_a_transcript_that_omits_a_planned_topic_is_flagged_with_the_reason` | the omitted section is not covered, 0 of 2 points |
| Different wording is not flagged | `test_a_topic_taught_in_different_wording_is_not_flagged` | all covered although no slide sentence is repeated |
| Unexpected taught content is identified | `test_unexpected_taught_content_is_identified_and_examples_are_not_flagged` | new subject flagged; an example beside planned content listed only; small talk ignored |
| Valid transcript and slide references | `test_findings_carry_valid_transcript_and_slide_references` | chunk ids, slide numbers, documents and excerpts all resolve |
| Also | partial coverage with the missing points; semantic match of a paraphrase with no shared words and a configurable threshold (stand-in embeddings); no transcript reported as unverified; full audit of the English sample (sorting and complexity not covered, 60%, evidence ids exist in the stored excerpts, plain-language briefing) | passed |

Found while testing and fixed: a closing remark of eight content words was flagged as unplanned content (minimum raised to 12); an example without a transition is absorbed into its topic's segment, so the test now uses one that starts its own segment. One existing test was adjusted: it assumed every tool call is a retrieval; the delivery comparison is now a second kind.

Not run: the real embedding model on the semantic path, German transcripts, real lecture recordings, a live model.

## Update 2026-11-12 (Phase 1 completion, second session)

Baseline before any change: `python -m pytest -q` gave 77 passed, 1 skipped. After the changes: **88 passed, 1 skipped** (about 105 s, Windows, Python 3.13, SQLite, `RUNTIME_MODE=local_test`).

New file `tests/test_phase1_completion.py` (11 tests):

| Area | Tests | What they show |
|---|---|---|
| Audit log | 4 | every stored finding is preceded by an `agent_decision` from the agent that produced it; one `dimension_assessed` decision per dimension; the run ends with `run_finished` and its head is anchored outside the database; a per-finding trace contains only that finding's events; a lecturer draft request is logged (fingerprint, not text) before its retrieval, check and queueing; with the database guards dropped, a removed tail and a last event rewritten with a matching hash are both reported by `verify_chain` |
| Course intent | 2 | intended levels compared with objective and question levels in a unit test; a full audit of the English sample course with intent "evaluate, create" reports the unreached levels, records the intent version in the report and words the finding plainly |
| Constraints | 2 | rejecting a finding creates an `avoid` rule, revising one a `prefer` rule, approving one none; the next audit marks the same finding as dismissed (information, no new warning) while other findings stay; retiring the rule brings it back on the third audit; finding identity ignores changing scores |
| Gate | 3 | a failing Division 1 step runs twice then is reported as failed, once with zero retries; a model review citing an unsupplied id is asked again with the allowed ids and only verified findings surface, and the loop stops at the limit; a weak automatic draft is retried on the second model with the intent kept in the instructions |

One existing test was adjusted: the exact-match assertion on `verify_chain` now includes the new `anchored_seq` field.
Failure found by the full run and fixed: the new intent findings have no source excerpt, and the briefing rule "no evidence is stated as low certainty" (existing test) failed; their certainty text now starts "Low to moderate" and says no excerpt is attached.

Not run in this session: any live-model call (the Division 1 retry, model-review retry and model reassignment were tested with mocked agents and models); PostgreSQL (trigger SQL including the new TRUNCATE trigger is untested there; one test still skipped); a browser check of the Approval Center and workbench changes (the two files compile and their API data is tested); Docker. Not run: live-model evaluation of the new gate, PostgreSQL run of the trace triggers (SQL for PostgreSQL written, untested), browser check of the new workbench sections.

## Update 2026-12-08 (admin course delete)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q` with the change: **413 passed, 8 skipped** in 278 s (Windows, Python 3.13, SQLite, `RUNTIME_MODE=local_test`). No baseline run was taken before the change in this session.

New file `tests/test_course_delete.py` (3 tests): an admin deletes a course with an uploaded document, after which the course, its document rows and its file on disk are gone and a second delete answers 404; a lecturer gets 403 when deleting their own course; a course with a paused audit is not deleted (409) and can be deleted once the audit has ended.

Also checked: on the Docker stack (PostgreSQL) a course delete inside a rolled-back transaction passed all cascades; the Admin Panel Courses tab was opened in a browser and the confirmation shown and cancelled. Not run: a real delete through the page on PostgreSQL.

## Update 2026-12-08 (wrongly typed files)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`: **421 passed, 8 skipped** (312 s, SQLite, test mode). New file `tests/test_file_types.py` (6 tests). `tests/test_phase2_access.py` got a request body for the new `PATCH /courses/{id}/artifacts/{artifact_id}` route: its outsider sweep calls every course route with valid input, and without a body the route answered 422 before the access check could answer 403. The outsider still gets 403 with a valid body. A first full run during editing had one failure in `test_defect_suite.py` that passed on its own straight after; it ran while agent files were being saved, so it is not counted as a defect.

On the Docker stack (PostgreSQL, live mode): the type change and the upload page were exercised with a throwaway course and Streamlit's test runner, as described in `DEVELOPMENT_PROGRESS.md`. Not run: a full audit after correcting the user's course (model quota), the page in a real browser.

## Update 2026-12-08 (four steps and plain page names)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`: **426 passed, 8 skipped** (326 s, SQLite, test mode), against 421 passed before this change. New file `tests/test_redesign_pages.py` (5 tests). `tests/test_audit_status_poll.py` expected the old status messages ("Audit complete", "finished with issues requiring review"); the messages now point to the new pages ("Check finished. Open 3. Results.", "Check finished with notes."), so the two expected strings were changed. The behaviour it tests (polling stops on a final status and shows a message) is unchanged. The polling function is no longer called by any page since the check moved to 2. Run check.

`scripts/check_ui.py` (now walks both sidebar lists and clicks the what-if button) passed on all 13 pages against a throwaway API in test mode with its own temporary database. A reply on the findings board was posted through the page and became an "avoid" rule. The first what-if click crashed the page (the button wrote to its own widget key); fixed and re-run. On the Docker stack (PostgreSQL, live mode) all 13 pages opened without an error with a throwaway course, deleted afterwards. Not run: any page in a real browser, `scripts/check_browser.py`, a check run in live mode.

## Update 2026-12-08 (file type from the text)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`: **433 passed, 8 skipped** (619 s, SQLite, test mode; slower than usual because the Docker stack was restarted during the run), against 426 before. New file `tests/test_type_from_text.py` (7 tests). The outsider sweep in `tests/test_phase2_access.py` covers the new GET route without changes (403).

On the Docker stack (PostgreSQL, live mode, no model call involved): the new route and both pages rendered for the user's CS101 course without any click, and the file types were unchanged afterwards; the "Use slides" button was clicked on a throwaway course with a generated 9-page PDF (type became slides), which was then deleted. Not run: a real browser, scanned PDFs, other lecturers' files.

## Update 2026-12-08 (file review, agent communication, simpler interface)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`: **440 passed, 6 skipped** in 203 s (Linux, Python 3.13, SQLite, `RUNTIME_MODE=local_test`).

New files:
- `tests/test_file_review.py` (7): plan file review (vague and low-level objectives, objectives never taught); slide review finds a section that serves no objective; exam review finds a question about something never taught; latest review per file; a file of another course answers 404; a model point citing an unknown passage is dropped; a failing model leaves the rule checks standing.
- `tests/test_agent_communication.py` (6): the conversation of a run is complete and the chain verifies; the cross-check lowers a disputed finding to info and keeps a confirmed one as warning; every draft request gets a reply; the log analysis counts the messages; a failed draft produces a revision request; a dismissed finding is not cross-checked.

Changed tests:
- `tests/test_phase1_governance.py`: the quality-gate event order now has an `agent_message` (the revision request) between `quality_check` and `retry`; the test also checks the message text.
- `tests/test_audit_status_poll.py`: reads the status messages from the new Audit page (`_alignment_reports.py`) instead of the removed workbench page.
- `scripts/check_browser.py`: follows the new page and button names.

## Update 2026-12-12 (both redesigns merged)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`: **460 passed, 6 skipped** in 192 s (Linux, Python 3.13, SQLite, test mode). Changed: `tests/test_redesign_pages.py` reads the objectives table from `views/_course_structure.py` (the Results page was not kept). The two login tests that failed on `testing` alone (`test_user_accounts.py`, order-dependent login throttle) pass with the conftest fix of 2026-11-20.

## Update 2026-12-30 (model review searches every objective)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`, run as three parallel parts: **477 passed, 6 skipped** (Linux, Python 3.13, SQLite, test mode). New: `tests/test_live_review_objective_coverage.py` (8 cases); 7 of them fail without the fix. The model is a stand-in in these tests.

## Update 2026-12-30 (objectives without a clear match)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`, run as three parallel parts: **487 passed, 6 skipped** (Linux, Python 3.13, SQLite, test mode). New: `tests/test_search_cutoff.py` (7 cases, real search service and reranker class with stand-ins for the two models) and three cases in `tests/test_live_review_objective_coverage.py`.

## Update 2026-12-30 (parallel course builds)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`, run as three parallel parts: **499 passed, 6 skipped** (Linux, Python 3.13, SQLite, test mode). New: `tests/test_parallel_course_build.py` (9 cases), two cases in `tests/test_agent_communication.py`, one in `tests/test_bloom.py`. These three files also pass on PostgreSQL (55 passed).

## Update 2026-12-30 (audit start without a long lock)

Full suite in four parallel parts on Windows, Python 3.13, SQLite, test mode, with the real-model tests: **513 passed, 2 skipped**. New: `tests/test_exam_questions_saved_once.py` (8 cases). The whole-app test and the clean-up on database copies are described in `DEVELOPMENT_PROGRESS.md`.

## Update 2026-12-30 (complete check of the test version, slide and exam layout)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`, run as four parallel parts: **517 passed, 6 skipped** (Linux, Python 3.13, SQLite, test mode). New: `tests/test_slide_and_exam_layout.py` (18 cases). The same suite on PostgreSQL: **519 passed, 4 skipped** (the four need the language models).

Also run, all without errors, on the version before the layout fixes (01c24e0): `check_local_integration.py` (all pages), `check_browser.py` (desktop and phone), `run_defect_suite.py` (28 broken files, 13 of 13 planted defects; repeated after the fixes with the same findings), `run_dataset.py` for both sample courses, `load_test.py` (10 users, 15 s: 816 requests, none failed, p95 306 ms), `evaluate_bloom.py`, `evaluate_extraction.py`. The three AI-written courses went from upload to report on SQLite and on PostgreSQL, with all files uploaded at once and one after another: identical findings, no duplicate questions, a second audit repeats the first, and deleting and re-uploading the exam gives the same result.

## Update 2026-12-30 (both changes together)

`LECTIO_SKIP_MODEL_TESTS=1 python -m pytest -q`, run as four parallel parts on Linux, Python 3.13, test mode: **527 passed, 6 skipped** on SQLite and **529 passed, 4 skipped** on PostgreSQL. `tests/test_exam_questions_saved_once.py` (now 10 cases) no longer needs the local search models. `check_local_integration.py`, `check_browser.py` and the three AI-written courses on PostgreSQL were run again on this version without errors, with the same findings as on SQLite.

## Update 2026-12-30 (after the live check)

Same command and environment: **531 passed, 6 skipped** on SQLite, **533 passed, 4 skipped** on PostgreSQL. New: three cases in `tests/test_agent_communication.py`, one in `tests/test_slide_and_exam_layout.py`. The live runs are described in `DEVELOPMENT_PROGRESS.md`.
