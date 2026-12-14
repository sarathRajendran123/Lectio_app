"""Step 3 · Drafts: decide on suggested content, write new drafts, and apply what you approved."""
import json
import streamlit as st
from utils.session_utils import get_client, safe_api_call, current_course
from components.ui_components import render_citations, render_draft_feedback, bloom_chip, empty_state, status_badge

CONTENT_LABELS = {
    "clo": "Learning objective", "quiz": "Quiz", "exercise": "Exercise", "assessment": "Assessment",
    "assessment_suggestion": "Assessment idea", "description": "Module description", "slide_outline": "Slide outline",
}


def show_approval_center():
    st.title("3 · Drafts")
    st.caption("Every draft quotes your course material and was checked by the Stakeholder agent. Nothing changes in your "
               "course until you approve a draft and then apply it.")
    client = get_client()
    course = current_course()
    if not course:
        st.info("Create a course first."); return
    cid = course["id"]
    pending, err = safe_api_call(client.list_approvals, "pending", cid)
    if err:
        st.error(err); return
    pending = pending or []
    written = st.session_state.pop("drafts_written", None)
    if written:
        _show_side_by_side(written)
    wait, write, apply, history = st.tabs([f"Waiting for you ({len(pending)})", "Write a new draft", "Apply approved drafts", "History"])
    with wait:
        projected = st.session_state.get("show_projection_for")
        if projected == cid:
            from views._alignment_reports import render_projection
            render_projection(client, cid, compact=True)
            st.divider()
        if not pending:
            empty_state("Nothing waiting", "Drafts appear here after an audit, or when you draft a fix from a file review or a finding.")
        for item in pending:
            _render_approval_card(client, item, "pending")
    with write:
        _write_draft(client, cid)
    with apply:
        _apply_approved(client, cid)
    with history:
        status = st.segmented_control("Status", ["approved", "revised", "rejected"], default="approved", format_func=str.title)
        items, err = safe_api_call(client.list_approvals, status or "approved", cid)
        if err:
            st.error(err)
        for item in items or []:
            _render_approval_card(client, item, status or "approved")
        if not items:
            st.caption("None yet.")


def _objectives(client, course_id):
    modules, _ = safe_api_call(client.list_modules, course_id)
    found = []
    for m in modules or []:
        clos, _ = safe_api_call(client.list_clos, course_id, m["id"]);
        found.extend(clos or [])
    return found


def _write_draft(client, course_id):
    st.caption("Ask for new content in your own words. Lectio finds the relevant passages and quotes them in the draft.")
    objectives = _objectives(client, course_id)
    with st.form("generate" + course_id):
        kind = st.selectbox("What do you need?", ["exercise", "quiz", "clo", "slide_outline", "description", "assessment_suggestion"],
                            format_func=CONTENT_LABELS.get)
        purpose = st.text_area("What should it be about?", placeholder="An exercise on the complexity of binary search")
        chosen = st.multiselect("Related learning objectives (optional)", objectives, format_func=lambda o: o["text"][:120])
        alternatives = st.slider("Alternatives to compare", 1, 3, 1)
        with st.expander("More options"):
            constraints = st.text_area("Constraints", placeholder="Level, format, target Bloom level, duration…")
            profiles, _ = safe_api_call(client.workbench, "system/agent-profiles")
            styles = st.multiselect("Prompt styles", (profiles or {}).get("prompt_styles", ["conceptual", "applied", "reflective"]), default=["applied"])
            models = st.multiselect("Model variants", (profiles or {}).get("models", []))
            depth = st.multiselect("Level of detail", (profiles or {}).get("granularity", ["brief", "standard", "detailed"]), default=["standard"])
        submit = st.form_submit_button("Write draft", type="primary")
    if submit:
        if len(purpose.strip()) < 8:
            st.warning("Describe what the draft should be about in a few words."); return
        with st.spinner("Finding the relevant passages and writing…"):
            result, err = safe_api_call(client.workbench, f"courses/{course_id}/generate", "POST", {
                "content_type": kind, "purpose": purpose, "constraints": constraints, "objective_ids": [o["id"] for o in chosen],
                "alternatives": alternatives, "models": models, "prompt_styles": styles or ["applied"], "granularity": depth or ["standard"]})
        if err:
            st.error(err)
        else:
            # Rerun so the 'Waiting for you' tab and its count include the new draft straight away.
            st.session_state["drafts_written"] = list(result or [])
            st.rerun()


def _show_side_by_side(items: list):
    """The variants of one request next to each other, so the lecturer compares before deciding (Stakeholder role)."""
    if len(items) == 1:
        st.success(f"Saved. Decide on '{items[0].get('title') or 'the draft'}' in 'Waiting for you'.")
        return
    with st.container(border=True):
        st.markdown(f"**{len(items)} variants to compare.** Each one is also waiting for you as its own card: "
                    "approve the one you prefer and reject the others; your reasons shape the next drafts.")
        for col, item in zip(st.columns(len(items)), items):
            with col:
                st.markdown("**" + (item.get("title") or "Draft") + "**")
                st.caption(" · ".join(x for x in (item.get("model_used"), item.get("granularity")) if x))
                if item.get("rationale"):
                    st.caption("Why this variant: " + item["rationale"][:400])
                q = item.get("quality") or {}
                if q.get("score") is not None:
                    st.caption(f"Quality check: {q['score']:.0%} ({'passed' if q.get('passed') else 'below the bar'})")
                st.write(item.get("content") or "")
                render_citations(item.get("citations", []))


def _apply_approved(client, course_id):
    st.caption("Applying adds an approved draft to the course model (a new objective, a module description or an assessment). "
               "Your uploaded files never change. Run the audit again afterwards for a verified score.")
    approved, err = safe_api_call(client.list_approvals, "approved", course_id)
    if err:
        st.error(err); return
    if not approved:
        st.info("No approved drafts yet."); return
    item = st.selectbox("Approved draft", approved, format_func=lambda i: f"{CONTENT_LABELS.get(i.get('content_type'), '')}: {i.get('title') or i['id']}")
    modules, _ = safe_api_call(client.list_modules, course_id)
    module = st.selectbox("Add it to module", modules or [None], format_func=lambda m: m["title"] if m else "Create a module in Course setup first")
    text = st.text_area("Objective wording (for objectives only; must come from the approved draft)",
                        value=item.get("content", "") if item.get("content_type") == "clo" else "")
    if st.button("Apply to course model", type="primary"):
        result, err = safe_api_call(client.workbench, f"approvals/{item['id']}/apply", "POST",
                                    {"module_id": module["id"] if module else None, "outcome_text": text or None})
        st.error(err) if err else st.success("Applied. Run the audit again to see the effect.")
    st.divider()
    if st.button("Prepare evidence and decision export"):
        export, err = safe_api_call(client.workbench, f"courses/{course_id}/export")
        if err:
            st.error(err)
        else:
            st.download_button("Download (JSON)", json.dumps(export, indent=2, ensure_ascii=False), file_name="lectio-course-export.json",
                               mime="application/json")


def _render_approval_card(client, item: dict, status_filter: str):
    type_label   = CONTENT_LABELS.get(item.get("content_type", ""), "")
    bloom        = item.get("bloom_level", "")
    confidence   = item.get("confidence_score", 0)
    content_id   = item["id"]

    header = (
        f"**{item.get('title','Untitled')}**  "
        f"&nbsp;`{type_label}`&nbsp;{bloom_chip(bloom)}&nbsp; "
        f"Evidence heuristic: `{confidence:.0%}`"
    )

    with st.expander(header, expanded=(status_filter == "pending")):
        # ── Content display ────────────────────────────────────────────────
        st.markdown("**Generated Content:**")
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
