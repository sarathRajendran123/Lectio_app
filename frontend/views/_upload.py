"""Step 1 · Documents: upload course files and review each one on its own."""
import time
import streamlit as st
from utils.session_utils import get_client, safe_api_call, current_course, go_to
from components.ui_components import status_badge, empty_state, confirm_action, severity_chip


ARTIFACT_TYPES = ["syllabus", "module_manual", "slides", "reading", "transcript", "exam", "assignment", "assessment", "schedule", "other"]
FILE_TYPES     = ["pdf", "docx", "pptx", "txt", "md", "vtt"]
TYPE_LABELS    = {"syllabus": "Syllabus", "module_manual": "Module manual", "slides": "Slides", "reading": "Reading",
                  "transcript": "Lecture transcript", "exam": "Exam", "assignment": "Exercise sheet / assignment",
                  "assessment": "Other assessment", "schedule": "Schedule", "other": "Other"}
DRAFT_LABELS   = {"clo": "learning objective", "exercise": "exercise", "quiz": "quiz questions",
                  "description": "module description", "slide_outline": "slide outline"}


def show_upload():
    st.title("1 · Documents")
    st.caption("Upload your course files. Then press **Review** on a file: Lectio says what is weak or missing in it, why it "
               "matters, and whether new content would help.")
    client = get_client()
    course = current_course()
    if not course:
        st.info("Create a course first.")
        create_course_form(client)
        return
    cid = course["id"]
    data, err = safe_api_call(client.list_artifacts, cid)
    if err:
        st.error(err); return
    files = (data or {}).get("artifacts", [])

    with st.expander("Upload files", expanded=not files):
        _upload_form(client, cid)

    if not files:
        empty_state("No files yet", "Start with the module manual or syllabus, then the slides and the exam.")
        return
    reviews, rerr = safe_api_call(client.workbench, f"courses/{cid}/file-reviews")
    if rerr:
        st.warning(rerr)
    reviews = reviews or {}
    if st.session_state.get("type_changed"):
        st.success(st.session_state.pop("type_changed"))
    checks, _ = safe_api_call(client.check_types, cid)   # read-only; a failure only hides the notes
    notes = type_notes(checks)
    suggested = {c["artifact_id"]: c["suggested_type"] for c in (checks or {}).get("files", []) if c.get("mismatch")}
    ready = sum(1 for f in files if f["processing_status"] == "done")
    st.subheader(f"Your files ({ready} of {len(files)} ready, {len(reviews)} reviewed)")
    for f in files:
        _file_card(client, cid, f, reviews.get(f["id"]), notes.get(f["id"]), suggested.get(f["id"]))
    if ready:
        st.divider()
        st.caption("When your files are in, compare them with each other in step 2.")
        if st.button("Go to 2 · Audit", type="primary"):
            go_to("2 · Audit")


def _upload_form(client, course_id):
    st.caption(TYPE_GUIDE)
    default = st.selectbox("Default type", ARTIFACT_TYPES, index=ARTIFACT_TYPES.index("slides"), format_func=TYPE_LABELS.get,
                           help="Used for every file unless the file name suggests another type. You can change each one below.")
    uploaded = st.file_uploader("Choose files", type=FILE_TYPES, accept_multiple_files=True,
                                help="PDF, DOCX, PPTX, TXT, MD or VTT, up to 50 MB each. You can select several files at once.")
    if not uploaded:
        return
    st.markdown(f"**{len(uploaded)} file(s) selected.** Check the type of each:")
    chosen = []
    for i, f in enumerate(uploaded):
        a, b = st.columns([3, 2])
        a.text(f"{f.name} ({f.size:,} bytes)")
        kind = b.selectbox("Type", ARTIFACT_TYPES, index=ARTIFACT_TYPES.index(guess_artifact_type(f.name, default)),
                           format_func=TYPE_LABELS.get, key=f"upload_type_{i}_{f.name}", label_visibility="collapsed")
        chosen.append((f, kind))
    if st.button(f"Upload {len(chosen)} file(s)", type="primary"):
        started, already = [], []
        for f, kind in chosen:
            with st.spinner(f"Uploading {f.name}…"):
                result, err = safe_api_call(client.upload_artifact, course_id, f.getvalue(), f.name, kind)
            if err and "already uploaded" in str(err):
                already.append(f.name)
            elif err:
                st.error(f"{f.name}: upload failed: {err}")
            else:
                started.append((f.name, result["id"]))
        if already:
            st.info(f"Already in this course, skipped: {', '.join(already)}.")
        if started:
            _poll_many(client, course_id, started)
            st.button("Show my files", on_click=lambda: None)


def _file_card(client, course_id, f, review, note=None, suggested=None):
    status = f["processing_status"]
    with st.container(border=True):
        a, b, c = st.columns([5, 2, 3])
        a.markdown(f"**{f.get('original_filename') or f.get('filename')}**")
        a.caption(f"{TYPE_LABELS.get(f['artifact_type'], f['artifact_type'])} · {f.get('chunk_count') or 0} passages")
        b.markdown(status_badge(status) if status != "done" else "Ready")
        if review:
            needs = sum(1 for i in review.get("issues", []) if i.get("needs_new_content"))
            b.caption(f"Reviewed {str(review.get('reviewed_at') or '')[:16].replace('T', ' ')}: {len(review.get('issues', []))} point(s)"
                      + (f", {needs} fixable with new content" if needs else ""))
        if f.get("processing_error"):
            st.error(f["processing_error"])
        key = f["id"]
        if note and suggested:
            n1, n2 = st.columns([4, 1])
            n1.warning(note + " The checks only read the types they expect, so a wrong type gives empty results.")
            if n2.button(f"Use {TYPE_LABELS.get(suggested, suggested)}", key="use_type" + key, type="primary", width="stretch"):
                _change_type(client, course_id, key, suggested)
        if status == "done":
            label = "Review again" if review else "Review this file"
            if c.button(label, key="review" + key, type="secondary" if review else "primary", width="stretch"):
                with st.spinner("Reviewing this file (a few seconds; up to a minute in live mode)…"):
                    _, err = safe_api_call(client.workbench, f"courses/{course_id}/artifacts/{key}/review", "POST")
                if err:
                    st.error(err)
                else:
                    st.session_state["open_review"] = key
                    st.rerun()
        elif status == "error":
            if c.button("Try again", key="retry" + key, width="stretch"):
                _, err = safe_api_call(client.workbench, f"courses/{course_id}/artifacts/{key}/retry", "POST")
                st.error(err) if err else st.rerun()
        else:
            c.caption("Processing… refresh in a moment.")
            if c.button("Refresh", key="refresh" + key, width="stretch"):
                st.rerun()
        if review:
            with st.expander("Review result", expanded=st.session_state.get("open_review") == key):
                render_file_review(client, course_id, review)
        with st.popover("More"):
            new_type = st.selectbox("File type", ARTIFACT_TYPES, index=ARTIFACT_TYPES.index(f["artifact_type"]) if f["artifact_type"] in ARTIFACT_TYPES else 0,
                                    format_func=TYPE_LABELS.get, key="type_pick" + key,
                                    help="No new upload is needed. Run the audit again afterwards.")
            if st.button("Change type", key="type_set" + key, disabled=new_type == f["artifact_type"]):
                _change_type(client, course_id, key, new_type)
            st.divider()
            if confirm_action(key=f"del_{key}", label="Delete this file",
                              message="Delete this file and everything extracted from it? Reports already made keep their text."):
                _, err = safe_api_call(client.delete_artifact, course_id, key)
                st.error(err) if err else st.rerun()


def _change_type(client, course_id, artifact_id, new_type):
    done, err = safe_api_call(client.change_artifact_type, course_id, artifact_id, new_type)
    if err:
        st.error(err); return
    kept = (done or {}).get("objectives_kept")
    st.session_state["type_changed"] = f"Type changed to {TYPE_LABELS.get(new_type, new_type)}." + (
        f" {kept} objective(s) read from this file were kept; check them in Course setup." if kept else "") + " Run the audit again to update the scores."
    st.rerun()


def render_file_review(client, course_id, review):
    st.info(review.get("summary") or "")
    model = review.get("model_review") or {}
    if model.get("ran"):
        st.caption(f"Includes a model review ({model.get('model')}). Points it raised are marked 'AI review'; "
                   "points citing a passage it was not shown were dropped.")
    else:
        st.caption(model.get("reason") or model.get("error") or "")
    if review.get("strengths"):
        st.markdown("**What works:** " + " ".join(review["strengths"]))
    covered = review.get("covered_objectives") or []
    if covered:
        st.markdown("**Objectives this file " + ("tests" if review.get("role") == "assessment" else "teaches") + ":** "
                    + ", ".join(f"{o.get('code') or o['text'][:40]} ({o['score']:.0%})" for o in covered))
    issues = review.get("issues") or []
    if not issues:
        st.success("Nothing to point out for this file.")
    sources = review.get("sources") or {}
    for issue in issues:
        with st.container(border=True):
            source = " · AI review" if issue.get("source") == "model" else ""
            st.markdown(f"{severity_chip(issue['severity'])} **{issue['title']}**{source}")
            st.write("**Why:** " + issue["why"])
            st.write("**What to do:** " + issue["suggestion"])
            for ref in issue.get("evidence") or []:
                s = sources.get(ref)
                if s:
                    where = f"page {s['page']}" if s.get("page") else f"slide {s['slide']}" if s.get("slide") else "passage"
                    with st.expander(f"Evidence · {where}"):
                        st.text(s["text"])
            if issue.get("needs_new_content") and issue.get("content_type") in DRAFT_LABELS:
                kind = issue["content_type"]
                if st.button(f"Draft a {DRAFT_LABELS[kind]}", key=f"draft_{review.get('review_id')}_{issue['id']}"):
                    with st.spinner("Writing a grounded draft…"):
                        result, err = safe_api_call(client.workbench, f"courses/{course_id}/generate", "POST", {
                            "content_type": kind, "purpose": f"{issue['title']}. {issue['why']}"[:1900],
                            "constraints": issue["suggestion"][:1900], "objective_ids": issue.get("objective_ids") or [],
                            "alternatives": 1, "prompt_styles": ["applied"], "granularity": ["standard"]})
                    if err:
                        st.error(err)
                    else:
                        st.success(f"Draft written: '{result[0]['title']}'. It is waiting for you in 3 · Drafts.")
    if review.get("notice"):
        st.caption(review["notice"])


_NAME_HINTS = [   # file-name words (English and German) that say what a document is; first match wins
    ("module_manual", ("modulhandbuch", "module_manual", "module manual", "modulbeschreibung", "handbook")),
    ("syllabus",      ("syllabus", "lehrplan", "organisation", "organization", "course_info", "kursinfo")),
    ("exam",          ("exam", "klausur", "prüfung", "pruefung", "quiz", "test_")),
    ("transcript",    ("transcript", "transkript", ".vtt")),
    ("assignment",    ("assignment", "exercise", "übung", "uebung", "aufgabe", "worksheet")),
    ("schedule",      ("schedule", "zeitplan", "semesterplan")),
    ("slides",        ("slides", "folien", "lecture", "vorlesung", "präsentation", "praesentation", "presentation", ".pptx")),
]

TYPE_GUIDE = ("Lecture slides and notes: slides. Exam, quiz or test: exam. Exercise sheet or homework: assignment. "
              "Course description or organisation: syllabus. Module handbook: module_manual. "
              "The type decides what each check compares, so a wrong type gives empty results.")


def guess_artifact_type(filename: str, default: str) -> str:
    """Suggested type from the file name; the lecturer can change it. A numbered file ("01_Einführung.pdf") is
    usually one lecture of a series, so it is suggested as slides. Falls back to the chosen default."""
    name = (filename or "").lower()
    for kind, words in _NAME_HINTS:
        if any(w in name for w in words):
            return kind
    import re
    if re.search(r"(?:^|[_\s-])(?:vl|l|lec|kap|ch)?\d{1,2}[_\s.-]", name):   # "01_Einführung.pdf", "MWI_DL_02_...", "VL3 ..."
        return "slides"
    return default


def type_notes(checks) -> dict:
    """File id -> one plain sentence for each file whose text suggests another type than the one it was uploaded as."""
    notes = {}
    for f in ((checks or {}).get("files", []) if isinstance(checks, dict) else checks or []):
        if f.get("mismatch"):
            notes[f["artifact_id"]] = (f"{f['filename']} was uploaded as {f['artifact_type'].replace('_', ' ')}, but its text looks like "
                                       f"{f['suggested_type'].replace('_', ' ')}: " + "; ".join(f.get("reasons", [])) + ".")
    return notes


def audit_precheck(data, checks=None) -> list:
    """Plain warnings for missing kinds of files, shown before an audit starts. A check without its files would
    otherwise run on nothing. `checks`: the type check of the files' text, whose disagreements are listed too."""
    artifacts = (data.get("artifacts", []) if isinstance(data, dict) else data) or []
    types = [a.get("artifact_type") for a in artifacts if a.get("processing_status") == "done"]
    if not types:
        return ["No processed files yet. Upload the course files first, or wait until processing has finished."]
    counts = ", ".join(f"{t}: {types.count(t)}" for t in sorted(set(types)))
    lines = []
    if not any(t in ("slides", "transcript", "reading", "other") for t in types):
        lines.append(f"No lecture slides, transcript or reading (your files: {counts}). The checks of what is taught will show "
                     "\"Not checked\". If your lecture files were uploaded as syllabus, change their type on 1 · Documents (More > Change type).")
    if not any(t in ("exam", "assignment", "assessment") for t in types):
        lines.append("No exam, quiz or exercise sheet. The two checks of what is tested will show \"Not checked\" until you upload one.")
    notes = type_notes(checks) if checks else {}
    if notes:
        lines.append("Possibly the wrong file type (judged from the text; change it on 1 · Documents): " + " ".join(notes.values()))
    return lines


def _poll_many(client, course_id, started):
    """Processing status of several uploads in one table, until all are done or failed (or the wait ends)."""
    placeholder = st.empty()
    state = {aid: ("pending", 0, "") for _, aid in started}
    for _ in range(150):
        for _, aid in started:
            if state[aid][0] in ("done", "error"):
                continue
            data, err = safe_api_call(client.get_artifact_status, course_id, aid)
            if not err and data:
                state[aid] = (data.get("processing_status", "pending"), data.get("chunk_count", 0), data.get("processing_error") or "")
        rows = [{"File": name, "Status": state[aid][0].upper(), "Passages": state[aid][1], "Problem": state[aid][2][:200]} for name, aid in started]
        with placeholder.container():
            st.dataframe(rows, width="stretch", hide_index=True)
        if all(state[aid][0] in ("done", "error") for _, aid in started):
            break
        time.sleep(2)
    done = sum(1 for _, aid in started if state[aid][0] == "done")
    failed = [name for name, aid in started if state[aid][0] == "error"]
    if failed:
        st.error(f"{len(failed)} file(s) could not be processed: {', '.join(failed)}. The reason is in the Problem column.")
    if done == len(started):
        st.success(f"All {done} file(s) are ready. Review them below, or check the objectives and schedule found in Course setup.")
    elif not failed:
        st.warning("Some files are still processing; refresh in a moment.")


def create_course_form(client):
    with st.form("create_course"):
        a, b = st.columns(2)
        code  = a.text_input("Course code *", placeholder="MAAI-DL")
        title = b.text_input("Course title *", placeholder="Deep Learning")
        c, d, e = st.columns(3)
        level    = c.selectbox("Level", ["postgraduate", "undergraduate"])
        year     = d.number_input("Year", 2024, 2030, 2026)
        semester = e.selectbox("Semester", ["S1", "S2", "Full Year"])
        submitted = st.form_submit_button("Create course", type="primary")
    if submitted:
        if not code or not title:
            st.error("Course code and title are required."); return
        result, err = safe_api_call(client.create_course, {"code": code, "title": title, "level": level, "year": year, "semester": semester})
        if err:
            st.error(err)
        else:
            st.session_state["next_course"] = result["id"]
            st.session_state["nav_redirect"] = "1 · Documents"
            st.rerun()
