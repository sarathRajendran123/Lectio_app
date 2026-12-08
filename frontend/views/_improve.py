"""Step 4: fix what the check found. Review AI drafts, see what each would change, write new ones, use the approved ones."""
import streamlit as st
from utils.session_utils import get_client
from components.ui_components import pick_course, CHECK_NAMES

RUBRIC = [   # how each score is made, in plain words; the thresholds are the agents' own
    {"Question": CHECK_NAMES["metadata_content"], "What is measured": "For each objective, how closely the best matching slide, transcript or reading passages fit it",
     "Pass": "75% or more", "Warning": "55 to 74%", "A draft can raise it by": "An approved objective draft for a missing objective (model-review finding)"},
    {"Question": CHECK_NAMES["content_assessment"], "What is measured": "For each exam question, how well the teaching material supports it; taught topics with no question are listed",
     "Pass": "75% or more", "Warning": "55 to 74%", "A draft can raise it by": "An approved quiz or exercise on a topic that is taught but not tested"},
    {"Question": CHECK_NAMES["metadata_assessment"], "What is measured": "Share of objectives that at least one exam question tests",
     "Pass": "80% or more", "Warning": "60 to 79%", "A draft can raise it by": "An approved quiz or exercise for an untested objective"},
    {"Question": CHECK_NAMES["content_delivery"], "What is measured": "Share of planned weekly topics found in slides; with a transcript, share of planned slide content said in class",
     "Pass": "75% or more", "Warning": "55 to 74%", "A draft can raise it by": "Nothing: only new slides or a transcript and a new check change it"},
]


def show_improve():
    from views._approval_center import show_approval_center
    from views._alignment_reports import render_projection
    from views._workbench import create_drafts, use_and_export
    st.title("Improve")
    st.caption("Step 4 of 4. Everything here is a suggestion until you approve it, and your uploaded files are never changed.")
    client = get_client()
    course = pick_course(client)
    if not course:
        return
    cid = course["id"]
    tabs = st.tabs(["Drafts to review", "Scores if you approve", "Write a new draft", "Use approved drafts"])
    with tabs[0]:
        st.caption("After each check Lectio writes drafts for the biggest gaps. Open one to read it, see what it would change "
                   "in the scores, and approve, edit or reject it. A rejection reason is remembered for later drafts.")
        show_approval_center(cid)
    with tabs[1]:
        render_projection(client, cid)
        st.markdown("#### How the scores are made")
        st.dataframe(RUBRIC, width="stretch", hide_index=True)
        st.caption("A projection counts the findings an approved draft would close, weighted by importance (critical 2, warning 1, "
                   "info 0.5, at least 3 in total so one finding never explains the whole gap), and stops at 95%. "
                   "Only a new check after you change your real files gives a measured score.")
    with tabs[2]:
        create_drafts(client, cid, f"courses/{cid}")
    with tabs[3]:
        use_and_export(client, cid, f"courses/{cid}")
