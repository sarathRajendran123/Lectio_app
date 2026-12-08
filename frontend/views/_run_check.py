"""Step 2: start the check of one course, follow it, pause or stop it."""
import streamlit as st
from utils.session_utils import get_client, safe_api_call
from components.ui_components import pick_course, CHECK_NAMES

AGENT_NAMES = {   # the agents a run goes through, in plain words
    "course_director": "Coordinator (reads the course)",
    "metadata_content_agent": "Objectives check",
    "content_assessment_agent": "Exam coverage check",
    "metadata_assessment_agent": "Objective testing check",
    "content_delivery_agent": "Delivery check",
    "content_generation_agent": "Draft writer",
    "stakeholder_agent": "Saves results and drafts",
}
FINISHED = ("completed", "failed", "waiting_for_human", "needs_review", "cancelled")


def show_run_check():
    from views._upload import audit_precheck
    st.title("Run check")
    st.caption("Step 2 of 4. Lectio's agents read your files and answer four questions about the course. "
               "A check takes a few minutes; you can leave this page and come back.")
    client = get_client()
    course = pick_course(client)
    if not course:
        return
    cid = course["id"]

    files, err = safe_api_call(client.list_artifacts, cid)
    if err:
        st.error(err); return
    artifacts = (files or {}).get("artifacts", [])
    done = [a for a in artifacts if a["processing_status"] == "done"]
    st.markdown("#### What will be checked")
    for question in CHECK_NAMES.values():
        st.write("- " + question)
    if done:
        st.caption("Files used: " + ", ".join(f"{a['original_filename'] or a['filename']} ({a['artifact_type']})" for a in done))

    checks, _ = safe_api_call(client.check_types, cid)
    missing = audit_precheck(files, checks)
    for line in missing:
        st.warning(line)
    confirmed = not missing or st.checkbox('Run the check anyway; questions without matching files will show "Not checked".',
                                           key=f"precheck_ok_{cid}")
    if st.button("Start check", type="primary", disabled=not confirmed or not done, width="stretch"):
        result, err = safe_api_call(client.run_audit, cid)
        if err:
            st.error(err)
        else:
            st.session_state["run_" + cid] = result["run_id"]
            st.rerun()

    run = st.session_state.get("run_" + cid)
    if not run:
        reports, _ = safe_api_call(client.list_reports, cid)
        if reports:
            latest = max(reports, key=lambda r: r["generated_at"])
            run = latest["run_id"]
            st.caption(f"Last finished check: {latest['generated_at'][:16].replace('T', ' ')}.")
    if not run:
        st.info("No check has run for this course yet.")
        return
    _show_run(client, run)


def _show_run(client, run):
    info, err = safe_api_call(client.get_run_status, run)
    if err:
        st.error(err); return
    status = info["status"]
    words = {"running": "RUNNING", "paused": "PAUSED", "completed": "FINISHED", "waiting_for_human": "FINISHED, drafts waiting for you",
             "needs_review": "FINISHED with notes", "failed": "FAILED", "cancelled": "CANCELLED", "pending": "WAITING TO START"}
    st.markdown("#### Progress: " + words.get(status, status.replace("_", " ").upper()))
    if info.get("error_message"):
        st.warning(info["error_message"])
    a, b, c = st.columns(3)
    if status not in FINISHED and a.button("Refresh", width="stretch"):
        st.rerun()
    if status == "running" and b.button("Pause", width="stretch"):
        _, err = safe_api_call(client.workbench, "runs/" + run + "/pause", "POST")
        st.error(err) if err else st.rerun()
    if status == "paused":
        st.caption("Paused. The step that was running finishes first. You can change your goals or rules (More > Settings and rules) now; they apply when the check continues.")
        if b.button("Continue", type="primary", width="stretch"):
            _, err = safe_api_call(client.workbench, "runs/" + run + "/resume", "POST")
            st.error(err) if err else st.rerun()
    if status in ("running", "paused") and c.button("Stop", width="stretch"):
        _, err = safe_api_call(client.workbench, "runs/" + run + "/cancel", "POST")
        st.error(err) if err else st.rerun()
    if status in FINISHED and status not in ("failed", "cancelled"):
        st.success("Done. Open 3. Results for the scores and findings" + (", and 4. Improve for the suggested drafts." if status == "waiting_for_human" else "."))
    steps, _ = safe_api_call(client.get_run_steps, run)
    if steps:
        rows = [{"Agent": AGENT_NAMES.get(s["agent_name"], s["agent_name"]), "Status": s["status"],
                 "Seconds": round((s.get("duration_ms") or 0) / 1000, 1), "Problem": s.get("error_message") or ""} for s in steps]
        st.dataframe(rows, width="stretch", hide_index=True)
