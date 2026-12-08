"""Step 3: how the course did. Scores, the objectives Lectio found and where, and the findings board."""
import streamlit as st
from utils.session_utils import get_client, safe_api_call
from components.ui_components import pick_course

HOW_FOUND = {   # objective code prefix -> how the objective came into Lectio
    "EXT": "Read from your file",
    "DER": "Written by AI (no objectives were stated)",
}


def show_results():
    from views._alignment_reports import render_scores
    from views._findings_board import show_findings_board
    st.title("Results")
    st.caption("Step 3 of 4. Scores are heuristic indicators from the matching text Lectio found, not percentages of course quality.")
    client = get_client()
    course = pick_course(client)
    if not course:
        return
    cid = course["id"]
    tabs = st.tabs(["Scores", "Objectives found", "Findings board"])
    with tabs[0]:
        render_scores(client, cid)
    with tabs[1]:
        show_objectives(client, cid)
    with tabs[2]:
        show_findings_board(client, cid)


def objective_rows(structure: dict, matrix: dict, files: dict) -> list:
    """One row per objective: wording, how it was found, its source file, level, and what the last check said."""
    checked = {r["outcome"]: r for r in (matrix or {}).get("rows", [])}
    rows = []
    for module in (structure or {}).get("modules", []):
        for o in module.get("objectives", []):
            code = o.get("code") or ""
            row = checked.get(code, {})
            how = HOW_FOUND.get(code.split("-")[0], "Added by you or from an approved draft") if code else "Added by you or from an approved draft"
            score = row.get("content_score")
            taught = ("Not checked" if row.get("content") in (None, "unknown", "not_assessable") and score is None
                      else f"{row.get('content', '').replace('_', ' ')}" + (f" ({score:.0%})" if isinstance(score, (int, float)) else ""))
            rows.append({"Code": code, "Objective": o["text"], "How it was found": how,
                         "Source file": files.get(o.get("source_document_id") or "", "—"),
                         "Thinking level": o.get("bloom_level") or "not set",
                         "Taught?": taught if row else "No check yet",
                         "Tested?": row.get("assessment", "No check yet") if row else "No check yet",
                         "Part of": module["title"]})
    return rows


def show_objectives(client, cid):
    from views._workbench import review_objectives
    structure, err = safe_api_call(client.workbench, f"courses/{cid}/structure")
    if err:
        st.error(err); return
    matrix, _ = safe_api_call(client.workbench, f"courses/{cid}/matrix")
    artifacts, _ = safe_api_call(client.list_artifacts, cid)
    files = {a["id"]: (a.get("original_filename") or a["filename"]) for a in (artifacts or {}).get("artifacts", [])}
    rows = objective_rows(structure, matrix, files)
    if not rows:
        st.info("No learning objectives yet. They are read from a syllabus or module handbook when a check starts; "
                "if none are stated, Lectio writes suggestions and marks them \"Written by AI\".")
        return
    found = sum(r["How it was found"] == "Read from your file" for r in rows)
    written = sum(r["How it was found"].startswith("Written by AI") for r in rows)
    st.write(f"{len(rows)} objectives: {found} read from your files, {written} written by AI, {len(rows) - found - written} added by you or from drafts.")
    if (matrix or {}).get("stale"):
        st.warning("Your files changed after the last check. Run the check again before relying on the Taught and Tested columns.")
    st.dataframe(rows, width="stretch", hide_index=True)
    st.caption("Objectives written by AI are suggestions. Check them before relying on the scores; edit or confirm them below.")
    with st.expander("Edit an objective"):
        review_objectives(client, cid, f"courses/{cid}")
