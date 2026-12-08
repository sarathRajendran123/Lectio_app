# Lectio page guide

What every item in the sidebar is for, what is on it, and what you can do there. Written for lecturers. Last checked against the code on 2026-12-08.

## The idea in one paragraph

You work through four steps, top to bottom: put your course files in, run the check, read the results, and improve the course with drafts you approve. Those four steps are always in the sidebar. Everything else is under **More**: you only need it for detail, for editing the course by hand, or for admin work. Nothing Lectio writes is used until you approve it, and your uploaded files are never changed.

## The four steps

### 1. Upload files

Where your course material goes in.

- **Add files** tab: pick a course (or create one with code, title, level and credits), then drop one or more files (PDF, Word, PowerPoint, text, transcript). Lectio guesses each file's type from its name; check the guess before you upload.
- **Your files** tab: every file of the course, whether it has been read yet, and its type. You can **change a file's type** here (for example from "syllabus" to "slides") without uploading it again.
- **Type check from the text**: after a file is read, Lectio looks at its text (pages and words per page, a footer repeated on every page, course-description words such as ECTS or Lernziele, numbered tasks with points, time stamps). A file that looks like another type is opened with a note such as "uploaded as syllabus, but its text looks like slides: 52 pages, about 52 words per page" and a **Use slides** button. Nothing changes until you click. The same note appears on 2. Run check.
- Why the type matters: each check only looks at certain types. Lecture slides must be "slides", the recording text "transcript", the exam "exam". If all files are "syllabus", the checks have nothing to compare and show "Not checked".

### 2. Run check

Where you start the four checks.

- The four questions Lectio answers: Do the objectives match the teaching? Does the exam test what was taught? Is every objective tested? Was the plan delivered?
- **Files used**: which of your files each check will read.
- **Warnings before you start**: for example "No lecture slides" or "No exam". You can still run the check by ticking "Run the check anyway".
- **Start check** button. While it runs: Refresh, Pause, Continue and Stop, and a table of the steps each agent took.
- In live mode each check uses model requests from the daily free quota.

### 3. Results

Everything the check found, in three tabs.

- **Scores**: one card per question with the score, or "NOT CHECKED" and the reason when material was missing. Below: which files the check used and which types were missing, the projected scores if you use your approved drafts (labelled as a projection), a radar chart, and the details of each check (findings, evidence match, assessment table). Scores are rough indicators, not percentages of course quality.
- **Objectives found**: one row per learning objective (CLO). It shows:
  - the code (EXT = read from your file, DER = written by the AI because your files stated none, no prefix = added by you or from an approved draft),
  - the wording, the source file, the thinking level (Bloom),
  - whether the last check found it taught and tested,
  - which part of the course it belongs to.
  You can edit an objective here.
- **Findings board**: every problem the agents found in the latest check, one card each.
  - Who found it: Objectives check, Exam coverage check, Objective testing check or Delivery check; "(model review)" means the AI model found it, otherwise a fixed rule did.
  - "Also reported by": other agents that found a problem with the same objective or topic.
  - The evidence: the exact text excerpt, file and page.
  - **Your reply**: Agree, Not a problem, Do something else (say what), or Not sure yet, with a reason.
  - Filters: by agent, waiting for your reply / replied / all, only items several agents found.
  - **What the agents remember**: the rules made from your replies. "Not a problem" means the finding is not raised as new again; "Do something else" is followed by the agents and the draft writer next time. **Forget** removes a rule (its history is kept).

### 4. Improve

Where Lectio's drafts are turned into course changes, only with your approval.

- **Drafts to review**: the drafts written after the last check (new objectives, quiz questions, exercises). For each: the text, the course passages it is based on, the internal quality check, and **Approve**, **Edit draft** or **Reject** (a reject reason is remembered). **What would this change in the scores?** shows the scores now, with your approved drafts, and with this draft too, before you decide.
- **Scores if you approve**: the projected scores with every approved draft, and a table explaining how each score is made and how much a draft can raise it. Some problems cannot be fixed by a draft (for example a topic that was never taught in the recording).
- **Write a new draft**: ask for a draft yourself: its type, its purpose and topic, any constraints, and which objectives it should serve.
- **Use approved drafts**: add an approved draft to the course plan, and download everything (evidence, findings, decisions) as an export.

## Under "More"

| Page | What it is | What you can do there |
|---|---|---|
| **Home** | The start page | Counts (courses, files read, checks finished, drafts waiting, approved and rejected drafts), your courses, and buttons to the four steps |
| **Course plan** (was "Course structure") | The course as Lectio understands it: modules, weeks and topics, learning objectives, assessments | Add or correct modules, weeks, topics, objectives and exam questions by hand. Useful when a file did not state them clearly |
| **Goals, rules and details** (was "Course workbench") | The tools for deeper work, in five tabs: Goals and rules, Files, Checks and findings, Write a draft, Use and export | Set your course goals and the thinking levels you want; see the rules the agents follow; see the text read from each file and read objectives again; see every finding with how it was produced; write drafts; export |
| **Score details** (was "Alignment reports") | The full report of any earlier check, not only the latest | Pick a check run and read every score, finding and table |
| **All drafts, all courses** (was "Approval center") | The same draft review as 4. Improve, across every course | Approve, edit or reject drafts of any course in one list |
| **Topic map** (was "Knowledge graph") | A picture of modules, topics, objectives and exam questions and how they connect | Look at the course as a network; useful to spot topics that connect to nothing |
| **History and stats** (was "Analytics") | Numbers across all courses | Scores per course, approval decisions, a course summary |
| **System status** | Whether the parts of Lectio are running | See the run mode, database, model, retrieval and text recognition settings; "Check service connectivity" tests the connections |
| **Admin** (admins and department heads only) | Users, courses, logs | Add users, set a new password, delete a course (two clicks), read the audit log and system statistics |

## Words used in the app

- **Check** (was "audit"): one run of the four agents over your files.
- **Finding** (was "gap"): one problem an agent found, with its evidence.
- **Draft**: text Lectio suggests. It is used only after you approve it.
- **Not checked**: the check had no material of the right type; it is not a failing score.
- **Projection**: what a score would become with approved drafts, estimated without running the check again, never above 95%.
