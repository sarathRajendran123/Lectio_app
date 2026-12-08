"""LECTIO — Streamlit Application Entry Point"""
import streamlit as st

st.set_page_config(
    page_title="LECTIO",
    layout="wide", initial_sidebar_state="auto",
)

st.markdown("""
<style>
:root { --lectio-ink:#182B3A; --lectio-accent:#24695D; }
/* Larger type: Streamlit sizes most text in rem, so one root size scales body, labels, captions, tabs and buttons together */
html { font-size:112.5%; }
[data-testid="stSidebar"] { background:#EDF1EF; border-right:1px solid #DCE3DF; }
.block-container { padding-top:2.5rem; max-width:1440px; }
h1 { font-size:2.5rem !important; letter-spacing:-.045em; font-weight:650 !important; }
h2 { font-size:1.9rem !important; letter-spacing:-.025em; }
h3 { font-size:1.45rem !important; letter-spacing:-.025em; }
[data-testid="stCaptionContainer"], .stCaption { font-size:.95rem; line-height:1.5; }
[data-testid="stWidgetLabel"] p { font-size:1rem; }
[data-testid="stSidebar"] [role="radiogroup"] label p { font-size:1.02rem; }
[data-testid="stMetric"] { background:white; border:1px solid #DEE4E0; border-radius:12px; padding:20px; }
[data-testid="stMetricLabel"] { color:#526461; }
[data-testid="stMetricLabel"] p { font-size:1rem; white-space:normal; overflow:visible; text-overflow:clip; }
[data-testid="stMetricValue"] { font-size:2.4rem; }
.stButton > button,.stDownloadButton > button { border-radius:8px; min-height:42px; }
button:focus-visible,input:focus-visible,textarea:focus-visible { outline:3px solid #B87928 !important; outline-offset:3px; }
[data-testid="stExpander"] { background:white; border-radius:10px; }
[data-testid="stTabs"] [role="tab"] { padding:12px 20px; }
@media(min-width:701px) { [data-testid="stSidebar"] { min-width:270px; } }
@media(max-width:700px) { html { font-size:106%; } .block-container { padding:1rem; } h1 {font-size:1.8rem !important;} h2 {font-size:1.5rem !important;} }
</style>
""", unsafe_allow_html=True)

for key, val in [("access_token",None),("refresh_token",None),("user",None)]:
    if key not in st.session_state:
        st.session_state[key] = val

if not st.session_state.access_token:
    from views._login import show_login
    show_login()
    st.stop()

user  = st.session_state.user or {}
roles = user.get("roles", [])

from utils.session_utils import get_client, safe_api_call, course_picker, go_to

# The whole workflow is three steps on one course; everything else is setup or administration.
PAGES = ["Home", "1 · Documents", "2 · Audit", "3 · Drafts", "Course setup"]
if any(r in roles for r in ["admin", "dept_head"]):
    PAGES.append("Admin")

with st.sidebar:
    st.markdown("## LECTIO")
    st.caption(f"**{user.get('full_name','User')}** · " + ", ".join(roles))
    course = course_picker(get_client())
    st.divider()
    if st.session_state.get("nav_selection") not in PAGES:
        st.session_state["nav_selection"] = PAGES[0]
    if "nav_redirect" in st.session_state:
        target = st.session_state.pop("nav_redirect")
        st.session_state["nav_selection"] = target if target in PAGES else PAGES[0]
    page = st.radio("Navigation", PAGES, label_visibility="collapsed", key="nav_selection")
    st.divider()
    if st.button("Logout", width="stretch"):
        from utils.session_utils import logout
        logout(); st.rerun()


def _show_home():
    from views._upload import create_course_form
    client = get_client()
    st.title("Lectio")
    st.write("Checks whether what your course promises, teaches, tests and delivers fit together, "
             "and drafts fixes you decide on. Nothing in your course changes without your approval.")
    if not course:
        st.subheader("Create your first course")
        create_course_form(client)
        return
    cid = course["id"]
    files, _ = safe_api_call(client.list_artifacts, cid)
    files = (files or {}).get("artifacts", [])
    reviews, _ = safe_api_call(client.workbench, f"courses/{cid}/file-reviews")
    reports, _ = safe_api_call(client.list_reports, cid)
    pending, _ = safe_api_call(client.list_approvals, "pending", cid)
    done = sum(1 for f in files if f["processing_status"] == "done")
    st.subheader(f"{course['code']} · {course['title']}")
    one, two, three = st.columns(3)
    with one.container(border=True):
        st.markdown("**1 · Documents**")
        st.metric("Files ready", f"{done} of {len(files)}")
        st.caption(f"{len(reviews or {})} file(s) reviewed. Upload the module manual, slides, exams and transcripts, "
                   "then let Lectio review each file.")
        if st.button("Open documents", key="home_docs", width="stretch", type="primary" if not files else "secondary"):
            go_to("1 · Documents")
    with two.container(border=True):
        st.markdown("**2 · Audit**")
        latest = (reports or [])[:4]
        if latest:
            when = latest[0]["generated_at"][:16].replace("T", " ")
            serious = sum((r.get("gap_count") or 0) for r in latest)
            st.metric("Last audit", when)
            st.caption(f"{serious} finding(s) across the four checks. The agents cross-check each other before you see them.")
        else:
            st.metric("Last audit", "none yet")
            st.caption("Compares the files with each other in four checks.")
        if st.button("Open audit", key="home_audit", width="stretch", type="primary" if files and not latest else "secondary"):
            go_to("2 · Audit")
    with three.container(border=True):
        st.markdown("**3 · Drafts**")
        st.metric("Waiting for you", len(pending or []))
        st.caption("Suggested objectives, questions and exercises. You approve, edit or reject each one.")
        if st.button("Open drafts", key="home_drafts", width="stretch", type="primary" if pending else "secondary"):
            go_to("3 · Drafts")
    with st.expander("Create another course"):
        create_course_form(client)


if page == "Home":
    _show_home()
elif page == "1 · Documents":
    from views._upload import show_upload; show_upload()
elif page == "2 · Audit":
    from views._alignment_reports import show_reports; show_reports()
elif page == "3 · Drafts":
    from views._approval_center import show_approval_center; show_approval_center()
elif page == "Course setup":
    from views._course_structure import show_course_structure; show_course_structure()
elif page == "Admin":
    from views._admin import show_admin; show_admin()
