"""Lectio as the agent company of the project description: who is in it, how it is organised, and what each member
did in one audit.

The organisation mirrors the description's chart (Lecturer -> Stakeholder Management -> Course Director -> Division 1
Alignment Auditing, Division 2 Content Creation, Agent Pool). Activity is counted from the audit's tamper-evident trace,
so every number here can be traced back to logged events. Limits are the ones the code enforces (config.py and the
Director's iteration guard); nothing here is a target or an estimate.
"""
from collections import Counter, defaultdict

from config import settings

UNITS = [   # (unit key, display name, what the unit is for, per the project description)
    ("lecturer", "Lecturer", "Sets the course intent, replies to findings, decides on every draft."),
    ("stakeholder", "Stakeholder Management", "The lecturer's point of contact: checks quality, sends weak drafts back, "
                                              "reports findings in plain words and records the lecturer's decisions as rules."),
    ("director", "Course Director", "Holds the course goal, hands out tasks to the divisions and merges their results."),
    ("division1", "Division 1 · Alignment Auditing", "Compares what the course promises, teaches, tests and delivers; "
                                                    "cross-checks each other's findings."),
    ("division2", "Division 2 · Content Creation", "Writes drafts grounded in the course's own material."),
    ("pool", "Agent Pool", "Swappable models, prompt styles and levels of detail for the same task."),
]

MEMBERS = [  # (agent id, unit key, role in one line)
    ("lecturer", "lecturer", "Human in the loop"),
    ("stakeholder_agent", "stakeholder", "Quality broker and lecturer contact"),
    ("course_director", "director", "Coordinates the audit"),
    ("metadata_content_agent", "division1", "Promised vs taught (module manual and objectives vs slides)"),
    ("content_assessment_agent", "division1", "Taught vs tested (slides vs exam)"),
    ("metadata_assessment_agent", "division1", "Promised vs tested (objectives and Bloom level vs exam)"),
    ("content_delivery_agent", "division1", "Planned vs delivered (slides vs transcript)"),
    ("file_review_agent", "division1", "Reviews one file on request"),
    ("content_generation_agent", "division2", "Drafting agent"),
]
UNIT_OF = {agent: unit for agent, unit, _ in MEMBERS}
UNIT_NAME = {key: label for key, label, _ in UNITS}
TASK_KINDS = ("task_assignment", "draft_request", "revision_request")


def unit_label(agent: str) -> str:
    """'Division 1 · Alignment Auditing' for a checker, '' for agents outside the chart (end node, services)."""
    return UNIT_NAME.get(UNIT_OF.get(agent or ""), "")


def limits() -> dict:
    """The limits each member works under, as the code enforces them."""
    audit_call = f"up to {settings.llm_max_tokens_audit:,} tokens per model call"
    return {
        "course_director": "at most 20 routing steps per audit (loop guard)",
        "metadata_content_agent": audit_call, "content_assessment_agent": audit_call,
        "metadata_assessment_agent": audit_call, "content_delivery_agent": audit_call, "file_review_agent": audit_call,
        "content_generation_agent": (f"up to {settings.generation_max_items_per_run} drafts per audit, "
                                     f"{settings.llm_max_tokens_generation:,} tokens per draft"),
        "stakeholder_agent": f"{settings.quality_max_retries} extra attempt(s) per weak draft, then it goes to the lecturer",
        "lecturer": "no limit: every decision is theirs",
    }


def pool() -> dict:
    return {"models": list(settings.llm_models), "prompt_styles": ["conceptual", "applied", "reflective"],
            "granularity": ["brief", "standard", "detailed"]}


def activity(events: list) -> dict:
    """Per agent, from one audit's trace: tasks received, messages sent/received, findings, drafts, model use, time."""
    stats = defaultdict(Counter)
    duration, status = Counter(), {}
    for e in events:
        agent, kind, p = e.get("agent"), e.get("event_type"), e.get("payload") or {}
        if kind == "agent_message":
            sender, to, mkind = p.get("from") or agent, p.get("to"), p.get("kind") or "task_assignment"
            stats[sender]["messages_sent"] += 1
            if to and to != "__end__":
                stats[to]["messages_received"] += 1
                if mkind in TASK_KINDS:
                    stats[to]["tasks_received"] += 1
        elif kind == "finding_recorded":
            stats[p.get("source_agent") or agent]["findings"] += 1
        elif kind == "draft_queued":
            stats["content_generation_agent"]["drafts"] += 1   # queued by the Stakeholder, written by the drafting agent
        elif kind == "quality_check":
            stats["stakeholder_agent"]["quality_checks"] += 1
        elif kind == "retry" and agent == "content_generation_agent":
            stats["stakeholder_agent"]["drafts_sent_back"] += 1
        elif kind == "model_call":
            stats[agent]["model_calls"] += 1
            stats[agent]["tokens"] += int(p.get("tokens_total") or 0)
        elif kind == "agent_complete":
            duration[agent] += int(p.get("duration_ms") or 0)
            if not stats[agent]["model_calls"]:
                stats[agent]["tokens_reported"] += int(p.get("tokens") or 0)
            status[agent] = p.get("status") or "done"
        elif kind == "agent_failed":
            status[agent] = "failed"
        elif kind in ("finding_decision", "lecturer_decision"):
            stats["lecturer"]["decisions"] += 1
    out = {}
    for agent, unit, role in MEMBERS:
        s = stats.get(agent, Counter())
        out[agent] = {"agent": agent, "unit": unit, "unit_name": UNIT_NAME[unit], "role": role,
                      "tasks_received": s["tasks_received"], "messages_sent": s["messages_sent"],
                      "messages_received": s["messages_received"], "findings": s["findings"], "drafts": s["drafts"],
                      "quality_checks": s["quality_checks"], "drafts_sent_back": s["drafts_sent_back"],
                      "decisions": s["decisions"], "model_calls": s["model_calls"],
                      "tokens": s["tokens"] or s["tokens_reported"], "seconds": round(duration[agent] / 1000, 1),
                      "status": status.get(agent, "took part" if any(s.values()) else "not involved")}
    return out


def company(events: list) -> dict:
    """The whole picture for one audit: units, members with their activity and limits, the agent pool, and totals."""
    act, lim = activity(events), limits()
    members = [{**act[a], "limit": lim.get(a, "")} for a, _, _ in MEMBERS]
    for m in members:
        if m["agent"] == "file_review_agent" and m["status"] == "not involved":
            m["status"] = "works outside audits (1 · Documents)"
    delegations = sum(1 for e in events if e.get("event_type") == "agent_message"
                      and ((e.get("payload") or {}).get("kind") or "task_assignment") in TASK_KINDS)
    peer = sum(1 for e in events if e.get("event_type") == "agent_message"
               and (e.get("payload") or {}).get("kind") in ("question", "answer", "draft_request", "draft_reply", "revision_request"))
    return {"units": [{"key": k, "name": n, "purpose": d} for k, n, d in UNITS], "members": members, "pool": pool(),
            "totals": {"tasks_handed_out": delegations, "messages_between_agents": peer,
                       "messages": sum(m["messages_sent"] for m in members),
                       "model_calls": sum(m["model_calls"] for m in members), "tokens": sum(m["tokens"] for m in members)}}


def org_chart_dot(data: dict) -> str:
    """Graphviz DOT of the organisation, with each member's tasks and messages in this audit."""
    by_unit = defaultdict(list)
    for m in data["members"]:
        by_unit[m["unit"]].append(m)

    def box(m):
        return (f'"{m["agent"]}" [label="{_short(m)}\\n{m["tasks_received"]} task(s) · {m["messages_sent"]} msg sent", '
                f'style="rounded,filled", fillcolor="{"#e8f1ee" if m["status"] not in ("not involved",) else "#f3f3f3"}"];')
    lines = ['digraph company {', 'rankdir=TB; newrank=true; nodesep=.25; node [shape=box, fontname="Helvetica", fontsize=10, color="#9aa9a4"];',
             'edge [color="#9aa9a4", arrowsize=.6];']
    lines.append(box(by_unit["lecturer"][0]))
    lines.append(box(by_unit["stakeholder"][0]))
    lines.append(box(by_unit["director"][0]))
    for unit in ("division1", "division2"):
        lines.append(f'subgraph cluster_{unit} {{ label="{UNIT_NAME[unit]}"; fontname="Helvetica"; fontsize=11; '
                     'style="rounded"; color="#c9d3cf";')
        lines += [box(m) for m in by_unit[unit]]
        lines.append('}')
    p = data["pool"]
    lines.append(f'"pool" [label="Agent Pool\\n{len(p["models"])} model(s) · {len(p["prompt_styles"])} styles · '
                 f'{len(p["granularity"])} detail levels", style="rounded,dashed"];')
    lines += ['"lecturer" -> "stakeholder_agent";', '"stakeholder_agent" -> "course_director";']
    lines += [f'"course_director" -> "{m["agent"]}";' for m in by_unit["division1"] + by_unit["division2"]]
    lines += ['"course_director" -> "pool";', '"pool" -> "content_generation_agent" [style=dashed, constraint=false];',
              '{rank=same; ' + ' '.join(f'"{m["agent"]}";' for m in by_unit["division1"] + by_unit["division2"]) + ' "pool";}', '}']
    return "\n".join(lines)


def _short(m: dict) -> str:
    from services.agent_messages import name
    return name(m["agent"]).replace('"', "'")
