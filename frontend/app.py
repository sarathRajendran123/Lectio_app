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

with st.sidebar:
    st.markdown("## LECTIO")
    st.caption(f"**{user.get('full_name','User')}**")
    st.caption(" ".join(f"`{r}`" for r in roles))
    st.divider()

    # Four steps in the order of the work; everything else is folded under More.
    MAIN = [("1. Upload files", "upload"), ("2. Run check", "run"), ("3. Results", "results"), ("4. Improve", "improve")]
    MORE = [("Home", "dashboard"), ("Course plan", "structure"), ("Goals, rules and details", "workbench"),
            ("Score details", "reports"), ("All drafts, all courses", "approvals"), ("Topic map", "knowledge_graph"),
            ("History and stats", "analytics"), ("System status", "system")]
    if any(r in roles for r in ["admin","dept_head"]):
        MORE.append(("Admin", "admin"))
    by_label = dict(MAIN + MORE)
    by_key   = {v: k for k, v in MAIN + MORE}
    if "page" not in st.session_state:
        st.session_state.update(page="dashboard", nav_main=None, nav_more="Home")
    if "nav_redirect" in st.session_state:   # other pages send the reader on with a page key
        target = st.session_state.pop("nav_redirect")
        target = target if target in by_key else by_label.get(target, "dashboard")
        st.session_state.update(page=target, nav_main=by_key[target] if target in dict(MAIN).values() else None,
                                nav_more=by_key[target] if target not in dict(MAIN).values() else None)

    def _chosen(source, other):
        label = st.session_state[source]
        if label:
            st.session_state.page = by_label[label]
            st.session_state[other] = None

    st.radio("Steps", [m[0] for m in MAIN], key="nav_main", index=None, label_visibility="collapsed",
             on_change=_chosen, args=("nav_main", "nav_more"))
    with st.expander("More", expanded=st.session_state.page not in dict(MAIN).values()):
        st.radio("More pages", [m[0] for m in MORE], key="nav_more", index=None, label_visibility="collapsed",
                 on_change=_chosen, args=("nav_more", "nav_main"))
    page_key = st.session_state.page if st.session_state.page in by_key else "dashboard"
    st.divider()
    if st.button("Logout", width="stretch"):
        from utils.session_utils import logout
        logout(); st.rerun()


def _show_dashboard():
    from utils.session_utils import get_client, safe_api_call
    from components.ui_components import empty_state
    st.title("Home")
    st.write(f"Welcome, {user.get('full_name','User')}. Lectio checks whether your course objectives, teaching and exams fit together, "
             "and suggests fixes that you approve or reject.")
    client = get_client()
    stats,err = safe_api_call(client.workbench,'dashboard')
    if err: st.error(err)
    if stats:
        columns=st.columns(3)
        labels={'courses':'Courses','documents_processed':'Files read','audits_completed':'Checks finished','pending':'Drafts waiting for you','approved':'Approved drafts','rejected':'Rejected drafts'}
        for index,(key,label) in enumerate(labels.items()):columns[index%3].metric(label,stats[key])
    courses_data,_ = safe_api_call(client.list_courses)
    courses=(courses_data or {}).get('courses',[])
    pending,_ = safe_api_call(client.list_approvals,'pending')

    st.divider()
    col_l, col_r = st.columns([2,1])

    with col_l:
        st.markdown("#### Your courses")
        if not courses:
            empty_state("No courses yet","Start with **1. Upload files** in the sidebar.")
        for c in courses[:5]:
            a,b,cc = st.columns([3,1,2])
            a.markdown(f"**{c['code']}** · {c['title'][:40]}")
            b.caption(c.get("level","") or "")
            cc.caption(f"{c.get('artifact_count',0)} files")
            st.divider()

    with col_r:
        st.markdown("#### The four steps")
        for label, key, text in [("1. Upload files", "upload", "Add the course files and give each the right type."),
                                 ("2. Run check", "run", "The agents compare objectives, teaching and exams."),
                                 ("3. Results", "results", "Scores, the objectives found, and the findings board."),
                                 ("4. Improve", "improve", "Review AI drafts and see how scores would change.")]:
            if st.button(label, key="home_" + key, width="stretch",
                         type="primary" if key == "improve" and pending else "secondary"):
                st.session_state["nav_redirect"] = key
                st.rerun()
            st.caption(text + (f" {len(pending)} draft(s) wait for you." if key == "improve" and pending else ""))


if page_key == "dashboard":
    _show_dashboard()
elif page_key == "upload":
    from views._upload import show_upload; show_upload()
elif page_key == "run":
    from views._run_check import show_run_check; show_run_check()
elif page_key == "results":
    from views._results import show_results; show_results()
elif page_key == "improve":
    from views._improve import show_improve; show_improve()
elif page_key == "structure":
    from views._course_structure import show_course_structure; show_course_structure()
elif page_key == "knowledge_graph":
    from views._knowledge_graph import show_knowledge_graph; show_knowledge_graph()
elif page_key == "reports":
    from views._alignment_reports import show_reports; show_reports()
elif page_key == "generated":
   from views._generated_content import show_generated_content; show_generated_content()
elif page_key == "approvals":
    from views._approval_center import show_approval_center; show_approval_center()
elif page_key == "analytics":
    from views._analytics import show_analytics; show_analytics()
elif page_key == "admin":
    from views._admin import show_admin; show_admin()

elif page_key == "workbench":
    from views._workbench import show_workbench; show_workbench()
elif page_key == "system":
    from views._workbench import show_system; show_system()
