"""Messages between Lectio's agents, recorded in the trace and shown to the lecturer as a conversation.

Every message is one `agent_message` event in the append-only, hash-chained trace, so the conversation cannot be
edited afterwards. A message has a sender, a recipient (an agent or 'lecturer'), a kind, a plain-language text and,
optionally, what it is about (a finding, a draft) and the passages it refers to.

Kinds:
  task_assignment   Course Director gives an agent its next step
  report            an agent reports its result back
  broadcast         Course Director tells all agents what happens next
  question          one agent asks another to check a finding against its own results (cross-check)
  answer            the reply, with a verdict: 'agrees' or 'disagrees'
  update            an agent tells the Director what it changed after an answer
  draft_request     the agent that raised a finding asks the drafting agent for a fix
  draft_reply       the drafting agent answers: draft ready, or why it could not write one
  revision_request  the Stakeholder agent sends a weak draft back with the reasons
  escalation        something only the lecturer can decide (e.g. two findings recommend opposite actions)
"""
from typing import Optional

from services import trace

NAMES = {
    "course_director": "Course Director",
    "metadata_content_agent": "Promised → taught agent",
    "content_assessment_agent": "Taught → tested agent",
    "metadata_assessment_agent": "Promised → tested agent",
    "content_delivery_agent": "Planned → delivered agent",
    "content_generation_agent": "Drafting agent",
    "stakeholder_agent": "Stakeholder agent",
    "file_review_agent": "File review agent",
    "lecturer": "Lecturer",
    "__end__": "End",
}
AGENT_OF_DIMENSION = {
    "metadata_content": "metadata_content_agent",
    "content_assessment": "content_assessment_agent",
    "metadata_assessment": "metadata_assessment_agent",
    "content_delivery": "content_delivery_agent",
}


def name(agent: Optional[str]) -> str:
    return NAMES.get(agent or "", (agent or "unknown").replace("_", " "))


def send(sender: str, recipient: str, kind: str, text: str, *, about: Optional[dict] = None, refs=(), reply_to: Optional[str] = None,
         verdict: Optional[str] = None, extra: Optional[dict] = None, **ids) -> Optional[str]:
    """Record one message. `ids` may carry run_id / course_id when no trace context is bound. Returns the event id."""
    payload = {**(extra or {}), "from": sender, "to": recipient, "kind": kind, "text": (text or "")[:900], "about": about,
               "refs": [str(r) for r in refs][:6], "reply_to": reply_to, "verdict": verdict}
    return trace.emit("agent_message", {k: v for k, v in payload.items() if v not in (None, [], {})}, agent=sender, **ids)


def as_conversation(events: list) -> list:
    """Trace events -> readable messages, oldest first. Older runs only have task assignments without text."""
    out = []
    for e in events:
        if e.get("event_type") != "agent_message":
            continue
        p = e.get("payload") or {}
        kind = p.get("kind") or "task_assignment"
        text = p.get("text")
        if not text and kind == "task_assignment":
            to = p.get("to")
            text = ("All steps are done; the run ends." if to in ("__end__", None) else
                    f"Please run your step. Finished so far: {', '.join(p.get('completed_dimensions') or []) or 'nothing yet'}.")
        from services.agent_company import unit_label
        out.append({"seq": e.get("seq"), "ts": e.get("ts"), "from": p.get("from"), "from_name": name(p.get("from")),
                    "from_unit": unit_label(p.get("from")), "to": p.get("to"), "to_name": name(p.get("to")),
                    "to_unit": unit_label(p.get("to")), "kind": kind, "text": text or "", "verdict": p.get("verdict"),
                    "about": p.get("about"), "refs": p.get("refs") or [], "reply_to": p.get("reply_to"), "id": e.get("id")})
    return out
