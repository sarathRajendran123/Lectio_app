"""LECTIO — Alignment Reports Page"""
import re
import time

import streamlit as st
import plotly.graph_objects as go
import plotly.express as px
import pandas as pd
from utils.session_utils import get_client, safe_api_call
from components.ui_components import severity_badge, render_gap_table, empty_state


REPORT_LABELS = {
    "metadata_content":    "Metadata ↔ Content",
    "content_assessment":  "Content ↔ Assessment",
    "metadata_assessment": "Metadata ↔ Assessment",
    "content_delivery":    "Content ↔ Delivery",
}

SHOWN = ("warning", "critical")

HOW_FOUND = {
    "clo_not_covered": "The objective was searched for in your slides and transcripts (keywords plus meaning). "
                       "An AI judge then read the best excerpts and scored how well they actually teach it.",
    "clo_not_assessed": "An AI judge compared this objective with every exam question and scored how directly "
                        "a question tests it.",
    "question_not_taught": "The exam question was searched for in your slides and transcripts. An AI judge "
                           "scored whether the lectures cover what the question asks.",
    "question_without_objective": "An AI judge mapped every exam question to the course objectives. "
                                  "This question matched none of them.",
    "topic_not_assessed": "An AI judge checked whether any exam question tests this lecture topic.",
    "topic_not_delivered": "The topic was searched for in your slides and transcripts and nothing matching was found.",
    "topic_shallow_coverage": "The topic was searched for in your slides and transcripts. An AI judge found "
                              "only a thin or indirect treatment.",
}


# ═══════════════════════════════════════════════════════════════════════════
# Helpers (pure functions)
# ═══════════════════════════════════════════════════════════════════════════

def clean_status(raw) -> str:
    """'WorkflowStatus.COMPLETED' -> 'completed'."""
    return str(raw or "running").split(".")[-1].lower()


def inner_findings(report: dict) -> dict:
    """The report stores the whole result under findings; the useful part is one level down."""
    f = report.get("findings") or {}
    return f.get("findings", f) if isinstance(f.get("findings", None), dict) else f


def _shown_gaps(report: dict, types=None) -> list:
    return [g for g in report.get("gaps", [])
            if g.get("severity") in SHOWN and (types is None or g.get("gap_type") in types)]


def _list_text(items: list, limit: int = 6) -> str:
    items = list(dict.fromkeys(items))
    if len(items) <= limit:
        return ", ".join(items)
    return ", ".join(items[:limit]) + f" and {len(items) - limit} more"


def _skipped(report: dict):
    for g in report.get("gaps", []):
        if g.get("gap_type") == "insufficient_data":
            return g.get("description", "skipped")
    return None


def build_summary(details: dict) -> list:
    """Plain-language summary of one audit run. details: report_type -> full report dict."""
    lines = []
    checked = [r for r in details.values() if not _skipped(r)]
    with_problems = [r for r in checked if _shown_gaps(r)]
    if checked:
        if with_problems:
            lines.append(f"**{len(with_problems)} of {len(checked)} checks found problems that need your attention.**")
        else:
            lines.append(f"**All {len(checked)} checks passed. No problems found.**")

    r = details.get("metadata_content")
    if r:
        if _skipped(r):
            lines.append(f"- Objectives vs. lectures: skipped. {_skipped(r)}")
        else:
            gaps = _shown_gaps(r, {"clo_not_covered"})
            total = len(inner_findings(r).get("clo_scores", []))
            codes = [g["description"].split(" ", 1)[0] for g in gaps]
            of = f" of {total}" if total else ""
            if gaps:
                lines.append(f"- **Objectives vs. lectures:** {len(gaps)}{of} learning objectives are not clearly "
                             f"taught in the slides ({_list_text(codes)}).")
            else:
                lines.append(f"- **Objectives vs. lectures:** all{' ' + str(total) if total else ''} learning "
                             "objectives are taught in the slides.")

    r = details.get("content_delivery")
    if r:
        if _skipped(r):
            lines.append(f"- Planned topics vs. lectures: skipped. {_skipped(r)}")
        else:
            gaps = _shown_gaps(r)
            topics = [m.group(1) for g in gaps if (m := re.search(r"topic '([^']+)'", g.get("description", "")))]
            if gaps:
                lines.append(f"- **Planned topics vs. lectures:** {len(gaps)} planned topic(s) are missing or thin "
                             f"in the lectures ({_list_text(topics)}).")
            else:
                lines.append("- **Planned topics vs. lectures:** every planned topic is delivered.")

    r = details.get("metadata_assessment")
    if r:
        if _skipped(r):
            lines.append(f"- Objectives vs. exam: skipped. {_skipped(r)}")
        else:
            gaps = _shown_gaps(r, {"clo_not_assessed"})
            total = len(inner_findings(r).get("clo_assessment_map", []))
            codes = [g["description"].split(" ", 1)[0] for g in gaps]
            orphan = _shown_gaps(r, {"question_without_objective"})
            of = f" of {total}" if total else ""
            text = (f"{len(gaps)}{of} learning objectives are not tested by any exam question ({_list_text(codes)})"
                    if gaps else "every learning objective is tested by the exam")
            if orphan:
                text += f"; {len(orphan)} exam question(s) test none of the stated objectives"
            lines.append(f"- **Objectives vs. exam:** {text}.")

    r = details.get("content_assessment")
    if r:
        if _skipped(r):
            lines.append(f"- Lectures vs. exam: skipped. {_skipped(r)}")
        else:
            q = _shown_gaps(r, {"question_not_taught"})
            nums = [m.group(1) for g in q if (m := re.search(r"[Ee]xam question (\d+)", g.get("description", "")))]
            t = _shown_gaps(r, {"topic_not_assessed"})
            topics = [m.group(1) for g in t if (m := re.search(r"[Tt]opic '([^']+)'", g.get("description", "")))]
            parts = []
            if q:
                parts.append(f"exam question(s) {_list_text(nums)} ask for material that is not (fully) taught")
            if t:
                parts.append(f"{len(t)} taught topic(s) are never examined ({_list_text(topics)})")
            lines.append("- **Lectures vs. exam:** " + ("; ".join(parts) if parts else
                         "every exam question is taught and every taught topic is examined") + ".")
    return lines


# ═══════════════════════════════════════════════════════════════════════════
# Page
# ═══════════════════════════════════════════════════════════════════════════

def show_reports():
    st.title("📊 Alignment Reports")
    client = get_client()

    flash = st.session_state.pop("audit_flash", None)
    if flash:
        getattr(st, flash[0])(flash[1])

    courses_data, err = safe_api_call(client.list_courses)
    if err:
        st.error(err); return

    courses = courses_data.get("courses", [])
    if not courses:
        empty_state("📊", "No Courses", "Create a course first."); return

    course_options = {f"{c['code']} — {c['title']}": c["id"] for c in courses}
    selected_label = st.selectbox("Course", list(course_options.keys()))
    course_id      = course_options[selected_label]

    _run_audit_panel(client, course_id)
    _agent_pool_panel(client)

    reports, err = safe_api_call(client.list_reports, course_id)
    if err:
        st.error(err); return
    if not reports:
        empty_state("📋", "No Reports Yet", "Press “Run audit” above to create the first report."); return

    # ── Audit run selector ─────────────────────────────────────────────────
    by_run: dict = {}
    for r in reports:
        by_run.setdefault(r.get("run_id") or r["generated_at"][:16], []).append(r)
    run_keys = sorted(by_run, key=lambda k: max(x["generated_at"] for x in by_run[k]), reverse=True)

    def _run_label(k):
        when = max(x["generated_at"] for x in by_run[k])[:16].replace("T", " ")
        return f"{when} ({len(by_run[k])} checks)"

    selected_run = st.selectbox("Audit run", run_keys, format_func=_run_label)
    run_reports  = by_run[selected_run]

    details = {}
    for rm in run_reports:
        d, e = safe_api_call(client.get_report, rm["id"])
        if not e:
            details[rm["report_type"]] = d

    # ── Plain-language summary ─────────────────────────────────────────────
    st.divider()
    st.subheader("In plain words")
    summary = build_summary(details)
    if summary:
        for line in summary:
            st.markdown(line)
    else:
        st.write("No summary available for this run.")

    # ── Score cards ────────────────────────────────────────────────────────
    st.divider()
    cols = st.columns(4)
    report_map = {r["report_type"]: r for r in run_reports}
    for i, (rtype, label) in enumerate(REPORT_LABELS.items()):
        r = report_map.get(rtype)
        with cols[i]:
            if r and rtype in details and _skipped(details[rtype]):
                st.metric(label, "—", delta="skipped", delta_color="off")
            elif r:
                score = r["overall_score"]
                delta_c = "normal" if score >= 0.75 else ("off" if score >= 0.55 else "inverse")
                st.metric(label, f"{score:.0%}", delta=r["status"].upper(), delta_color=delta_c)
            else:
                st.metric(label, "—", delta="not run", delta_color="off")

    scored = [r for r in run_reports if r["report_type"] not in details or not _skipped(details[r["report_type"]])]
    if len(scored) >= 3:
        _render_radar(scored)

    st.divider()

    # ── Detail tabs ────────────────────────────────────────────────────────
    labels = [REPORT_LABELS.get(r["report_type"], r["report_type"]) for r in run_reports] + ["🧾 Agent log"]
    tabs = st.tabs(labels)
    for tab, rm in zip(tabs[:-1], run_reports):
        with tab:
            if rm["report_type"] in details:
                _render_report_detail(client, details[rm["report_type"]], rm)
            else:
                st.error("This report could not be loaded.")
    with tabs[-1]:
        _render_agent_log(client, selected_run)


# ── Run audit ──────────────────────────────────────────────────────────────

def _run_audit_panel(client, course_id):
    c1, c2 = st.columns([1, 4])
    if c1.button("▶ Run audit", type="primary", key="run_audit_btn", use_container_width=True):
        result, err = safe_api_call(client.run_audit, course_id)
        if err:
            st.error(err); return
        _wait_for_run(client, result["run_id"])
        st.rerun()
    c2.caption("Checks learning objectives, lectures, exam and planned topics. "
               "Takes about 5–10 minutes on the free model tier. Upload materials first on the Upload page.")


def _wait_for_run(client, run_id):
    box, started = st.empty(), time.time()
    for _ in range(150):                      # up to ~12 minutes
        time.sleep(5)
        data, err = safe_api_call(client.get_run_status, run_id)
        if err:
            st.session_state["audit_flash"] = ("error", f"Could not read the audit status: {err}")
            return
        s = clean_status(data.get("status"))
        box.info(f"⏳ Audit running… {int(time.time() - started)} s · status: {s} · "
                 f"tokens: {(data.get('total_tokens') or 0):,}")
        if s in ("completed", "failed", "waiting_for_human"):
            if s == "failed":
                st.session_state["audit_flash"] = ("error", f"Audit failed: {data.get('error_message', '')}")
            else:
                st.session_state["audit_flash"] = ("success", f"✅ Audit finished in {int(time.time() - started)} s.")
            return
    st.session_state["audit_flash"] = ("warning", "The audit is still running. Reload this page in a minute.")


# ── Agent pool ─────────────────────────────────────────────────────────────

def _agent_pool_panel(client):
    with st.expander("🤖 Agent pool — which model each agent uses"):
        pool, err = safe_api_call(client.get_agent_pool)
        if err or not pool:
            st.caption("The agent pool could not be loaded."); return
        df = pd.DataFrame([{
            "Agent": p["agent"], "Model": p["model"], "Status": p["status"], "Setting in .env": p["setting"],
        } for p in pool])
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.caption("To give an agent another model, set e.g. `LLM_CONTENT_DELIVERY_AGENT=anthropic:claude-haiku-5-5` "
                   "in `.env` (needs the provider's API key), then run `docker compose up -d --force-recreate backend`. "
                   "`LLM_DEFAULT` changes the model for all agents.")


# ── Agent log ──────────────────────────────────────────────────────────────

def _render_agent_log(client, run_key):
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(run_key)):
        st.caption("No agent log is stored for runs made before the log was added."); return
    steps, err = safe_api_call(client.get_run_steps, run_key)
    if err:
        st.error(err); return
    if not steps:
        st.caption("No agent log was stored for this run."); return
    total_s = sum((s.get("duration_ms") or 0) for s in steps) / 1000
    c1, c2, c3 = st.columns(3)
    c1.metric("Agent steps", len(steps))
    c2.metric("Tokens used", f"{sum((s.get('tokens_used') or 0) for s in steps):,}")
    c3.metric("Agent time", f"{total_s:.0f} s")
    df = pd.DataFrame([{
        "Time":     s["created_at"][11:19],
        "Agent":    s["agent_name"],
        "Setup":    s.get("input_summary") or "",
        "Result":   s.get("output_summary") or "",
        "Tokens":   s.get("tokens_used") or 0,
        "Seconds":  round((s.get("duration_ms") or 0) / 1000, 1),
        "Status":   s.get("status") or "",
        "Error":    s.get("error_message") or "",
    } for s in steps])
    st.dataframe(df, use_container_width=True, hide_index=True)


# ── Charts and detail ──────────────────────────────────────────────────────

def _render_radar(reports):
    labels  = [REPORT_LABELS.get(r["report_type"], r["report_type"]) for r in reports]
    scores  = [r["overall_score"] for r in reports]
    labels += [labels[0]]
    scores += [scores[0]]
    fig = go.Figure(go.Scatterpolar(
        r=scores, theta=labels, fill="toself",
        line_color="#4F46E5", fillcolor="rgba(79,70,229,0.2)",
    ))
    fig.update_layout(
        polar=dict(radialaxis=dict(range=[0, 1], tickformat=".0%")),
        showlegend=False, title="Alignment Radar", height=350, margin=dict(t=50, b=20),
    )
    st.plotly_chart(fig, use_container_width=True)


def _render_report_detail(client, report, report_meta):
    skipped = _skipped(report)
    if skipped:
        st.info(skipped); return

    col1, col2, col3 = st.columns(3)
    col1.metric("Overall Score", f"{report['overall_score']:.0%}")
    col2.metric("Gaps Found",    len(_shown_gaps(report)))
    col3.metric("Status",        report["status"].upper())

    findings = inner_findings(report)
    if findings.get("clo_scores"):
        _render_clo_heatmap(findings["clo_scores"])
    if findings.get("clo_assessment_map"):
        _render_assessment_map(findings["clo_assessment_map"])
    if findings.get("question_scores"):
        _render_question_scores(findings["question_scores"])
    if findings.get("topic_coverage"):
        _render_topic_coverage(findings["topic_coverage"])

    gaps = _shown_gaps(report)
    st.markdown("#### 🔍 Identified gaps")
    if not gaps:
        st.success("No gaps found by this check.")
    for g in gaps:
        _render_gap_card(client, report, g)

    recs = report.get("recommendations") or []
    if recs:
        st.markdown("#### 💡 Recommendations")
        for r in recs:
            st.info(r)


def _render_gap_card(client, report, g):
    title = g["description"][:110] + ("…" if len(g["description"]) > 110 else "")
    with st.expander(f"{severity_badge(g['severity'])} · {title}"):
        st.markdown("**What was found**")
        st.write(g["description"])
        st.markdown("**How was this found?**")
        st.write(HOW_FOUND.get(g.get("gap_type"), "An AI judge compared the two sides and scored how well they match."))
        st.caption(f"Match score: {(g.get('score') or 0):.0%} (lower means a bigger gap)")
        evidence = g.get("evidence") or []
        if evidence:
            st.markdown("**Excerpts the judge looked at**")
            for e in evidence:
                st.markdown(f"> {e['text']}")
                st.caption(f"{e.get('file') or e.get('type')} · page/slide {e.get('page') or '?'}")
        else:
            st.caption("No excerpt is stored for this finding. The judge's reasoning is in the text above.")
        if g.get("recommendation"):
            st.markdown("**Suggested fix**")
            st.write(g["recommendation"])
        if g.get("is_resolved"):
            st.success("Marked as resolved.")
        elif st.button("Mark as resolved", key=f"resolve_{g['id']}"):
            _, err = safe_api_call(client.resolve_gap, report["id"], g["id"])
            if err:
                st.error(err)
            else:
                st.rerun()


def _render_clo_heatmap(clo_scores: list):
    df = pd.DataFrame(clo_scores)
    if df.empty:
        return
    st.markdown("#### Objective coverage")
    fig = px.bar(
        df, x="code", y="score", color="score",
        color_continuous_scale=["#dc3545", "#ffc107", "#198754"], range_color=[0, 1],
        labels={"code": "Objective", "score": "Coverage"}, height=300,
    )
    fig.add_hline(y=0.75, line_dash="dash", line_color="green", annotation_text="Pass")
    fig.add_hline(y=0.55, line_dash="dash", line_color="orange", annotation_text="Warning")
    fig.update_layout(margin=dict(t=40, b=10), coloraxis_showscale=False)
    st.plotly_chart(fig, use_container_width=True)


def _render_assessment_map(items: list):
    st.markdown("#### Which exam questions test each objective")
    st.dataframe(pd.DataFrame([{
        "Objective": i.get("code"),
        "Tested?": f"{(i.get('score') or 0):.0%}",
        "Exam questions": ", ".join(str(q) for q in i.get("questions", [])) or "none",
        "Judge's reason": i.get("reason", ""),
    } for i in items]), use_container_width=True, hide_index=True)


def _render_question_scores(items: list):
    st.markdown("#### Is each exam question taught?")
    st.dataframe(pd.DataFrame([{
        "Exam question": i.get("question"),
        "Taught?": f"{(i.get('score') or 0):.0%}",
        "Judge's reason": i.get("reason", ""),
    } for i in items]), use_container_width=True, hide_index=True)


def _render_topic_coverage(topics: list):
    delivered = sum(1 for t in topics if t.get("delivered"))
    fig = go.Figure(go.Pie(
        labels=["Delivered", "Not delivered"], values=[delivered, len(topics) - delivered],
        hole=0.5, marker_colors=["#198754", "#dc3545"],
    ))
    st.markdown("#### Topic delivery")
    fig.update_layout(height=250, margin=dict(t=10, b=10), showlegend=True)
    st.plotly_chart(fig, use_container_width=True)
