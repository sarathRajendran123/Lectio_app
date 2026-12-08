# Paperclip integration

The exposé names Paperclip for orchestration and governance. Lectio uses it as the outer layer (option B below): Paperclip holds the company, its goal, the Course Director agent, the audit tasks, budgets and its own run log; Lectio's LangGraph workflow stays the inner specialist workflow and is unchanged. The lecturer still decides every finding and draft in Lectio. Nothing in Paperclip approves anything.

**State on 2026-11-20:** run end to end against a real Paperclip server (version 2026.1117.0, `npx paperclipai onboard --yes`, embedded PostgreSQL, `local_trusted` mode) and Lectio in test mode with the sample course `datasets/en_algorithms`. Not yet run with Lectio in live mode, in Paperclip's `authenticated` mode, or on Windows.

## How it fits together

```
Paperclip company "Lectio"  (goal: aligned courses, decided by lecturers)
  Course Director agent  (adapter: process -> scripts/paperclip_process.py)
    task "Audit course DL-MWI"  todo -> in_progress -> in_review (+ confirmation card for the lecturer)
          |
          | script: find its task, checkout, start audit, wait (paused audits are waited for), hand over
          v
  Lectio API  POST /courses/{id}/run-audit -> LangGraph: Course Director -> 4 dimension agents -> drafts -> Stakeholder
```

One audit task is one Paperclip run and one Lectio audit. The task is handed over with a comment holding the run id and one row per check (status, score, number of findings; no document text) and a confirmation card that only a human can resolve. A failed or cancelled audit moves the task to `blocked` instead.

## Set-up

Needs Node.js 24.11 or newer, Lectio running (`scripts/run_local.py`), and a Lectio account that owns the course (a lecturer, not the admin).

1. Start Paperclip: `npx paperclipai@latest onboard --yes`. It keeps running in that terminal; UI and API on http://127.0.0.1:3100. (Run it as a normal user: its embedded PostgreSQL refuses to start as root.)
2. Provision and run one governed audit (PowerShell, from the repository folder):

```powershell
$env:LECTIO_EMAIL = "lecturer@example.org"; $env:LECTIO_PASSWORD = "<their password>"
.venv\Scripts\python.exe scripts\paperclip_setup.py --course-code DL-MWI --python "$PWD\.venv\Scripts\python.exe" --audit --wait
```

`paperclip_setup.py` creates or reuses the company `Lectio`, its goal, an encrypted Paperclip secret `lectio-password`, and the Course Director agent, then (with `--audit`) a task assigned to it, and (with `--wait`) waits for the handover and prints the comment. Running it again updates the agent instead of adding a second one. The `process` adapter is not offered in Paperclip's agent form, which is why the agent is created through the API. Options: `--budget-seconds` (default 3600; the agent's `timeoutSec` is set 120 s above it), `--budget-cents` (monthly Paperclip budget), `--company`. For a Paperclip in `authenticated` mode, set `PAPERCLIP_URL` and a board API key in `PAPERCLIP_BOARD_KEY`.

3. In Paperclip, open the task: the comment shows the four checks; the card asks the lecturer to review in Lectio. After the review, accept the card ("Reviewed in Lectio") and mark the task done. A new audit task for the same course is only created once the previous one is closed: Paperclip returns the open task instead of a duplicate, and the setup script says so.

## What the adapter does

`scripts/paperclip_process.py`, started by Paperclip:

- Finds its task in its own run record (`GET /api/heartbeat-runs/{PAPERCLIP_RUN_ID}`), because the process adapter does not set `PAPERCLIP_TASK_ID`. Woken without a task (a timer or a manual wake), it starts no audit and exits 0.
- Checks the task out as itself (`X-Paperclip-Run-Id` on every write). A `409` is never retried.
- Logs into Lectio with `LECTIO_EMAIL` and `LECTIO_PASSWORD` and renews its session when it expires (Lectio access tokens last 15 minutes; live audits took 13 to 52 minutes). `LECTIO_ACCESS_TOKEN` still works for short audits.
- Starts the audit and polls until it is neither running, pending nor paused. A lecturer can pause an audit in Lectio; the task is not handed over until it continues and finishes.
- Cancels the audit after `LECTIO_RUN_BUDGET_SECONDS` (default 3600) and hands the task over once, as `blocked`.
- Hands over: on success a `request_confirmation` card (`resolverPolicy: human_only`, one per audit run through its idempotency key) and then `in_review` with the summary comment; on failure `blocked` with the comment.

## What the first real run found (2026-11-20)

The contract tests had been written from the documentation against a stand-in server. The real server differed in three ways; all three are fixed and have tests in `tests/test_paperclip.py`.

| Found | Effect before the fix | Fix |
|---|---|---|
| The process adapter passes no `PAPERCLIP_TASK_ID` (only agent, company, API URL, run id and key; source: `server/src/adapters/process/execute.ts`) | the script ran the audit but skipped checkout and handover; the task stayed `in_progress` | the task is read from the run record |
| Because the run left no comment, Paperclip woke the agent again (`wakeReason: missing_issue_comment`) | a second, duplicate audit | follows from the fix above: the handover comments, and no second wake happened afterwards |
| An agent may not move a task to `in_review` without a review path (`422 invalid_issue_disposition`) | the handover failed and the task ended `blocked` | a human-only confirmation card is created first |

Also seen: Paperclip moves an assigned task to `in_progress` when it starts the run, so checkout accepts `in_progress` (idempotent for the owning agent); accepting the card moves the task to `todo` without waking the agent (`continuationPolicy: none`), so the lecturer marks it done.

## Verification

| Check | Result |
|---|---|
| Governed audit, sample course EN-ALGO-2, Lectio test mode (task LEC-4) | one Paperclip run (`issue_assigned`, exit 0), one Lectio audit, task `in_review`, comment with the four checks (77 % pass, 38 % fail with 4 findings, 0 % fail with 6, 60 % warning with 5), one pending human-only card |
| Lecturer path (task LEC-3) | card accepted by the board user, task marked done, no further run or audit |
| Same task requested twice | Paperclip returned the open task (`deduplicated: true`); no second audit |
| `tests/test_paperclip.py` (10) and the updated contract test | pass; no network |

**Not verified:** Lectio in live mode under Paperclip (only the audit's length and cost differ; the session renewal that long audits need is tested with a stand-in server, not over 15 real minutes); Paperclip in `authenticated` mode with a board key; Windows and the PowerShell commands above as written; Paperclip budgets in money (Lectio's model cost is not reported to Paperclip, so a Paperclip budget only counts Paperclip-side cost); more than one agent. The Paperclip company export/import, routines (scheduled audits) and the Colosseum analysis of Paperclip's own log are not used.

## Decision for the supervisor

The three options prepared on 2026-11-13 were: A, keep LangGraph and the built-in governance with a written deviation; B, run a real Paperclip and use it as the outer layer through the adapter; C, move the agents themselves into Paperclip. Option B is now built and run as described above. Option C (each Lectio agent as its own Paperclip agent) would put the inner workflow under Paperclip's governance too, at the cost of rewriting and re-verifying the workflow; it is not started.

Still needed: Prof. Lanquillon's confirmation that option B meets the exposé's requirement, recorded here with his name and the date.

References (checked 2026-11-20): https://github.com/paperclipai/paperclip (process adapter: `server/src/adapters/process/execute.ts`), https://github.com/paperclipai/paperclip-docs (`docs/reference/adapters/process.md`, `docs/reference/api/issues.md`, `agents.md`, `secrets.md`).
