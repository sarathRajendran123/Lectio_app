"""LECTIO — Course Structure Page
Lets a coordinator build out a course's structured skeleton (Modules, Weeks,
Topics, Learning Objectives/CLOs, Assessments) — the data the alignment
audit actually checks uploaded content against. Without this, "Run Audit"
has nothing meaningful to compare files to.
"""
import streamlit as st
from utils.session_utils import get_client, safe_api_call, is_coordinator_or_above, current_course
from components.ui_components import bloom_chip, empty_state

BLOOM_LEVELS      = ["remember", "understand", "apply", "analyse", "evaluate", "create"]
ASSESSMENT_TYPES  = ["assignment", "quiz", "exam", "project", "practical"]


def show_course_structure():
    st.title("Course setup")
    st.caption("What you intend the course to achieve, and the structure Lectio extracted from your files (objectives, weeks, "
               "assessments). Every check compares your files against this, so correct anything that was read wrongly.")
    client = get_client()
    course = current_course()
    if not course:
        empty_state("No course yet", "Create a course on the Home page first.")
        return
    course_id = course["id"]
    _course_intent(client, course_id)
    st.divider()
    st.subheader("Course structure")

    can_edit = bool(st.session_state.get("user",{}).get("roles"))
    if not can_edit:
        st.info("You have read-only access here. Ask a coordinator to make changes.")

    if can_edit:
        col_btn, col_note = st.columns([1, 3])
        if col_btn.button("Build from uploaded files"):
            result, err = safe_api_call(client.extract_model, course_id)
            if err:
                st.error(err)
            else:
                added = result.get("objectives_added", 0)
                extra = []
                if result.get("assessments_added"):
                    extra.append(f"{result['assessments_added']} assessment(s)")
                if result.get("weeks_added"):
                    extra.append(f"{result['weeks_added']} week(s)")
                extra_txt = (" and " + ", ".join(extra)) if extra else ""
                if added or extra:
                    st.success(
                        f"Found {added} learning objective(s){extra_txt} in your uploaded "
                        f"files. New items are marked **AI-generated** below — review the "
                        f"wording and Bloom level before relying on the audit."
                    )
                else:
                    st.info(
                        "No new objectives, assessments, or weeks found. This only reads "
                        "lines that explicitly state an outcome (e.g. \"Students will be "
                        "able to ...\") from your uploaded files, and never overwrites "
                        "anything already here."
                    )
                st.rerun()
        col_note.caption(
            "Reads your uploaded syllabus/slides/assignments and adds any Learning "
            "Objectives, Assessments, and weekly schedule it can find — safe to run "
            "any time, it never duplicates or overwrites existing entries."
        )

    tab0, tab1, tab2, tab3, tab4 = st.tabs([
        "Objectives found", "Modules", "Weeks & Topics", "Learning Objectives", "Assessments",
    ])

    with tab0:
        _objectives_found(client, course_id)

    with tab1:
        _show_modules(client, course_id, can_edit)
    with tab2:
        _show_weeks_and_topics(client, course_id, can_edit)
    with tab3:
        _show_clos(client, course_id, can_edit)
    with tab4:
        _show_assessments(client, course_id, can_edit)


# ── Modules ───────────────────────────────────────────────────────────────────

def _show_modules(client, course_id, can_edit):
    if can_edit:
        with st.expander("Add Module", expanded=False):
            with st.form("add_module_form"):
                title    = st.text_input("Title", placeholder="e.g. Introduction to Algorithms")
                seq      = st.number_input("Sequence number", min_value=1, step=1, value=1)
                credit   = st.number_input("Credit weight (optional, %)", min_value=0.0, max_value=100.0, value=0.0)
                desc     = st.text_area("Description (optional)")
                if st.form_submit_button("Add Module"):
                    if not title.strip():
                        st.error("Title is required.")
                    else:
                        data = {
                            "title": title.strip(),
                            "sequence_number": int(seq),
                            "description": desc.strip() or None,
                            "credit_weight": credit or None,
                        }
                        _, err = safe_api_call(client.create_module, course_id, data)
                        if err:
                            st.error(err)
                        else:
                            st.success("Module added.")
                            st.rerun()

    modules_data, err = safe_api_call(client.list_modules, course_id)
    if err:
        st.error(err); return

    if not modules_data:
        empty_state("No Modules Yet", "Add your first module above.")
        return

    for m in sorted(modules_data, key=lambda x: x["sequence_number"]):
        with st.expander(f"**{m['sequence_number']}. {m['title']}**"):
            if m.get("description"):
                st.write(m["description"])
            if m.get("credit_weight"):
                st.caption(f"Credit weight: {m['credit_weight']}%")


# ── Weeks & Topics ──────────────────────────────────────────────────────────────

def _show_weeks_and_topics(client, course_id, can_edit):
    modules_data, err = safe_api_call(client.list_modules, course_id)
    if err:
        st.error(err); return
    if not modules_data:
        empty_state("No Modules Yet", "Add a module in the Modules tab first.")
        return

    module_options = {f"{m['sequence_number']}. {m['title']}": m["id"] for m in modules_data}
    module_label = st.selectbox("Module", list(module_options.keys()), key="wt_module_select")
    module_id = module_options[module_label]

    if can_edit:
        with st.expander("Add Week", expanded=False):
            with st.form("add_week_form"):
                week_num = st.number_input("Week number", min_value=1, max_value=52, step=1, value=1)
                w_title  = st.text_input("Title (optional)", placeholder="e.g. Sorting Algorithms")
                theme    = st.text_input("Theme (optional)")
                if st.form_submit_button("Add Week"):
                    data = {
                        "week_number": int(week_num),
                        "title": w_title.strip() or None,
                        "theme": theme.strip() or None,
                    }
                    _, err = safe_api_call(client.create_week, course_id, module_id, data)
                    if err:
                        st.error(err)
                    else:
                        st.success("Week added.")
                        st.rerun()

    weeks_data, err = safe_api_call(client.list_weeks, course_id, module_id)
    if err:
        st.error(err); return
    if not weeks_data:
        empty_state("No Weeks Yet", "Add a week above for this module.")
        return

    for w in sorted(weeks_data, key=lambda x: x["week_number"]):
        label = f"Week {w['week_number']}" + (f" — {w['title']}" if w.get("title") else "")
        with st.expander(label):
            if w.get("theme"):
                st.caption(f"Theme: {w['theme']}")

            if can_edit:
                with st.form(f"add_topic_form_{w['id']}"):
                    t_title = st.text_input("Topic title", key=f"topic_title_{w['id']}")
                    t_desc  = st.text_area("Description (optional)", key=f"topic_desc_{w['id']}")
                    if st.form_submit_button("Add Topic"):
                        if not t_title.strip():
                            st.error("Topic title is required.")
                        else:
                            data = {"title": t_title.strip(), "description": t_desc.strip() or None}
                            _, err = safe_api_call(
                                client.create_topic, course_id, module_id, w["id"], data
                            )
                            if err:
                                st.error(err)
                            else:
                                st.success("Topic added.")
                                st.rerun()

            topics_data, terr = safe_api_call(client.list_topics, course_id, module_id, w["id"])
            if terr:
                st.error(terr)
            elif topics_data:
                for t in topics_data:
                    st.markdown(f"- {t['title']}")
            else:
                st.caption("No topics yet for this week.")


# ── Learning Objectives (CLOs) ─────────────────────────────────────────────────

def _show_clos(client, course_id, can_edit):
    modules_data, err = safe_api_call(client.list_modules, course_id)
    if err:
        st.error(err); return
    if not modules_data:
        empty_state("No Modules Yet", "Add a module in the Modules tab first.")
        return

    module_options = {f"{m['sequence_number']}. {m['title']}": m["id"] for m in modules_data}
    module_label = st.selectbox("Module", list(module_options.keys()), key="clo_module_select")
    module_id = module_options[module_label]

    if can_edit:
        with st.expander("Add Learning Objective", expanded=False):
            with st.form("add_clo_form"):
                code  = st.text_input("Code (optional)", placeholder="e.g. CLO1")
                text  = st.text_area(
                    "Objective text",
                    placeholder="Students will be able to implement and analyse sorting algorithms.",
                )
                bloom = st.selectbox("Bloom's Taxonomy level (optional)", ["(none)"] + BLOOM_LEVELS)
                if st.form_submit_button("Add CLO"):
                    if len(text.strip()) < 10:
                        st.error("Objective text must be at least 10 characters.")
                    else:
                        data = {
                            "code": code.strip() or None,
                            "text": text.strip(),
                            "bloom_level": None if bloom == "(none)" else bloom,
                        }
                        _, err = safe_api_call(client.create_clo, course_id, module_id, data)
                        if err:
                            st.error(err)
                        else:
                            st.success("Learning objective added.")
                            st.rerun()

    clos_data, err = safe_api_call(client.list_clos, course_id, module_id)
    if err:
        st.error(err); return
    if not clos_data:
        empty_state("No Learning Objectives Yet", "Add one above for this module.")
        return

    for clo in clos_data:
        cols = st.columns([5, 1])
        with cols[0]:
            label = f"**{clo['code']}** — {clo['text']}" if clo.get("code") else clo["text"]
            st.markdown(label)
        with cols[1]:
            if clo.get("bloom_level"):
                st.markdown(bloom_chip(clo["bloom_level"]))
        if clo.get("is_generated"):
            st.caption("AI-generated")
        st.divider()


# ── Assessments ───────────────────────────────────────────────────────────────

def _show_assessments(client, course_id, can_edit):
    if can_edit:
        with st.expander("Add Assessment", expanded=False):
            with st.form("add_assessment_form"):
                title   = st.text_input("Title", placeholder="e.g. Assignment 2 — Sorting")
                a_type  = st.selectbox("Type (optional)", ["(none)"] + ASSESSMENT_TYPES)
                weight  = st.number_input("Weight (%, optional)", min_value=0.0, max_value=100.0, value=0.0)
                marks   = st.number_input("Total marks (optional)", min_value=0.0, value=0.0)
                week    = st.number_input("Week due (optional)", min_value=0, max_value=52, value=0)
                desc    = st.text_area("Description (optional)")
                if st.form_submit_button("Add Assessment"):
                    if not title.strip():
                        st.error("Title is required.")
                    else:
                        data = {
                            "title": title.strip(),
                            "type": None if a_type == "(none)" else a_type,
                            "weight_percent": weight or None,
                            "total_marks": marks or None,
                            "week_due": int(week) or None,
                            "description": desc.strip() or None,
                        }
                        _, err = safe_api_call(client.create_assessment, course_id, data)
                        if err:
                            st.error(err)
                        else:
                            st.success("Assessment added.")
                            st.rerun()

    assessments_data, err = safe_api_call(client.list_assessments, course_id)
    if err:
        st.error(err); return
    if not assessments_data:
        empty_state("No Assessments Yet", "Add one above.")
        return

    for a in assessments_data:
        with st.expander(f"**{a['title']}**" + (f" ({a['type']})" if a.get("type") else "")):
            if a.get("weight_percent"):
                st.caption(f"Weight: {a['weight_percent']}%")
            if a.get("total_marks"):
                st.caption(f"Total marks: {a['total_marks']}")
            if a.get("week_due"):
                st.caption(f"Due: Week {a['week_due']}")
            if a.get("description"):
                st.write(a["description"])


def _course_intent(client, course_id):
    """What the lecturer wants the course to achieve. Every agent works under it; each audit records the version it used."""
    st.subheader("Course intent")
    st.caption("Every agent works under this, and each audit records which version it used. Saving adds a new version.")
    data, _ = safe_api_call(client.workbench, f"courses/{course_id}/intent")
    current = (data or {}).get("intent") or {}
    with st.form("intent" + course_id):
        goals = st.text_area("Goals", value=current.get("goals", ""), placeholder="Students can analyse and compare ...")
        wanted = st.multiselect("Intended Bloom levels", BLOOM_LEVELS, default=[l for l in current.get("cognitive_levels", []) if l in BLOOM_LEVELS])
        a, b = st.columns(2)
        audience = a.text_input("Audience", value=current.get("audience", "") or "")
        scope = b.text_input("Scope", value=current.get("scope", "") or "")
        extra = st.text_input("Other constraints", value=current.get("constraints", "") or "")
        save = st.form_submit_button("Save intent")
    if save:
        if not goals.strip():
            st.warning("Write at least one goal.")
        else:
            saved, err = safe_api_call(client.workbench, f"courses/{course_id}/intent", "PUT",
                                       {"goals": goals, "cognitive_levels": wanted, "audience": audience, "scope": scope, "constraints": extra})
            if err:
                st.error(err)
            else:
                current = (saved or {}).get("intent") or saved or current
                st.success("Saved. The next audit uses this version.")
    if current.get("version"):
        st.caption(f"Active: version {current['version']}")
    rules, _ = safe_api_call(client.workbench, f"courses/{course_id}/constraints")
    if (rules or {}).get("active"):
        with st.expander(f"What the agents remember ({len(rules['active'])} rule(s) from your replies and draft decisions)"):
            st.caption("\"Not a problem\" is not raised as new again; \"Do something else\" is followed by the agents and the "
                       "draft writer. Forget removes a rule; its history is kept.")
            for c in rules["active"]:
                x, y = st.columns([5, 1])
                x.write(f"{c['kind'].title()} ({'this course' if c['scope'] == 'course' else 'all your courses'}): {c['text']}")
                if y.button("Forget", key="forget" + c["id"], width="stretch"):
                    _, err = safe_api_call(client.workbench, f"courses/{course_id}/constraints/{c['id']}/retire", "POST")
                    st.error(err) if err else st.rerun()


HOW_FOUND = {   # objective code prefix -> how the objective came into Lectio
    "EXT": "Read from your file",
    "DER": "Written by AI (no objectives were stated)",
}


def _objectives_found(client, cid):
    """One table: every objective, how Lectio got it, and what the last audit said about teaching and testing."""
    structure, err = safe_api_call(client.workbench, f"courses/{cid}/structure")
    if err:
        st.error(err); return
    matrix, _ = safe_api_call(client.workbench, f"courses/{cid}/matrix")
    artifacts, _ = safe_api_call(client.list_artifacts, cid)
    files = {a["id"]: (a.get("original_filename") or a["filename"]) for a in (artifacts or {}).get("artifacts", [])}
    rows = objective_rows(structure, matrix, files)
    if not rows:
        st.info("No learning objectives yet. They are read from a syllabus or module manual when an audit starts; "
                "if none are stated, Lectio writes suggestions and marks them \"Written by AI\".")
        return
    found = sum(r["How it was found"] == "Read from your file" for r in rows)
    written = sum(r["How it was found"].startswith("Written by AI") for r in rows)
    st.write(f"{len(rows)} objectives: {found} read from your files, {written} written by AI, {len(rows) - found - written} added by you or from drafts.")
    if (matrix or {}).get("stale"):
        st.warning("Your files changed after the last audit. Run it again before relying on the Taught and Tested columns.")
    st.dataframe(rows, width="stretch", hide_index=True)
    st.caption("Objectives written by AI are suggestions: check them before relying on the scores. Edit them in the Learning Objectives tab.")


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
