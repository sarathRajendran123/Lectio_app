# Lectio page guide

What every page in the sidebar is for and what you can do there. Written for lecturers. Last checked against the code on 2026-12-12.

## The idea in one paragraph

Pick your course at the top of the sidebar, then work through three numbered steps: put your files in and review them one by one, run the audit, and decide on the drafts. Course setup is where you correct what Lectio read from your files. Nothing Lectio writes is used until you approve it, and your uploaded files are never changed.

## Sidebar

| Page | What it is for |
|---|---|
| **Home** | Where the course stands: files ready, last audit, drafts waiting. Create another course here. |
| **1 · Documents** | Upload files, fix their type, and review each file on its own. |
| **2 · Audit** | Run the four checks and read what to fix and how the agents worked it out. |
| **3 · Drafts** | Approve, edit or reject drafts; write a new one; apply approved drafts. |
| **Course setup** | Course goals, the rules the agents remember, and the course structure Lectio read (objectives, weeks, assessments). |
| **Admin** | Admins and department heads only: users, courses, logs and system status. |

## 1 · Documents

- **Upload files.** Pick one or more files (PDF, Word, PowerPoint, text, Markdown, transcript). Lectio guesses each file's type from its name (numbered files such as `01_Einführung.pdf` are taken as slides); check the guess before you upload. The default type is slides.
- **Your files.** One card per file: whether it has been read, its type, and how many passages were read.
- **Wrong type?** After a file is read, Lectio also judges its type from the text (pages and words per page, a repeated footer, course-description words such as ECTS or Lernziele, numbered tasks with points, time stamps). If the file looks like another type, the card says so, for example "uploaded as syllabus, but its text looks like slides: 52 pages, about 52 words per page", with a **Use slides** button. You can also change the type yourself under **More**. No new upload is needed.
- **Review this file.** Lectio checks this one file against the course plan and lists where it falls short:
  - a syllabus or module manual: objectives missing, vague, below the intended thinking level, never taught or never assessed;
  - slides or readings: sections that serve no objective, objectives without practice, things taught but never tested;
  - an exam or exercise sheet: questions about something never taught, objectives it does not test, questions all at a low thinking level.

  Every point says **why** it matters, shows the passages it read, and says whether new content would fix it. Those points have a **Draft a …** button; the draft waits in 3 · Drafts. In live mode an AI model adds its own points; a point that cites a passage the model was not given is dropped.

## 2 · Audit

- **Before you start.** Lectio warns when something is missing, for example no lecture slides or no exam, or a file that looks like the wrong type. The Run audit button stays off until you tick "Run the audit anyway".
- **Run audit.** Four agents check the course: objectives against teaching, exam against teaching, objectives against the exam, and the plan against what was delivered. While it runs you see each agent's latest message and can pause, continue or cancel.
- **What to fix.** One list of every finding, most serious first, each with its evidence, a **Draft a fix** button, and **Reply to the agents**: Agree, Not a problem (it will not be raised as new again), Do something else (tell the agents what), or Not sure yet.
- **Your answer.** Each card shows your reply, its date and your reason ("You agreed on 14 Dec 2026 · why: …"). The filter *Not answered yet / Agreed / Dismissed / Something else / not sure / All* lets you work through what is left; it opens on *Not answered yet*, and a finding you reply to moves out of it. A finding you dismissed in an earlier audit counts as dismissed until you answer it again. You can change a reply at any time; the latest one counts.
- **Cross-check.** After the four checks, each serious finding is sent to a second agent that sees the other side of it. If it disagrees, the finding is lowered one level and both views are shown on the card. Nothing is deleted.
- **Agent company.** Lectio as the company in the project description: an org chart (Lecturer, Stakeholder Management, Course Director, Division 1 · Alignment Auditing, Division 2 · Content Creation, Agent Pool) and, per member, what it did in this audit: tasks received, messages sent and received, findings, drafts, quality checks, model calls, tokens, time, and the limit it works under. Every number is counted from the audit's tamper-evident log.
- **How the agents worked it out.** The messages the agents sent each other during the audit, as a chat: task assignments from the Course Director, reports back, cross-check questions and answers, draft requests and replies, and requests to rewrite a weak draft.
- **Details per check** and **If drafts are adopted** (the projected scores, never above 95%).

A check with no material of the right type shows **Not checked** with the reason, not 0%.

## 3 · Drafts

- **Waiting for you**: each draft with the passages it is based on and the internal quality check. Approve, Edit or Reject (a reject reason is remembered).
- **Write a new draft**: say what it should be about, its type, any constraints, and which objectives it should serve.
- **Apply approved drafts**: add an approved draft to the course model and export everything.
- **History**: every decision.

## Course setup

- **Course intent**: goals, intended thinking levels and audience. The next audit uses the saved version.
- **What the agents remember**: the rules made from your replies and draft decisions. **Forget** removes a rule; its history is kept.
- **Objectives found**: one row per objective with how it was found (EXT = read from your file, DER = written by AI because no objectives were stated, otherwise added by you or from a draft), its source file, thinking level, and whether the last audit found it taught and tested.
- **Modules, Weeks & Topics, Learning Objectives, Assessments**: correct or add anything by hand.

## Words used in the app

- **Audit**: one run of the four checking agents over your files.
- **Finding**: one problem an agent found, with its evidence.
- **Draft**: text Lectio suggests. It is used only after you approve it.
- **Not checked**: the check had no material of the right type; it is not a failing score.
- **Projection**: what a score would become with approved drafts, estimated without running the audit again.
