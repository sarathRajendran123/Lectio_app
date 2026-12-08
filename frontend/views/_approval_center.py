"""LECTIO — Approval Center Page"""
import streamlit as st
from utils.session_utils import get_client, safe_api_call
from components.ui_components import render_citations, render_draft_feedback, bloom_chip, empty_state, status_badge

CONTENT_LABELS = {
    "clo": "Learning objective", "quiz": "Quiz", "exercise": "Exercise",
    "assessment": "Assessment", "description": "Description", "slide_outline": "Slide outline",
}


STATUS_WORDS = {"pending": "Waiting for you", "approved": "Approved", "rejected": "Rejected", "revised": "Edited, waiting for approval"}


def show_approval_center(course_id=None):
    """All drafts with Approve / Edit / Reject. With a course_id (the Improve page) the course is fixed."""
    if course_id is None:
        st.title("Drafts to review")
    client = get_client()

    col1, col2, col3 = st.columns(3)
    status_filter  = col1.selectbox("Show", list(STATUS_WORDS), format_func=STATUS_WORDS.get, key=f"draft_status_{course_id}")
    if course_id is None:
        courses_data, _ = safe_api_call(client.list_courses)
        courses          = (courses_data or {}).get("courses", [])
        course_opts      = {"All Courses": None}
        course_opts.update({f"{c['code']} — {c['title']}": c["id"] for c in courses})
        selected_course_label = col2.selectbox("Course", list(course_opts.keys()))
        course_filter    = course_opts[selected_course_label]
    else:
        course_filter    = course_id
    projected_course = st.session_state.get("show_projection_for")
    if projected_course:
        from views._alignment_reports import render_projection
        render_projection(client, projected_course, compact=True)
        st.divider()

    if col3.button("Refresh", key=f"draft_refresh_{course_id}"):
        st.rerun()

    items, err = safe_api_call(client.list_approvals, status_filter, course_filter)
    if err:
        st.error(err); return
    items = items or []

    if not items:
        empty_state(f"Nothing here: {STATUS_WORDS[status_filter].lower()}",
                    "Drafts appear here after a check (Lectio writes them for the biggest gaps) or when you write one yourself."); return

    st.caption(f"Showing **{len(items)}** draft(s): {STATUS_WORDS[status_filter].lower()}")
    st.divider()

    for item in items:
        _render_approval_card(client, item, status_filter)


def _render_approval_card(client, item: dict, status_filter: str):
    type_label   = CONTENT_LABELS.get(item.get("content_type", ""), "")
    bloom        = item.get("bloom_level", "")
    confidence   = item.get("confidence_score", 0)
    content_id   = item["id"]

    header = (
        f"**{item.get('title','Untitled')}**  "
        f"&nbsp;`{type_label}`&nbsp;{bloom_chip(bloom)}&nbsp; "
        f"Source match: `{confidence:.0%}`"
    )

    with st.expander(header, expanded=(status_filter == "pending")):
        # ── Content display ────────────────────────────────────────────────
        st.markdown("**Suggested by AI (not used until you approve):**")
        st.markdown(
            f"""<div style="background:#f8f9fa; padding:1rem; border-radius:6px;
            border-left:4px solid #4F46E5; white-space:pre-wrap; font-size:0.9rem;">
            {item.get("content","").replace("<","&lt;").replace(">","&gt;").replace(chr(10), "&#10;")}
            </div>""",
            unsafe_allow_html=True,
        )

        render_citations(item.get("citations", []))

        # The Stakeholder agent's own check of this draft: never hidden, never shown as a pass when it failed.
        quality = item.get("quality")
        if quality and not quality["passed"]:
            st.warning(f"This draft did not pass the internal quality check ({quality['score']:.0%}, needs {quality['threshold']:.0%}) "
                       f"after {quality['attempts']} attempt(s). " + " ".join(quality.get("issues") or []))
        elif quality and quality.get("issues"):
            st.warning("This draft received a passing internal score but the check also recorded concerns: "
                       + " ".join(quality["issues"]) + " Lecturer review is required.")
        elif quality:
            st.caption(f"Internal quality check passed ({quality['score']:.0%}, {quality['attempts']} attempt(s)). This is a consistency check, not a judgement of teaching quality.")
        if quality:
            st.caption("A validated quote confirms source text, not that it supports the whole draft. The novelty check only compares previously rejected drafts, not existing learning objectives.")
        if item.get("rationale"):
            st.caption("Why this draft: " + item["rationale"])
        if st.checkbox("How was this draft produced?", key=f"trace_{content_id}"):
            produced, trace_error = safe_api_call(client.workbench, f"approvals/{content_id}/trace")
            if trace_error:
                st.error(trace_error)
            else:
                used = produced["1_intent"]["used"]
                st.write("Intent used: " + (f"version {used['version']}: {used['goals']}" if used else "none was stated"))
                summary = produced["summary"]
                st.write(f"Model calls: {summary['model_calls']} ({summary['cached_calls']} cached), quality checks: {summary['quality_checks']}, retries: {summary['retries']}.")
                st.caption("Event log integrity: " + ("verified" if produced["integrity"]["valid"] else "BROKEN: " + str(produced["integrity"].get("reason"))))
                with st.expander("Technical trace"):
                    st.dataframe(produced["5_model_calls_and_checks"], width="stretch", hide_index=True)

        history, history_error = safe_api_call(client.workbench, f"approvals/{content_id}/history")
        if history:
            original, edited = st.columns(2)
            original.caption("Original draft"); original.write(history["original"])
            edited.caption("Current proposal"); edited.write(item.get("content", ""))
            if history["decisions"]: st.dataframe(history["decisions"], width="stretch", hide_index=True)

        if False:
            st.caption(f"Status: {status_badge(item.get('approval_status',''))}")
            return

        if item.get("approval_status") in ("pending", "revised"):
            if st.button("What would this change in the scores?", key=f"whatif_{content_id}"):
                st.session_state[f"whatif_open_{content_id}"] = True
            if st.session_state.get(f"whatif_open_{content_id}"):
                render_what_if(client, item.get("course_id"), content_id)

        # ── Action buttons ─────────────────────────────────────────────────
        st.divider()
        action_key = f"action_{content_id}"
        current    = st.session_state.get(action_key, "")

        btn_col1, btn_col2, btn_col3 = st.columns(3)
        if btn_col1.button("Approve", key=f"app_{content_id}", type="primary"):
            st.session_state[action_key] = "approve"
        if btn_col2.button("Edit draft", key=f"edit_{content_id}"):
            st.session_state[action_key] = "revise"
        if btn_col3.button("Reject", key=f"rej_{content_id}"):
            st.session_state[action_key] = "reject"

        current = st.session_state.get(action_key, "")

        # ── Inline forms ───────────────────────────────────────────────────
        if current == "approve":
            comment = st.text_input("Optional comment", key=f"cmt_app_{content_id}")
            if st.button("Confirm Approval", key=f"conf_app_{content_id}", type="primary"):
                _, err = safe_api_call(client.approve, content_id, comment)
                if err:
                    st.error(err)
                else:
                    st.success("Approved and recorded.")
                    st.session_state["show_projection_for"] = item.get("course_id")
                    st.session_state.pop(action_key, None)
                    st.rerun()

        elif current == "revise":
            revision = st.text_area(
                "Edit content below then submit:",
                value=item.get("content", ""),
                key=f"rev_txt_{content_id}",
                height=200,
            )
            if st.button("Check this text (not saved)", key=f"chk_{content_id}"):
                if len(revision.strip()) < 8:
                    st.warning("Write at least a few words to check.")
                else:
                    kind = item.get("content_type") if item.get("content_type") in ("clo", "exercise", "quiz", "description", "slide_outline") else "assessment_suggestion"
                    feedback, err = safe_api_call(client.workbench, f"courses/{item.get('course_id')}/draft-feedback", "POST",
                                                  {"text": revision[:6000], "content_type": kind})
                    if err:
                        st.error(err)
                    st.session_state[f"fb_{content_id}"] = feedback
            if st.session_state.get(f"fb_{content_id}"):
                render_draft_feedback(st.session_state[f"fb_{content_id}"])
            comment = st.text_input("Revision reason (optional)", key=f"cmt_rev_{content_id}")
            if st.button("Submit Revision", key=f"conf_rev_{content_id}", type="primary"):
                if not revision.strip():
                    st.warning("Revision text cannot be empty.")
                else:
                    _, err = safe_api_call(client.revise, content_id, revision, comment)
                    if err:
                        st.error(err)
                    else:
                        st.success("Revision submitted.")
                        st.session_state.pop(action_key, None)
                        st.rerun()

        elif current == "reject":
            reason = st.text_input("Rejection reason (required):", key=f"rej_rsn_{content_id}")
            if st.button("Confirm Rejection", key=f"conf_rej_{content_id}"):
                if not reason.strip():
                    st.warning("Please provide a rejection reason.")
                else:
                    _, err = safe_api_call(client.reject, content_id, reason)
                    if err:
                        st.error(err)
                    else:
                        st.error("Rejected and recorded.")
                        st.session_state.pop(action_key, None)
                        st.rerun()


def render_what_if(client, course_id, content_id):
    """Scores now, with the drafts already approved, and with this draft too: a projection, labelled as one."""
    from components.ui_components import CHECK_NAMES
    base, err = safe_api_call(client.workbench, f"courses/{course_id}/projection")
    plus, err2 = safe_api_call(client.workbench, f"courses/{course_id}/projection?include={content_id}")
    if err or err2:
        st.error(err or err2); return
    before = {d["report_type"]: d for d in (base or {}).get("dimensions", [])}
    rows, closes = [], []
    for d in (plus or {}).get("dimensions", []):
        b = before.get(d["report_type"], {})
        if d.get("projected_score") is None:
            rows.append({"Question": CHECK_NAMES.get(d["report_type"], d["report_type"]), "Last check": "Not checked",
                         "With approved drafts": "—", "With this draft too": "—"}); continue
        rows.append({"Question": CHECK_NAMES.get(d["report_type"], d["report_type"]), "Last check": f"{d['verified_score']:.0%}",
                     "With approved drafts": f"{b.get('projected_score', d['verified_score']):.0%}",
                     "With this draft too": f"{d['projected_score']:.0%}"})
        closes += [a for a in d["addressed"] if a["draft_id"] == content_id]
    st.dataframe(rows, width="stretch", hide_index=True)
    if closes:
        st.caption("This draft would close: " + " | ".join(a["description"][:140] for a in closes))
    else:
        st.caption("This draft closes none of the findings Lectio can re-check this way (missing exam questions, untested topics, "
                   "missing objectives). New teaching only counts after you change your files and run the check again.")
    st.caption("Projection, not a result: only a new check after you change your real files gives a new score. Projections stop at 95%.")
