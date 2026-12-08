"""LECTIO — Course Upload Page"""
import time
import streamlit as st
from utils.session_utils import get_client, safe_api_call, is_coordinator_or_above
from components.ui_components import status_badge, empty_state, confirm_action, remember_course


ARTIFACT_TYPES = ["syllabus", "slides", "assignment", "transcript", "module_manual", "other", "exam", "assessment", "schedule", "reading"]
FILE_TYPES     = ["pdf", "docx", "pptx", "txt", "md", "vtt"]


def show_upload():
    st.title("Upload files")
    st.caption("Step 1 of 4. Choose the course, add its files, and give each file the right type. Then go to 2. Run check.")
    client = get_client()

    # ── Course selector ────────────────────────────────────────────────────
    courses_data, err = safe_api_call(client.list_courses)
    if err:
        st.error(err); return

    courses = courses_data.get("courses", [])
    if not courses:
        if True:
            _create_course_form(client)
        else:
            empty_state("No Courses Yet", "Ask your coordinator to create a course.")
        return

    course_options = {f"{c['code']} — {c['title']}": c["id"] for c in courses}

    col1, col2 = st.columns([3, 1])
    with col1:
        selected_label = st.selectbox("Select Course", list(course_options.keys()), index=remember_course(course_options))
    with col2:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("New Course"):
            st.session_state["show_create_course"] = True

    if st.session_state.get("show_create_course"):
        _create_course_form(client)
        return

    course_id = course_options[selected_label]
    st.session_state["active_course"] = course_id

    st.divider()
    tab1, tab2 = st.tabs(["Add files", "Your files"])

    # ── TAB 1: Upload ──────────────────────────────────────────────────────
    with tab1:
        col1, col2 = st.columns(2)
        with col1:
            artifact_type = st.selectbox("File type", ARTIFACT_TYPES, index=ARTIFACT_TYPES.index("slides"),
                                         help="Used for every file unless you change it per file below.")
        with col2:
            uploaded_files = st.file_uploader(
                "Choose files", type=FILE_TYPES, accept_multiple_files=True,
                help="PDF, DOCX, PPTX, TXT, MD or VTT (max 50 MB each). You can select several files at once.",
            )

        if uploaded_files:
            st.markdown(f"**{len(uploaded_files)} file(s) selected.** Check the type of each file:")
            st.caption(TYPE_GUIDE)
            chosen = []
            for i, f in enumerate(uploaded_files):
                c1, c2 = st.columns([3, 2])
                c1.text(f"{f.name} ({f.size:,} bytes)")
                default = guess_artifact_type(f.name, artifact_type)
                kind = c2.selectbox("Type", ARTIFACT_TYPES, index=ARTIFACT_TYPES.index(default),
                                    key=f"upload_type_{i}_{f.name}", label_visibility="collapsed")
                chosen.append((f, kind))
            if st.button(f"Upload & Process {len(chosen)} file(s)", type="primary"):
                started, already = [], []
                for f, kind in chosen:
                    with st.spinner(f"Uploading {f.name}…"):
                        result, err = safe_api_call(client.upload_artifact, course_id, f.getvalue(), f.name, kind)
                    if err and "already uploaded" in str(err):
                        already.append(f.name)   # same file already in this course (e.g. the button was pressed twice)
                    elif err:
                        st.error(f"{f.name}: upload failed: {err}")
                    else:
                        started.append((f.name, result["id"]))
                if already:
                    st.info(f"{len(already)} file(s) are already in this course and were skipped: "
                            + ", ".join(already) + ". See Your files for their status.")
                if started:
                    st.success(f"{len(started)} of {len(chosen)} file(s) uploaded; processing runs in the background.")
                    _poll_many(client, course_id, started)

    # ── TAB 2: Artefact list ───────────────────────────────────────────────
    with tab2:
        _show_artifacts(client, course_id)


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
                     "\"Not checked\". If your lecture files were uploaded as syllabus, change their type on 1. Upload files > Your files.")
    if not any(t in ("exam", "assignment", "assessment") for t in types):
        lines.append("No exam, quiz or exercise sheet. The two checks of what is tested will show \"Not checked\" until you upload one.")
    notes = type_notes(checks) if checks else {}
    if notes:
        lines.append("Possibly the wrong file type (judged from the text; change it on 1. Upload files > Your files): " + " ".join(notes.values()))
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
        st.success(f"All {done} file(s) processed. See **3. Results > Objectives found** for the objectives that were read.")
    elif not failed:
        st.warning("Some files are still processing; check the **Your files** tab in a moment.")


def _poll_processing(client, course_id, artifact_id):
    placeholder = st.empty()
    consecutive_errors = 0
    for _ in range(90):
        time.sleep(2)
        status_data, err = safe_api_call(
            client.get_artifact_status, course_id, artifact_id
        )
        if err:
            consecutive_errors += 1
            # Tolerate occasional network hiccups instead of dying silently
            # on the first one — but give up and tell the user after a few
            # in a row, rather than looping forever with no feedback.
            with placeholder.container():
                st.info(f"Checking status… (connection hiccup, retrying: {err})")
            if consecutive_errors >= 5:
                st.error(
                    f"Lost contact with the server while polling: {err}. "
                    "Check the **Your files** tab — processing may "
                    "still be running in the background."
                )
                break
            continue
        consecutive_errors = 0
        s = status_data.get("processing_status", "pending")
        chunks = status_data.get("chunk_count", 0)
        with placeholder.container():
            st.info(f"Status: {status_badge(s)} | Chunks: {chunks}")
        if s in ("done", "error"):
            if s == "done":
                st.success(f"Processing complete — {chunks} chunks indexed.")
                st.caption(
                    "If this course had no Learning Objectives yet, LECTIO just "
                    "scanned this file for any it could find — check the "
                    "**More > Course plan** page."
                )
            else:
                st.error(f"Processing error: {status_data.get('processing_error','')}")
            break
    else:
        st.warning("Still processing — check the **Your files** tab in a moment; this is taking longer than usual.")
        
def _poll_run(client, run_id):
    placeholder = st.empty()
    for _ in range(60):
        time.sleep(3)
        data, err = safe_api_call(client.get_run_status, run_id)
        if err:
            break
        s = data.get("status", "running")
        # total_tokens can be present but explicitly None while a run is
        # still in progress (the DB column has no default, only gets set
        # once the workflow finishes) — dict.get(key, 0) only falls back to
        # 0 when the key is MISSING, not when it's present but None, so it
        # was still returning None here and crashing the ":," format spec.
        tokens = data.get("total_tokens") or 0
        with placeholder.container():
            st.info(f"Run status: {status_badge(s)} | Tokens: {tokens:,}")
        if s in ("completed", "failed", "waiting_for_human", "needs_review", "cancelled"):
            if s == "completed":
                st.success("Check finished. Open 3. Results.")
                # A "completed" status doesn't guarantee generation worked —
                # error_message can carry a non-fatal warning (e.g. every
                # content-generation attempt failed due to an LLM API issue)
                # even though the workflow itself didn't crash.
                if data.get("error_message"):
                    st.warning(f"Note: {data['error_message']}")
            elif s == "waiting_for_human":
                st.warning("Check finished. Suggested drafts are waiting in 4. Improve.")
            elif s == "needs_review":
                st.warning("Check finished with notes. Open 3. Results.")
                if data.get("error_message"):
                    st.warning(f"Note: {data['error_message']}")
            elif s == "cancelled":
                st.warning("Check was cancelled. 3. Results shows anything saved.")
            else:
                st.error(f"Audit failed: {data.get('error_message','')}")
            break
        if _ == 59:
            st.warning("The check is taking longer than expected. Look at 3. Results in a few minutes.")


def _show_artifacts(client, course_id):
    data, err = safe_api_call(client.list_artifacts, course_id)
    if err:
        st.error(err); return

    artifacts = data.get("artifacts", []) if isinstance(data, dict) else data
    if st.session_state.get("type_change_note"):
        st.success(st.session_state.pop("type_change_note"))
    if not artifacts:
        empty_state("No files yet", "Add course files in the Add files tab.")
        return
    checks, check_err = safe_api_call(client.check_types, course_id)
    if check_err:
        st.caption("The check of file types from their text is unavailable: " + check_err)
    suggested = {f["artifact_id"]: f for f in (checks or {}).get("files", [])}
    notes = type_notes(checks)
    if notes:
        st.warning(f"{len(notes)} file(s) may have the wrong type. Lectio read their text and they look like another kind "
                   "of file. They are opened below; nothing changes until you click.")

    for a in artifacts:
        with st.expander(
            f"{status_badge(a['processing_status'])} "
            f"**{a['original_filename'] or a['filename']}** "
            f"| {a['artifact_type']} | {(a['file_size_bytes'] or 0) // 1024} KB" + (" | CHECK TYPE" if a["id"] in notes else ""),
            expanded=a["id"] in notes,
        ):
            if a["id"] in notes:
                guess = suggested[a["id"]]["suggested_type"]
                n1, n2 = st.columns([3, 1])
                n1.warning(notes[a["id"]])
                if n2.button(f"Use {guess.replace('_', ' ')}", key=f"use_type_{a['id']}", type="primary", width="stretch"):
                    st.session_state[f"type_{a['id']}"] = guess
                    st.session_state[f"apply_type_{a['id']}"] = True
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Chunks", a.get("chunk_count", 0))
            col2.metric("Pages", a.get("page_count") or "—")
            col3.metric("Slides", a.get("slide_count") or "—")
            col4.metric("Words", a.get("word_count") or "—")
            if a.get("processing_error"):
                st.error(a["processing_error"])
            t1, t2 = st.columns([3, 1])
            new_type = t1.selectbox("Type", ARTIFACT_TYPES, index=ARTIFACT_TYPES.index(a["artifact_type"]) if a["artifact_type"] in ARTIFACT_TYPES else 0,
                                    key=f"type_{a['id']}", help=TYPE_GUIDE)
            if new_type != a["artifact_type"] and (st.session_state.pop(f"apply_type_{a['id']}", False)
                                                   or t2.button("Change type", key=f"set_type_{a['id']}", width="stretch")):
                done, err = safe_api_call(client.change_artifact_type, course_id, a["id"], new_type)
                if err:
                    st.error(err)
                else:
                    note = f"Type changed to {new_type}. Run the check again (2. Run check) to update the results."
                    if done.get("assessments_removed"):
                        note += f" {done['assessments_removed']} exam item(s) read from this file were removed."
                    if done.get("objectives_kept"):
                        note += (f" {done['objectives_kept']} learning objective(s) were read from this file under its old type; "
                                 "they stay until you review them in 3. Results > Objectives found.")
                    st.session_state["type_change_note"] = note
                    st.rerun()
            if confirm_action(
                key=f"del_{a['id']}",
                label="Delete",
                message=f"Permanently delete **{a['original_filename']}** and all its indexed chunks?",
            ):
                _, err = safe_api_call(client.delete_artifact, course_id, a["id"])
                if err:
                    st.error(err)
                else:
                    st.success("Deleted."); st.rerun()


def _create_course_form(client):
    st.markdown("### Create New Course")
    with st.form("create_course"):
        col1, col2 = st.columns(2)
        code     = col1.text_input("Course Code *", placeholder="CS301")
        title    = col2.text_input("Course Title *", placeholder="Data Structures")
        col3, col4, col5 = st.columns(3)
        level    = col3.selectbox("Level", ["undergraduate", "postgraduate"])
        year     = col4.number_input("Year", 2024, 2030, 2025)
        semester = col5.selectbox("Semester", ["S1", "S2", "Full Year"])
        credits  = st.number_input("Credits", 1, 120, 16)
        desc     = st.text_area("Description (optional)")
        submitted = st.form_submit_button("Create Course", type="primary")

    if submitted:
        if not code or not title:
            st.error("Course code and title are required.")
            return
        data = {"code": code, "title": title, "level": level,
                "year": year, "semester": semester, "credits": credits}
        if desc:
            data["description"] = desc
        result, err = safe_api_call(client.create_course, data)
        if err:
            st.error(err)
        else:
            st.success(f"Course **{result['code']}** created!")
            st.session_state.pop("show_create_course", None)
            st.rerun()
