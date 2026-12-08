"""Findings board: every problem the check agents posted for one check run, who posted it, and your reply.
A reply is stored for good. "Not a problem" and "Do this instead" become rules that later checks and the draft writer read."""
import streamlit as st
from utils.session_utils import safe_api_call
from components.ui_components import CHECK_AGENTS, CHECK_NAMES
from views._alignment_reports import report_findings

REPLIES = {   # what the lecturer can answer, and the decision the API stores for it
    "Agree, this is a real problem": "approved",
    "Not a problem (the agents will not raise it again)": "rejected",
    "Do something else (tell the agents what)": "revised",
    "Not sure yet": "needs_review",
}
DECISION_WORDS = {"approved": "Agreed", "rejected": "Not a problem", "revised": "Do something else", "needs_review": "Not sure yet"}
KIND_WORDS = {"avoid": "Avoid", "prefer": "Prefer", "require": "Must"}


def show_findings_board(client, cid):
    reports, err = safe_api_call(client.list_reports, cid)
    if err:
        st.error(err); return
    if not reports:
        st.info("No findings yet. Start a check on 2. Run check; each agent posts what it finds here."); return
    run = max(reports, key=lambda r: r["generated_at"])["run_id"]
    latest = [r for r in reports if r["run_id"] == run]
    full, replies = {}, {}
    for meta in latest:
        report, err = safe_api_call(client.get_report, meta["id"])
        if err:
            st.error(err); continue
        full[meta["report_type"]] = (meta, report)
        decisions, _ = safe_api_call(client.workbench, "reports/" + meta["id"] + "/finding-decisions")
        for d in decisions or []:
            replies.setdefault(d["gap_id"], []).append(d)

    shared = {}
    for _, report in full.values():
        for item in (report_findings(report).get("broker_review") or {}).get("shared_subjects", []):
            for f in item["findings"]:
                shared[f["gap_id"]] = [c for c in item["checks"]]
        break   # every report of a run carries the same discussion
    names = _item_names(client, cid)

    cards = []
    for rtype, (meta, report) in full.items():
        stored = {g["id"]: g for g in report.get("gaps", [])}
        for gap in report_findings(report).get("gaps", []) or (report.get("findings") or {}).get("gaps", []):
            cards.append((rtype, meta, gap, stored.get(gap["gap_id"]), replies.get(gap["gap_id"], [])))

    st.caption(f"Check of {max(r['generated_at'] for r in latest)[:16].replace('T', ' ')}. {len(cards)} finding(s) from "
               f"{len(full)} agents. Your replies are kept and shape the next check.")
    a, b, c = st.columns(3)
    agent = a.selectbox("Posted by", ["All agents"] + [CHECK_AGENTS[t] for t in CHECK_AGENTS if t in full], key=f"board_agent_{cid}")
    show = b.selectbox("Show", ["Waiting for your reply", "Replied", "All"], key=f"board_show_{cid}")
    only_shared = c.checkbox("Only items several agents found", key=f"board_shared_{cid}")
    shown = [card for card in cards
             if (agent == "All agents" or CHECK_AGENTS.get(card[0]) == agent)
             and (show == "All" or (show == "Replied") == bool(card[4]))
             and (not only_shared or card[2]["gap_id"] in shared)]
    shown.sort(key=lambda card: ({"critical": 0, "warning": 1, "info": 2}.get(card[2].get("severity"), 3), card[2]["gap_id"] not in shared))
    if not shown:
        st.info("Nothing to show with these filters.")
    evidence = _evidence(client, cid, [ref for card in shown[:30] for ref in card[2].get("evidence_chunk_ids", [])[:2]])
    for rtype, meta, gap, saved, said in shown[:30]:
        _card(client, cid, rtype, meta, gap, saved, said, shared.get(gap["gap_id"], []), names, evidence)
    if len(shown) > 30:
        st.caption(f"Showing the first 30 of {len(shown)}. Reply to these, or narrow the filters, to see the rest.")
    st.divider()
    show_memory(client, cid)


def _card(client, cid, rtype, meta, gap, saved, said, others, names, evidence):
    by_model = gap["gap_type"].startswith("live_")
    with st.container(border=True):
        st.markdown(f"**{CHECK_AGENTS.get(rtype, rtype)}**" + (" (model review)" if by_model else "")
                    + f" · {gap.get('severity', '').upper()} · {CHECK_NAMES.get(rtype, '')}")
        st.write(gap["description"])
        about = names.get(str(gap.get("affected_entity_id") or ""))
        if about:
            st.caption("About: " + about)
        others = [CHECK_AGENTS.get(o, o) for o in others if o != rtype]
        if others:
            st.caption("Also reported by: " + ", ".join(others) + ". Several agents point at the same item.")
        if gap.get("recommendation"):
            st.caption("Suggested action: " + gap["recommendation"])
        for ref in gap.get("evidence_chunk_ids", [])[:2]:
            source = evidence.get(ref)
            if source:
                st.caption(f"Evidence: {source['filename']} · page {source.get('page') or '—'} · slide {source.get('slide') or '—'}")
                st.text(source["text"][:600])
        if not gap.get("evidence_chunk_ids"):
            st.caption("No excerpt: this finding is about something missing from the files.")
        if gap.get("dismissed_by"):
            st.caption("You said earlier that a finding like this is not a problem.")
        for d in said:
            st.info(f"Your reply: {DECISION_WORDS.get(d['decision'], d['decision'])}"
                    + (f". {d['rationale']}" if d.get("rationale") else "")
                    + (f" Instead: {d['revised_recommendation']}" if d.get("revised_recommendation") else ""))
        if not saved:
            return
        with st.expander("Reply" if not said else "Change your reply"):
            with st.form("reply" + saved["id"]):
                choice = st.radio("Your answer", list(REPLIES), key="answer" + saved["id"])
                why = st.text_input("Why (the agents remember this)", key="why" + saved["id"])
                instead = st.text_area("What should be done instead (for \"Do something else\")", key="instead" + saved["id"])
                send = st.form_submit_button("Save reply")
            if send:
                body = {"decision": REPLIES[choice], "rationale": why, "revised_recommendation": instead or None}
                result, err = safe_api_call(client.workbench, f"reports/{meta['id']}/findings/{saved['id']}/review", "POST", body)
                if err:
                    st.error(err)
                else:
                    st.success("Saved." + (" The agents will remember it from the next check on." if result.get("constraint_id") else ""))
                    st.rerun()


def show_memory(client, cid):
    """What the agents carry into the next check: the rules learned from your replies and draft decisions."""
    st.markdown("#### What the agents remember")
    st.caption("Rules made from your replies here and from rejected or edited drafts. The model review and the draft writer "
               "read them on every check; a finding you marked \"Not a problem\" is not raised as new again.")
    data, err = safe_api_call(client.workbench, f"courses/{cid}/constraints")
    if err:
        st.error(err); return
    rules = (data or {}).get("active", [])
    if not rules:
        st.info("Nothing yet. Reply \"Not a problem\" or \"Do something else\" to a finding, or reject a draft with a reason.")
    for rule in rules:
        x, y = st.columns([5, 1])
        x.write(f"{KIND_WORDS.get(rule['kind'], rule['kind'].title())} ({'this course' if rule['scope'] == 'course' else 'all courses'}): {rule['text']}")
        if y.button("Forget", key="forget" + rule["id"], width="stretch"):
            _, err = safe_api_call(client.workbench, f"courses/{cid}/constraints/{rule['id']}/retire", "POST")
            st.error(err) if err else st.rerun()


def _item_names(client, cid) -> dict:
    """Objective and topic ids to their wording, for the "About" line."""
    data, _ = safe_api_call(client.workbench, f"courses/{cid}/structure")
    names = {}
    for module in (data or {}).get("modules", []):
        for o in module.get("objectives", []):
            names[o["id"]] = f"objective {o.get('code') or ''} \"{o['text'][:160]}\""
        for week in module.get("planned_weeks", []):
            for t in week.get("topics", []):
                names[t["id"]] = f"week {week['week']} topic \"{t['title']}\""
    for a in (data or {}).get("assessments", []):
        names[a["id"]] = f"assessment \"{a['title']}\""
    return names


def _evidence(client, cid, refs) -> dict:
    refs = list(dict.fromkeys(refs))
    found = {}
    for offset in range(0, len(refs), 200):
        items, err = safe_api_call(client.workbench, f"courses/{cid}/evidence/lookup", "POST", {"chunk_ids": refs[offset:offset + 200]})
        if err:
            st.warning("Could not load some evidence excerpts: " + str(err)); break
        found.update({i["id"]: i for i in items or []})
    return found
