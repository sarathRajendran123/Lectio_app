"""LECTIO — Course Upload Page"""
import time
import streamlit as st
from utils.session_utils import get_client, safe_api_call, is_coordinator_or_above
from components.ui_components import status_badge, empty_state, confirm_action


ARTIFACT_TYPES = ["syllabus", "slides", "assignment", "transcript", "module_manual", "other", "exam", "assessment", "schedule", "reading"]
FILE_TYPES     = ["pdf", "docx", "pptx", "txt", "md", "vtt"]


def show_upload():
    st.title("Upload Course Artefacts")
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
        selected_label = st.selectbox("Select Course", list(course_options.keys()))
    with col2:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("New Course"):
            st.session_state["show_create_course"] = True

    if st.session_state.get("show_create_course"):
        _create_course_form(client)
        return

    course_id = course_options[selected_label]

    st.divider()
    tab1, tab2, tab3 = st.tabs(["Upload Files", "Uploaded Artefacts", "Run Audit"])

    # ── TAB 1: Upload ──────────────────────────────────────────────────────
    with tab1:
        col1, col2 = st.columns(2)
        with col1:
            artifact_type = st.selectbox("Artefact Type", ARTIFACT_TYPES,
                                         help="Used for every file unless you change it per file below.")
        with col2:
            uploaded_files = st.file_uploader(
                "Choose files", type=FILE_TYPES, accept_multiple_files=True,
                help="PDF, DOCX, PPTX, TXT, MD or VTT (max 50 MB each). You can select several files at once.",
            )

        if uploaded_files:
            st.markdown(f"**{len(uploaded_files)} file(s) selected.** Check the type of each file:")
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
                            + ", ".join(already) + ". See Uploaded Artefacts for their status.")
                if started:
                    st.success(f"{len(started)} of {len(chosen)} file(s) uploaded; processing runs in the background.")
                    _poll_many(client, course_id, started)

    # ── TAB 2: Artefact list ───────────────────────────────────────────────
    with tab2:
        _show_artifacts(client, course_id)

    # ── TAB 3: Run audit ───────────────────────────────────────────────────
    with tab3:
        st.markdown("### Run Full Alignment Audit")
        st.info(
            "The audit analyses all uploaded artefacts, checks alignment across "
            "4 dimensions, and generates content to fill identified gaps."
        )
        if st.button("Start Audit", type="primary"):
            result, err = safe_api_call(client.run_audit, course_id)
            if err:
                st.error(err)
            else:
                run_id = result["run_id"]
                st.success(f"Audit started! Run ID: `{run_id[:8]}…`")
                st.session_state["active_run_id"] = run_id

        if st.session_state.get("active_run_id"):
            _poll_run(client, st.session_state["active_run_id"])

_NAME_HINTS = [   # file-name words (English and German) that say what a document is; first match wins
    ("module_manual", ("modulhandbuch", "module_manual", "module manual", "modulbeschreibung", "handbook")),
    ("syllabus",      ("syllabus", "lehrplan")),
    ("exam",          ("exam", "klausur", "prüfung", "pruefung")),
    ("transcript",    ("transcript", "transkript", ".vtt")),
    ("assignment",    ("assignment", "exercise", "übung", "uebung", "aufgabe", "worksheet")),
    ("schedule",      ("schedule", "zeitplan", "semesterplan")),
]


def guess_artifact_type(filename: str, default: str) -> str:
    """Suggested type from the file name; the lecturer can change it. Falls back to the chosen default."""
    name = (filename or "").lower()
    for kind, words in _NAME_HINTS:
        if any(w in name for w in words):
            return kind
    return default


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
        st.success(f"All {done} file(s) processed. Check the **Course Structure** page for the objectives and schedule found.")
    elif not failed:
        st.warning("Some files are still processing; check the **Uploaded Artefacts** tab in a moment.")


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
                    "Check the **Uploaded Artefacts** tab — processing may "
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
                    "**Course Structure** page."
                )
            else:
                st.error(f"Processing error: {status_data.get('processing_error','')}")
            break
    else:
        st.warning("Still processing — check the **Uploaded Artefacts** tab in a moment; this is taking longer than usual.")
        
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
                st.success("Audit complete! Check Alignment Reports.")
                # A "completed" status doesn't guarantee generation worked —
                # error_message can carry a non-fatal warning (e.g. every
                # content-generation attempt failed due to an LLM API issue)
                # even though the workflow itself didn't crash.
                if data.get("error_message"):
                    st.warning(f"Note: {data['error_message']}")
            elif s == "waiting_for_human":
                st.warning("Audit complete — items awaiting your review in Approval Center.")
            elif s == "needs_review":
                st.warning("Audit finished with issues requiring review. Check Alignment Reports and the audit details.")
                if data.get("error_message"):
                    st.warning(f"Note: {data['error_message']}")
            elif s == "cancelled":
                st.warning("Audit was cancelled. Check Alignment Reports for any saved results.")
            else:
                st.error(f"Audit failed: {data.get('error_message','')}")
            break
        if _ == 59:
            st.warning("Audit is taking longer than expected. Check back in Alignment Reports.")


def _show_artifacts(client, course_id):
    data, err = safe_api_call(client.list_artifacts, course_id)
    if err:
        st.error(err); return

    artifacts = data.get("artifacts", []) if isinstance(data, dict) else data
    if not artifacts:
        empty_state("No Artefacts Yet", "Upload course files in the Upload tab.")
        return

    for a in artifacts:
        with st.expander(
            f"{status_badge(a['processing_status'])} "
            f"**{a['original_filename'] or a['filename']}** "
            f"| {a['artifact_type']} | {(a['file_size_bytes'] or 0) // 1024} KB",
            expanded=False,
        ):
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Chunks", a.get("chunk_count", 0))
            col2.metric("Pages", a.get("page_count") or "—")
            col3.metric("Slides", a.get("slide_count") or "—")
            col4.metric("Words", a.get("word_count") or "—")
            if a.get("processing_error"):
                st.error(a["processing_error"])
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
