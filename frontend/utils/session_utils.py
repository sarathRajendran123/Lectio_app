"""LECTIO — Frontend Session Utilities (lazy streamlit import for testability)"""
from api_client.lectio_client import LectioClient, APIError


def _st():
    import streamlit as st
    return st


def get_client() -> LectioClient:
    token = _st().session_state.get("access_token")
    return LectioClient(access_token=token)


def try_refresh() -> bool:
    st = _st()
    rt = st.session_state.get("refresh_token")
    if not rt:
        return False
    try:
        result = LectioClient().refresh(rt)
        st.session_state.access_token  = result["access_token"]
        st.session_state.refresh_token = result["refresh_token"]
        return True
    except Exception:
        return False


def require_auth():
    st = _st()
    if not st.session_state.get("access_token"):
        st.warning("Please log in.")
        st.stop()


def is_admin() -> bool:
    user = _st().session_state.get("user", {}) or {}
    return "admin" in user.get("roles", [])


def is_coordinator_or_above() -> bool:
    user  = _st().session_state.get("user", {}) or {}
    roles = user.get("roles", [])
    return any(r in roles for r in ["admin", "dept_head", "coordinator"])


def current_user() -> dict:
    return _st().session_state.get("user", {}) or {}


def safe_api_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs), None
    except APIError as e:
        if e.status_code == 401:
            if try_refresh():
                try:
                    client = getattr(fn, '__self__', None)
                    if isinstance(client, LectioClient):
                        client._token = _st().session_state.get('access_token')
                    return fn(*args, **kwargs), None
                except APIError as e2:
                    return None, str(e2)
            else:
                st = _st()
                st.session_state.clear()
                st.rerun()
        return None, str(e)
    except Exception as e:
        return None, f"Connection error: {e}"


def logout():
    st = _st()
    try:
        token = st.session_state.get("refresh_token")
        if token:
            LectioClient().logout(token)
    except Exception:
        pass
    st.session_state.clear()


def course_picker(client):
    """The one course choice for every page, shown in the sidebar. Returns the chosen course (dict) or None.
    A page that creates a course sets st.session_state['next_course'] to its id before rerunning; it is selected here."""
    st = _st()
    data, err = safe_api_call(client.list_courses)
    courses = (data or {}).get("courses", []) if not err else []
    if not courses:
        st.session_state.pop("course", None)
        return None
    by_id = {c["id"]: c for c in courses}
    wanted = st.session_state.pop("next_course", None)
    if wanted in by_id:
        st.session_state["course_pick"] = wanted
    elif st.session_state.get("course_pick") not in by_id:
        st.session_state["course_pick"] = courses[0]["id"]
    chosen = st.selectbox("Course", list(by_id), key="course_pick", format_func=lambda i: f"{by_id[i]['code']} · {by_id[i]['title']}")
    st.session_state["course"] = by_id[chosen]
    return by_id[chosen]


def current_course():
    return _st().session_state.get("course")


def go_to(page: str):
    """Switch to another page (by its menu label) on the next run."""
    st = _st()
    st.session_state["nav_redirect"] = page
    st.rerun()
