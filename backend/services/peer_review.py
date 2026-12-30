"""Cross-check round: after the four checks, each serious finding is put to a second agent that can test it with
its own, independent results. The agents exchange questions and answers through services/agent_messages.py.

Why: each check sees the course through one pair of documents and one search. A second agent often knows something
the first could not see. Example: the Taught -> tested agent finds no teaching material for an exam question, but
the Promised -> taught agent has an objective on the same subject with strong teaching evidence, found with other
wording. Then the first finding is probably a false alarm.

What changes: a finding the peer disagrees with is lowered one level (critical -> warning -> info) and keeps the
peer's answer and evidence; a finding the peer agrees with keeps its level and is marked as confirmed. Scores are
not changed: they are what each check measured. Nothing is deleted; the lecturer sees both views.

Pairs (finding -> agent asked, and what it checks with its own results):
  Taught->tested 'assessment_weak_support'  -> Promised->taught: an objective on the question's subject that it found taught
  Promised->taught 'clo_not_covered'        -> Taught->tested: a question on the objective that it found supported by teaching
  Promised->tested 'clo_not_assessed'       -> Taught->tested: an exam question that asks about the objective
  Planned->delivered 'topic_not_delivered'  -> Promised->taught: an objective on the topic that it found taught
"""
import re

from config import settings
from rag.lexical import lexical_score
from services.agent_messages import AGENT_OF_DIMENSION, name, send

MAX_CHECKS = 12
TAUGHT = 0.75          # the Promised -> taught pass bar: an objective scored at least this is clearly taught
LOWER = {"critical": "warning", "warning": "info"}


def _objectives(state):
    return [o for m in state.get("modules", []) for o in m.get("clos", [])]


def _questions(state):
    return [{"assessment_id": a.get("id"), "number": n, "text": q["text"], "id": q.get("id")}
            for a in state.get("assessments", []) for n, q in enumerate(a.get("questions", []), 1) if (q.get("text") or "").strip()]


def _about(text_a, text_b):
    return lexical_score(text_a, text_b) >= settings.assessment_objective_match


def _question_of(gap):
    q = (getattr(gap, "detail", None) or {}).get("question")
    if q:
        return q
    m = re.search(r'Question: "(.+?)"?$', gap.description or "")
    return m.group(1).rstrip('"') if m else None


def _clo_scores(results):
    r = results.get("metadata_content")
    return {(c.get("code") or c.get("text")): c for c in ((r.findings or {}).get("clo_scores") or [])} if r else {}


def _unsupported_questions(results):
    r = results.get("content_assessment")
    return [_question_of(g) for g in (r.gaps if r else []) if g.gap_type == "assessment_weak_support"]


def _objective_taught(results, objective, text_for_match):
    """Promised -> taught agent: does an objective about this text have strong teaching evidence in my results?"""
    scores = _clo_scores(results)
    best, unclear = None, None
    for o in objective:
        c = scores.get(o.get("code") or o.get("text")) or next((v for v in scores.values() if v.get("text") == o.get("text")), None)
        if not c or c.get("score") is None:   # not assessable from documents: no evidence either way
            continue
        if c.get("status") == "needs_review":   # only the closest passages, no clear match: not evidence of teaching
            unclear = unclear or o
        elif best is None or c["score"] > best[1]["score"]:
            best = (o, c)
    if not best and unclear:
        return ("agrees", f"Objective {unclear.get('code') or unclear['text'][:40]} covers this subject, but my own search for it was "
                "unclear, so I cannot contradict you.", [])
    if not best:
        return "agrees", "No objective I checked covers this subject, so I have no teaching evidence that would contradict you.", []
    o, c = best
    label = o.get("code") or o["text"][:40]
    if c.get("score", 0) >= TAUGHT:
        return ("disagrees", f"Objective {label} covers this subject, and I found strong teaching evidence for it "
                f"({c['score']:.0%}). The material is probably there in other words.", c.get("evidence_chunk_ids") or [])
    return "agrees", f"Objective {label} covers this subject, but I found weak teaching evidence for it too ({c.get('score', 0):.0%}).", []


def _ask(state, finding, asker, peer, question, verdict_fn):
    ids = dict(run_id=state.get("run_id"), course_id=state.get("course_id"))
    about = {"gap_id": finding.gap_id, "gap_type": finding.gap_type}
    qid = send(asker, peer, "question", question, about=about, **ids)
    verdict, answer, refs = verdict_fn()
    send(peer, asker, "answer", answer, about=about, refs=refs, reply_to=qid, verdict=verdict, **ids)
    review = {"by": peer, "by_name": name(peer), "verdict": verdict, "answer": answer, "evidence_chunk_ids": list(refs)[:3],
              "severity_before": finding.severity}
    if verdict == "disagrees" and finding.severity in LOWER:
        finding.severity = LOWER[finding.severity]
        review["severity_after"] = finding.severity
        send(asker, "course_director", "update",
             f"{name(peer)} has evidence against my finding, so I lowered it from {review['severity_before']} to "
             f"{finding.severity}. The lecturer sees both views.", about=about, **ids)
    finding.detail = {**(finding.detail or {}), "peer_review": review}
    return verdict


def cross_check(state: dict) -> dict:
    """Run the round on the four checks' results in `state` (findings are changed in place). Returns a summary."""
    results = state.get("alignment_results") or {}
    objectives, questions = _objectives(state), _questions(state)
    ids = dict(run_id=state.get("run_id"), course_id=state.get("course_id"))
    work = []
    for dimension, result in results.items():
        for gap in getattr(result, "gaps", []) or []:
            if gap.severity in ("critical", "warning") and not gap.dismissed_by and gap.gap_type in (
                    "assessment_weak_support", "clo_not_covered", "clo_not_assessed", "topic_not_delivered"):
                work.append((dimension, gap))
    work.sort(key=lambda w: w[1].severity != "critical")
    work = work[:MAX_CHECKS]
    send("course_director", "all agents", "broadcast",
         f"All four checks are in. Before any drafts are written, {len(work)} serious finding(s) go to a second agent "
         "for a cross-check with its own results." if work else "All four checks are in. No finding needs a cross-check.", **ids)
    summary = {"checked": 0, "agrees": 0, "disagrees": 0, "lowered": 0}
    by_id = {o["id"]: o for o in objectives}
    for dimension, gap in work:
        asker = AGENT_OF_DIMENSION[dimension]
        before = gap.severity
        if gap.gap_type == "assessment_weak_support":
            question = _question_of(gap)
            if not question:
                continue
            related = [o for o in objectives if _about(o["text"], question)]
            verdict = _ask(state, gap, asker, "metadata_content_agent",
                           f"I found no teaching material for this exam question: \"{question[:160]}\". Did you find teaching for an "
                           "objective on the same subject?", lambda: _objective_taught(results, related, question))
        elif gap.gap_type == "clo_not_covered":
            o = by_id.get(gap.affected_entity_id)
            if not o:
                continue
            asking = [q for q in questions if _about(o["text"], q["text"])]
            unsupported = [u for u in _unsupported_questions(results) if u]

            def answer(o=o, asking=asking, unsupported=unsupported):
                if not asking:
                    return "agrees", "No exam question asks about it either, so I cannot add evidence that it is taught.", []
                supported = [q for q in asking if not any(_about(q["text"], u) or u[:60] in q["text"] for u in unsupported)]
                if supported:
                    q = supported[0]
                    return ("disagrees", f"Question {q['number']} (\"{q['text'][:100]}\") asks about it, and I found teaching "
                            "material that supports that question. So it is probably taught, in other words.", [])
                return "agrees", f"Question {asking[0]['number']} asks about it, and I found no teaching support for that question either.", []
            verdict = _ask(state, gap, asker, "content_assessment_agent",
                           f"I found no teaching material for objective {o.get('code') or o['text'][:40]}. Does an exam question ask "
                           "about it, and did that question have teaching support?", answer)
        elif gap.gap_type == "clo_not_assessed":
            o = by_id.get(gap.affected_entity_id)
            if not o:
                continue

            def answer(o=o):
                asking = [q for q in questions if _about(o["text"], q["text"])]
                if asking:
                    q = asking[0]
                    return ("disagrees", f"Question {q['number']} (\"{q['text'][:100]}\") asks about this objective. Your search may "
                            "have missed it because the question is worded differently.", [])
                return "agrees", "None of the exam questions I checked asks about it.", []
            verdict = _ask(state, gap, asker, "content_assessment_agent",
                           f"I found no exam question for objective {o.get('code') or o['text'][:40]}. Does any question you checked ask "
                           "about it?", answer)
        elif gap.gap_type == "topic_not_delivered":
            topic = re.search(r"'(.+?)'", gap.description or "")
            topic = topic.group(1) if topic else gap.description[:80]
            related = [o for o in objectives if _about(o["text"], topic) or _about(topic, o["text"])]
            verdict = _ask(state, gap, asker, "metadata_content_agent",
                           f"I found no material for the planned topic '{topic[:80]}'. Did you find teaching for an objective on it?",
                           lambda related=related, topic=topic: _objective_taught(results, related, topic))
        else:
            continue
        summary["checked"] += 1
        summary[verdict] += 1
        summary["lowered"] += gap.severity != before
    if work:
        send("course_director", "all agents", "broadcast",
             f"Cross-check done: {summary['agrees']} finding(s) confirmed, {summary['disagrees']} disputed "
             f"({summary['lowered']} lowered).", **ids)
    return summary
