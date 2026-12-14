"""Step 2 · Audit: run the four checks, see what to fix first, and read how the agents worked it out."""
import streamlit as st
import plotly.graph_objects as go
import plotly.express as px
import pandas as pd
from utils.session_utils import get_client, safe_api_call, current_course, go_to
from components.ui_components import render_gap_table, empty_state, severity_chip


REPORT_LABELS = {
    "metadata_content":    "Metadata ↔ Content",
    "content_assessment":  "Content ↔ Assessment",
    "metadata_assessment": "Metadata ↔ Assessment",
    "content_delivery":    "Content ↔ Delivery",
}


def render_projection(client, course_id, compact=False):
    """Current heuristic score vs. projected score if approved drafts are adopted."""
    with st.spinner("Re-checking gaps against your approved drafts (first time after new approvals can take a few seconds)..."):
        data, err = safe_api_call(client.workbench, f"courses/{course_id}/projection")
    if err or not data or not data.get("dimensions"):
        return
    st.markdown("#### If your approved drafts are adopted")
    if not data["approved_drafts"]:
        st.caption("No approved drafts yet. Approve a suggested draft and this shows how far it would close the gaps, "
                   "without re-running the whole audit.")
        return
    st.caption(f"Projected from {data['approved_drafts']} approved draft(s). Only a full audit after you change the real "
               "course files gives a new audit score. Scores remain heuristic and require lecturer review.")
    cols = st.columns(4)
    for col, d in zip(cols, data["dimensions"]):
        label = REPORT_LABELS.get(d["report_type"], d["report_type"])
        if d["projected_score"] is None:
            col.metric(label, "Not assessable"); continue
        col.metric(label, f"{d['projected_score']:.0%}", delta=f"{d['delta']:+.0%} vs current {d['verified_score']:.0%}")
        col.caption(f"{len(d['addressed'])} of {d['gaps_total']} findings addressed")
    if compact:
        return
    for d in data["dimensions"]:
        if not (d["addressed"] or d["open"]):
            continue
        with st.expander(f"{REPORT_LABELS.get(d['report_type'], d['report_type'])}: addressed {len(d['addressed'])} / open {len(d['open'])}"):
            for a in d["addressed"]:
                st.success(f"**Addressed by:** {a['draft_title']}\n\n{a['description']}\n\n_{a['check']}_")
            for o in d["open"]:
                st.warning(f"{o['description']}\n\n_Still open: {o['reason']}_")


ACTIVE = ("running", "pending", "paused")
FIX_TYPE = {   # what kind of draft can fix a finding (None: nothing to draft, the lecturer decides)
    "clo_not_covered": "slide_outline", "assessment_weak_support": "slide_outline", "topic_not_delivered": "slide_outline",
    "clo_not_assessed": "quiz", "topic_not_assessed": "quiz", "live_missing_assessment": "quiz",
    "bloom_level_mismatch": "clo", "objective_not_measurable": "clo", "live_missing_objective": "clo",
    "taught_topic_outside_metadata": "clo",
}
FIX_LABEL = {"slide_outline": "a slide outline", "quiz": "quiz questions", "clo": "a revised objective", "exercise": "an exercise"}
KIND_NOTE = {"question": "asks", "answer": "answers", "update": "updates", "draft_request": "requests a draft from",
             "draft_reply": "replies to", "revision_request": "sends back to", "report": "reports to",
             "task_assignment": "assigns", "broadcast": "tells", "escalation": "escalates to"}


def run_status_message(info: dict):
    """(Streamlit function name, text) for an audit's status; a finished audit says where to look next."""
    status, note = info.get("status", "running"), info.get("error_message")
    if status in ACTIVE:
        return "info", ("Paused. Change the course intent or rules now if you like; they apply when you continue."
                        if status == "paused" else "The agents are working. This page updates by itself.")
    if status == "completed":
        return "success", "Audit complete." + (f" Note: {note}" if note else "")
    if status == "waiting_for_human":
        return "success", "Audit complete. Drafts are waiting for you in 3 · Drafts."
    if status == "needs_review":
        return "warning", "Audit finished with points that need your review." + (f" Note: {note}" if note else "")
    if status == "cancelled":
        return "warning", "The audit was cancelled. Results saved so far are shown below."
    return "error", f"The audit failed: {note or 'no reason was recorded.'}"


def show_reports():
    st.title("2 · Audit")
    st.caption("Lectio's agents compare your files in four checks, cross-check each other's findings, then draft fixes. "
               "You decide what happens.")
    client = get_client()
    course = current_course()
    if not course:
        st.info("Create a course and upload files first."); return
    cid = course["id"]
    key = "live_run_" + cid
    from views._upload import audit_precheck
    files, _ = safe_api_call(client.list_artifacts, cid)
    checks, _ = safe_api_call(client.check_types, cid)
    warnings = audit_precheck(files or {}, checks)
    anyway = True
    if warnings and not st.session_state.get(key):
        with st.container(border=True):
            st.markdown("**Before you start**")
            for line in warnings:
                st.warning(line)
            anyway = st.checkbox("Run the audit anyway", key="anyway_" + cid)
    left, right = st.columns([1, 3])
    if left.button("Run audit", type="primary", width="stretch", disabled=bool(st.session_state.get(key)) or not anyway):
        result, err = safe_api_call(client.run_audit, cid)
        if err:
            st.error(err)
        else:
            st.session_state[key] = result["run_id"]; st.rerun()
    right.caption("Takes seconds in test mode and several minutes in live mode. You can pause it, change the course intent "
                  "or rules, and continue.")
    if st.session_state.get(key):
        _live_run(client, cid, st.session_state[key])

    reports, err = safe_api_call(client.list_reports, cid)
    if err:
        st.error(err); return
    if not reports:
        if not st.session_state.get(key):
            empty_state("No audit yet", "Press Run audit once your files are ready.")
        return
    by_run, order = {}, []
    for r in reports:
        if r["run_id"] not in by_run:
            order.append(r["run_id"])
        by_run.setdefault(r["run_id"], []).append(r)
    st.divider()
    run_id = st.selectbox("Audit", order, format_func=lambda k: "Audit of " + by_run[k][0]["generated_at"][:16].replace("T", " ")
                          + (" (latest)" if k == order[0] else ""))
    run_reports = by_run[run_id]
    _score_cards(run_reports)
    fix, team, talk, details, adopt = st.tabs(["What to fix", "Agent company", "How the agents worked it out",
                                               "Details per check", "If drafts are adopted"])
    with fix:
        _what_to_fix(client, cid, run_reports)
    with team:
        render_company(client, run_id)
    with talk:
        render_conversation(client, run_id)
    with details:
        tabs = st.tabs([REPORT_LABELS.get(r["report_type"], r["report_type"]) for r in run_reports])
        for tab, meta in zip(tabs, run_reports):
            with tab:
                _render_report_detail(client, meta)
    with adopt:
        render_projection(client, cid)


@st.fragment(run_every=4)
def _live_run(client, course_id, run_id):
    info, err = safe_api_call(client.get_run_status, run_id)
    if err:
        st.error(err); return
    level, text = run_status_message(info)
    getattr(st, level)(text)
    if info["status"] not in ACTIVE:
        if st.button("Show results", type="primary"):
            st.session_state.pop("live_run_" + course_id, None); st.rerun()
        return
    conv, _ = safe_api_call(client.workbench, f"runs/{run_id}/conversation")
    messages = (conv or {}).get("messages") or []
    done = sum(1 for m in messages if m["kind"] == "report" and m["to"] == "course_director")
    st.progress(min(done, 4) / 4, text=f"{done} of 4 checks done")
    if messages:
        m = messages[-1]
        st.caption(f"Now: {m['from_name']} {KIND_NOTE.get(m['kind'], 'to')} {m['to_name']}: {m['text'][:180]}")
    a, b, _ = st.columns([1, 1, 3])
    if info["status"] == "paused":
        if a.button("Continue", type="primary"):
            safe_api_call(client.workbench, f"runs/{run_id}/resume", "POST")
    elif a.button("Pause"):
        safe_api_call(client.workbench, f"runs/{run_id}/pause", "POST")
    if b.button("Cancel"):
        safe_api_call(client.workbench, f"runs/{run_id}/cancel", "POST")


def _score_cards(run_reports):
    st.caption("Scores are heuristic evidence indicators, not grades: they say how strongly the uploaded files support each other.")
    cols = st.columns(4)
    report_map = {r["report_type"]: r for r in run_reports}
    for col, (rtype, label) in zip(cols, REPORT_LABELS.items()):
        r = report_map.get(rtype)
        with col:
            if not r:
                st.metric(label, "—", delta="not run", delta_color="off"); continue
            unscored = not has_statistics(r)
            score = r["overall_score"]
            st.metric(label, "—" if unscored else f"{score:.0%}",
                      delta="NOT ASSESSABLE" if unscored else r["status"].upper().replace("_", " "),
                      delta_color="off" if unscored else ("normal" if score >= 0.75 else "off" if score >= 0.55 else "inverse"))
            if unscored:
                st.caption("No score: " + (r.get("reason") or "no reason was recorded."))
            if r.get("model_review_error"):
                st.caption("Model review unavailable: " + r["model_review_error"])


def _what_to_fix(client, course_id, run_reports):
    """Every finding of the audit in one list, most serious first, with its evidence, the cross-check and what to do."""
    items, chunk_ids, answers = [], set(), {}
    for meta in run_reports:
        report, err = safe_api_call(client.get_report, meta["id"])
        if err:
            st.error(err); continue
        decisions, _ = safe_api_call(client.workbench, f"reports/{meta['id']}/finding-decisions")
        for d in decisions or []:          # oldest first, so the latest answer per finding wins
            answers[d["gap_id"]] = d
        stored = {g.get("gap_id"): g for g in ((report.get("findings") or {}).get("gaps") or [])}
        for g in report.get("gaps", []):
            full = stored.get(g["id"], {})
            items.append((meta, g, full))
            chunk_ids.update(full.get("evidence_chunk_ids") or [])
            chunk_ids.update(((g.get("peer_review") or {}).get("evidence_chunk_ids")) or [])
    if not items:
        st.success("No findings in this audit."); return
    sources = {}
    ids = sorted(chunk_ids)
    for i in range(0, len(ids), 200):
        found, _ = safe_api_call(client.workbench, f"courses/{course_id}/evidence/lookup", "POST", {"chunk_ids": ids[i:i + 200]})
        sources.update({s["id"]: s for s in found or []})
    rank = {"critical": 0, "warning": 1, "info": 2}
    items.sort(key=lambda x: (x[1]["is_resolved"], rank.get(x[1]["severity"], 3)))
    show = st.segmented_control("Show", ["Serious (critical and warning)", "All"], default="Serious (critical and warning)")
    shown = [x for x in items if show == "All" or x[1]["severity"] in ("critical", "warning")]
    group = {x[1]["id"]: answer_group(answers.get(x[1]["id"]), x[2]) for x in shown}
    per = {k: sum(1 for v in group.values() if v == k) for k in ANSWER_GROUPS}
    pick = st.segmented_control("Your answer", list(ANSWER_GROUPS) + ["All"], default="Not answered yet",
                                   format_func=lambda k: f"{k} ({per[k] if k in per else len(shown)})", key="answer_filter_" + course_id)
    counts = {s: sum(1 for _, g, _ in items if g["severity"] == s) for s in rank}
    st.caption(f"{counts['critical']} critical, {counts['warning']} warning, {counts['info']} info. Findings another agent disputed "
               "were lowered one level and show both views. Reply to a finding and it moves out of \"Not answered yet\".")
    saved = st.session_state.pop("reply_saved", None)
    if saved:
        st.success(saved[1])
    listed = [x for x in shown if pick in (None, "All") or group[x[1]["id"]] == pick]
    if not listed:
        st.success("Nothing left to answer here." if pick == "Not answered yet" else "No findings with this answer.")
    for meta, g, full in listed:
        _finding_card(client, course_id, meta, g, full, sources, answers.get(g["id"]))


ANSWER_GROUPS = {   # filter label -> the stored decisions that belong to it
    "Not answered yet": (None,),
    "Agreed": ("approved",),
    "Dismissed": ("rejected", "earlier"),
    "Something else / not sure": ("revised", "needs_review"),
}
ANSWER_LINE = {
    "approved": ":green-badge[You agreed]",
    "rejected": ":gray-badge[You dismissed this]",
    "revised": ":blue-badge[You asked for something else]",
    "needs_review": ":orange-badge[You are not sure yet]",
}


def answer_group(decision, full) -> str:
    """Which filter a finding falls under: the lecturer's latest reply, or a dismissal carried over from an earlier audit."""
    key = (decision or {}).get("decision") or ("earlier" if (full or {}).get("dismissed_by") else None)
    return next((group for group, keys in ANSWER_GROUPS.items() if key in keys), "Not answered yet")


def answer_text(decision, full) -> str:
    """One line on the card saying what the lecturer answered, when, and why. Empty when not answered."""
    if not decision:
        return ":gray-badge[Dismissed by you in an earlier audit]" if (full or {}).get("dismissed_by") else ""
    when = str(decision.get("created_at") or "")[:10]
    try:
        from datetime import date
        when = date.fromisoformat(when).strftime("%d %b %Y")
    except ValueError:
        pass
    line = ANSWER_LINE.get(decision["decision"], decision["decision"]) + (f" on {when}" if when else "")
    if decision.get("revised_recommendation"):
        line += f" · instead: {decision['revised_recommendation'][:300]}"
    if decision.get("rationale"):
        line += f" · why: {decision['rationale'][:300]}"
    return line


REPLIES = {   # what the lecturer can answer, and the decision the API stores for it (rules: see Course setup)
    "Agree, this is a real problem": "approved",
    "Not a problem (the agents will not raise it again)": "rejected",
    "Do something else (tell the agents what)": "revised",
    "Not sure yet": "needs_review",
}


def _finding_card(client, course_id, meta, g, full, sources, decision=None):
    with st.container(border=True):
        title = g["gap_type"].replace("_", " ").capitalize()
        st.markdown(f"{severity_chip(g['severity'])} **{title}** · {REPORT_LABELS.get(meta['report_type'], meta['report_type'])}"
                    + (" · resolved" if g["is_resolved"] else ""))
        mine = answer_text(decision, full)
        if mine:
            st.markdown(mine)
        st.write(g["description"])
        st.write("**What to do:** " + g["recommendation"])
        peer = g.get("peer_review")
        if peer:
            verb = "agrees" if peer["verdict"] == "agrees" else "disagrees"
            lowered = f" Lowered from {peer['severity_before']}." if peer.get("severity_after") else ""
            st.caption(f"Cross-check: {peer['by_name']} {verb}. \"{peer['answer']}\"{lowered}")
        refs = list(full.get("evidence_chunk_ids") or []) + list((peer or {}).get("evidence_chunk_ids") or [])
        shown = [sources[r] for r in dict.fromkeys(refs) if r in sources]
        if shown:
            with st.expander(f"Evidence ({len(shown)} passage(s))"):
                for s in shown:
                    st.caption(f"{s['filename']} · page {s['page'] or '—'} · slide {s['slide'] or '—'}")
                    st.text(s["text"][:900])
        elif not full.get("evidence_chunk_ids"):
            st.caption("No passage supports this finding directly: it is about something missing.")
        a, b, c = st.columns(3)
        kind = FIX_TYPE.get(g["gap_type"])
        if kind and a.button(f"Draft {FIX_LABEL[kind]}", key="fix" + g["id"]):
            body = {"content_type": kind, "purpose": g["description"][:1900], "constraints": g["recommendation"][:1900],
                    "gap_id": g["id"], "alternatives": 1, "prompt_styles": ["applied"], "granularity": ["standard"],
                    "objective_ids": [full["affected_entity_id"]] if full.get("affected_entity_type") == "clo" and full.get("affected_entity_id") else []}
            with st.spinner("Writing a grounded draft…"):
                result, err = safe_api_call(client.workbench, f"courses/{course_id}/generate", "POST", body)
            st.error(err) if err else st.success(f"Draft written: '{result[0]['title']}'. It is waiting in 3 · Drafts.")
        with b.popover("Change your reply" if decision else "Reply to the agents"):
            with st.form("reply" + g["id"]):
                choice = st.radio("Your answer", list(REPLIES), key="dec" + g["id"])
                why = st.text_input("Why (the agents remember this)", key="why" + g["id"])
                instead = st.text_area("What should be done instead (for \"Do something else\")", key="instead" + g["id"])
                send = st.form_submit_button("Save reply")
            if send:
                body = {"decision": REPLIES[choice], "rationale": why, "revised_recommendation": instead or None}
                result, err = safe_api_call(client.workbench, f"reports/{meta['id']}/findings/{g['id']}/review", "POST", body)
                if err:
                    st.error(err)
                else:
                    # Reload so the card shows the answer and the filter counts are current.
                    st.session_state["reply_saved"] = (g["id"], f"Reply saved for \"{title}\"." + (
                        " The agents follow it from the next audit on." if (result or {}).get("constraint_id") else ""))
                    st.rerun()
        if c.checkbox("How was this found?", key="trace" + g["id"]):
            trace, err = safe_api_call(client.workbench, f"findings/{g['id']}/trace")
            if err:
                st.error(err)
            else:
                st.write(f"Agents: {', '.join(trace['3_agents'])}. Model calls: {trace['summary']['model_calls']}, "
                         f"retries: {trace['summary']['retries']}. Log integrity: "
                         + ("verified" if trace["integrity"]["valid"] else "BROKEN"))
                st.dataframe(trace["4_decisions"], width="stretch", hide_index=True)


def render_conversation(client, run_id):
    """The audit as the agents' conversation: who asked whom what, and what they answered."""
    conv, err = safe_api_call(client.workbench, f"runs/{run_id}/conversation")
    if err:
        st.error(err); return
    messages = conv.get("messages") or []
    if not messages:
        st.info("This audit has no recorded messages."); return
    st.caption(f"{len(messages)} messages from the tamper-evident log (integrity: "
               + ("verified" if conv["integrity"].get("valid") else "BROKEN") + "). Every agent works under the course intent "
               "you set; findings are cross-checked by a second agent before any draft is written.")
    only_peer = st.toggle("Only conversations between agents (cross-checks, draft requests)", value=False)
    for m in messages:
        if only_peer and m["kind"] in ("task_assignment", "report", "broadcast"):
            continue
        avatar = "assistant" if m["from"] != "lecturer" else "user"
        with st.chat_message(avatar):
            verdict = f" · :{'green' if m['verdict'] == 'agrees' else 'orange'}-badge[{m['verdict']}]" if m.get("verdict") else ""
            who = f"**{m['from_name']}**" + (f" ({m['from_unit']})" if (m.get("from_unit") or "").startswith("Division") else "")
            st.markdown(f"{who} \u2192 {m['to_name']} · _{m['kind'].replace('_', ' ')}_{verdict}")
            st.write(m["text"])


COMPANY_COLUMNS = {   # API field -> column heading in the activity table
    "role": "Role", "status": "In this audit", "tasks_received": "Tasks received", "messages_sent": "Messages sent",
    "messages_received": "Messages received", "findings": "Findings", "drafts": "Drafts",
    "quality_checks": "Quality checks", "drafts_sent_back": "Drafts sent back", "decisions": "Decisions",
    "model_calls": "Model calls", "tokens": "Tokens", "seconds": "Seconds", "limit": "Limit it works under",
}


def company_rows(members: list, unit: str) -> list:
    """Activity table rows for one unit; columns that are zero for everyone in the unit are left out."""
    rows = [m for m in members if m["unit"] == unit]
    keep = [k for k in COMPANY_COLUMNS if k in ("role", "status", "limit") or any(m.get(k) for m in rows)]
    return [{COMPANY_COLUMNS[k]: m.get(k) for k in keep} for m in rows]


def render_company(client, run_id):
    """Lectio as the agent company of the project description, with what each member did in this audit."""
    data, err = safe_api_call(client.workbench, f"runs/{run_id}/company")
    if err:
        st.error(err); return
    t = data["totals"]
    st.caption("Lectio is organised like the agent company in the project description: the lecturer at the top, the "
               "Stakeholder as their contact, the Course Director handing out tasks to two divisions, and a pool of "
               "swappable models. Every number below is counted from this audit's tamper-evident log (integrity: "
               + ("verified" if data["integrity"].get("valid") else "BROKEN") + ").")
    a, b, c, d = st.columns(4)
    a.metric("Tasks handed out", t["tasks_handed_out"])
    b.metric("Messages between agents", t["messages_between_agents"], help="Cross-check questions and answers, draft requests and replies, revision requests")
    c.metric("Model calls", t["model_calls"], help="0 in test mode: no AI model is called")
    d.metric("Tokens used", f"{t['tokens']:,}")
    st.graphviz_chart(data["org_chart_dot"], width="stretch")
    for unit in data["units"]:
        if unit["key"] == "pool":
            p = data["pool"]
            st.markdown(f"**{unit['name']}** · {unit['purpose']}")
            st.write(f"Models: {', '.join(p['models']) or 'none configured'} · prompt styles: {', '.join(p['prompt_styles'])} "
                     f"· levels of detail: {', '.join(p['granularity'])}. Choose them under 3 · Drafts → Write a new draft "
                     "→ More options; the variants appear side by side.")
            continue
        st.markdown(f"**{unit['name']}** · {unit['purpose']}")
        st.dataframe(company_rows(data["members"], unit["key"]), width="stretch", hide_index=True)


def has_statistics(report: dict) -> bool:
    """The API says whether the check computed its numbers; older API versions only sent the status."""
    if "has_statistics" in report:
        return bool(report["has_statistics"])
    return report.get("status") not in ("needs_review", "failed")


def report_findings(report: dict) -> dict:
    """The agent's findings: a report stores the whole AlignmentResult, with its findings one level down."""
    outer = report.get("findings") or {}
    inner = outer.get("findings") if isinstance(outer, dict) else None
    return inner if isinstance(inner, dict) else (outer if isinstance(outer, dict) else {})


def _render_report_detail(client, report_meta):
    report, err = safe_api_call(client.get_report, report_meta["id"])
    if err:
        st.error(err); return

    col1, col2, col3 = st.columns(3)
    unscored = not has_statistics(report)
    col1.metric("Overall Score", "Not assessable" if unscored else f"{report['overall_score']:.0%}")
    col2.metric("Gaps Found",    report_meta.get("gap_count", len(report.get("gaps", []))))
    col3.metric("Status",        report["status"].upper())

    # ── Findings detail ────────────────────────────────────────────────────
    findings = report_findings(report)
    reason = report.get("reason") or report_meta.get("reason")
    if unscored:
        st.warning("Not assessable: " + (reason or "no reason was recorded."))
    elif report["status"] == "needs_review":
        st.warning("NEEDS REVIEW. The statistics below were computed, but: " + (reason or "the audit asked for a review of this check."))
    review = findings.get("live_review") if isinstance(findings.get("live_review"), dict) else {}
    if review.get("confirmed"):
        st.markdown("#### Confirmed by the model review")
        for point in review["confirmed"]:
            st.text("- " + str(point))
    if review.get("limitations"):
        st.caption("Model review limits: " + str(review["limitations"]))
    check = findings.get("delivery_verification")
    if isinstance(check, dict) and check.get("ran") is False and check.get("reason"):
        st.info("Transcript comparison not run: " + str(check["reason"]))
    if "clo_scores" in findings:
        _render_clo_heatmap(findings["clo_scores"])
    if "assessment_scores" in findings:
        _render_assessment_table(findings["assessment_scores"])
    if findings.get("uncovered_topics"):
        st.markdown("#### Taught topics without an assessment question")
        for topic in findings["uncovered_topics"]:
            st.text("- " + str(topic))
    if "topic_coverage" in findings:
        _render_topic_coverage(findings["topic_coverage"])
    for note in [findings.get("score_notice"), *(findings.get("limitations") or [])]:
        if note:
            st.caption(str(note))

    st.markdown("#### Identified Gaps")
    render_gap_table(report.get("gaps", []))

    recs = report.get("recommendations") or []
    if recs:
        st.markdown("#### Recommendations")
        for r in recs:
            st.info(r)


def _render_clo_heatmap(clo_scores: list):
    if not clo_scores:
        return
    st.markdown("#### CLO Coverage Scores")
    df = pd.DataFrame(clo_scores)
    if df.empty:
        return
    fig = px.bar(
        df, x="code", y="score", color="score",
        color_continuous_scale=["#dc3545","#ffc107","#198754"],
        range_color=[0, 1],
        labels={"code": "CLO", "score": "Coverage Score"},
        title="Coverage Score per CLO",
        height=300,
    )
    fig.add_hline(y=0.75, line_dash="dash", line_color="green",
                  annotation_text="Pass threshold")
    fig.add_hline(y=0.55, line_dash="dash", line_color="orange",
                  annotation_text="Warning threshold")
    fig.update_layout(margin=dict(t=40, b=10), coloraxis_showscale=False)
    st.plotly_chart(fig, width="stretch")


def _render_assessment_table(assessment_scores: list):
    if not assessment_scores:
        return
    st.markdown("#### Assessment Coverage")
    df = pd.DataFrame([{
        "Assessment": a["title"],
        "Type":       a.get("type", "—").title(),
        "Coverage":   f"{a['score']:.0%}",
        "Status":     (a.get("status") or ("pass" if a["score"] >= 0.6 else "fail")).upper(),
    } for a in assessment_scores])
    st.dataframe(df, width="stretch", hide_index=True)


def _render_topic_coverage(topics: list):
    if not topics:
        return
    st.markdown("#### Topic Delivery Coverage")
    delivered     = sum(1 for t in topics if t.get("delivered"))
    not_delivered = len(topics) - delivered
    fig = go.Figure(go.Pie(
        labels=["Delivered", "Not Delivered"],
        values=[delivered, not_delivered],
        hole=0.5,
        marker_colors=["#198754","#dc3545"],
    ))
    fig.update_layout(height=250, margin=dict(t=10, b=10), showlegend=True)
    st.plotly_chart(fig, width="stretch")
