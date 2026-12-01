"""
LECTIO - Assessment alignment agents (exam-aware versions)

Replaces the two assessment checks so that they read the uploaded exam question by question
and let the LLM judge the match, instead of comparing raw search-similarity values with a cutoff.

  MetadataAssessmentAlignmentAgent  CLO <-> exam questions
      Is each learning objective tested by at least one question?
      Does any question test no stated objective?

  ContentAssessmentAlignmentAgent   lecture content <-> exam questions
      Is each exam question actually taught in the slides/transcripts?
      Is each lecture topic tested by at least one question?
"""

import logging
import re
import time
import uuid
from typing import List, Optional, Tuple

from agents.base_agent import BaseAgent
from agents.graph.state import (
    AlignmentGap, AlignmentResult, LectioWorkflowState, Node,
)

logger = logging.getLogger(__name__)

_FATAL = ("invalid api key", "error code: 401", "model_not_found", "per day")
_QUESTION_HEAD = re.compile(
    r"(?im)^[ \t]*(?:question|aufgabe|task|problem|exercise|frage)[ \t]*\d+[^\n]*"
)
MAX_QUESTIONS = 30
QUESTION_CHARS = 350


# ══════════════════════════════════════════════════════════════════════════════
# Shared helpers
# ══════════════════════════════════════════════════════════════════════════════

class _AssessmentBase(BaseAgent):

    def _ask_json(self, system: str, human: str, tries: int = 4) -> Tuple[Optional[dict], int]:
        """LLM call that must return JSON. Retries on rate limits. (None, 0) if it cannot."""
        for attempt in range(1, tries + 1):
            try:
                content, tokens = self._invoke(system, human)
                return self._parse_json(content), tokens
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if any(k in msg.lower() for k in _FATAL):
                    logger.warning(f"[Assessment] LLM refused the request, giving up: {msg[:200]}")
                    return None, 0
                wait = 10.0 * attempt
                m = re.search(r"try again in\s+(?:(\d+)m)?\s*(\d+(?:\.\d+)?)s", msg, re.I)
                if m:
                    wait = int(m.group(1) or 0) * 60 + float(m.group(2)) + 1
                logger.warning(f"[Assessment] attempt {attempt}/{tries} failed: {msg[:160]}")
                if attempt < tries:
                    time.sleep(min(wait, 60))
        return None, 0

    def _exam_questions(self, course_id: str) -> List[str]:
        """The uploaded exam/exercise text, split into one string per question."""
        from vector_db.chroma_client import ChromaCollectionManager
        chunks = ChromaCollectionManager.get_instance().get_all_chunks(course_id)
        return split_questions(chunks)

    def _insufficient_data(self, report_type: str, message: str) -> AlignmentResult:
        """Result for a check that cannot run because the material was not uploaded."""
        return AlignmentResult(
            agent_name=self.name,
            report_type=report_type,
            overall_score=1.0,
            status="pass",
            gaps=[AlignmentGap(
                gap_id=str(uuid.uuid4()),
                gap_type="insufficient_data",
                severity="info",
                description=message,
                affected_entity_type="course",
                affected_entity_id=None,
                score=0.0,
                recommendation="Upload the missing material to enable this check.",
            )],
            findings={"note": message},
            recommendations=[message],
        )

    def _store(self, state: LectioWorkflowState, result: AlignmentResult) -> dict:
        results = dict(state.get("alignment_results", {}))
        results[result.report_type] = result
        return {**state, "alignment_results": results, "current_node": Node.DIRECTOR}


def split_questions(chunks: List[dict]) -> List[str]:
    """Turn the 'assignment' chunks of a course into a list of single questions."""
    ex = [c for c in chunks if (c.get("metadata") or {}).get("artifact_type") == "assignment"]
    if not ex:
        return []

    def order(c):
        m = c.get("metadata") or {}
        return (str(m.get("artifact_id", "")), m.get("page_number", 0) or 0, m.get("chunk_index", 0) or 0)

    text = "\n".join(c["text"] for c in sorted(ex, key=order))
    heads = list(_QUESTION_HEAD.finditer(text))

    units: dict = {}
    if len(heads) >= 2:
        for i, h in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            body = text[h.start():end].strip()
            m = re.match(r"\s*([A-Za-z]+)\s*(\d+)", h.group(0))
            key = f"{m.group(1).lower()} {m.group(2)}" if m else h.group(0).strip().lower()
            if key not in units or len(body) > len(units[key]):
                units[key] = body            # overlapping chunks: keep the longest copy
        questions = list(units.values())
    else:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if len(p.strip()) >= 40]
        seen, questions = set(), []
        for p in paras:
            k = re.sub(r"\W+", "", p.lower())[:60]
            if k not in seen:
                seen.add(k)
                questions.append(p)
    return questions[:MAX_QUESTIONS]


def question_ids(questions: List[str]) -> List[int]:
    """The number printed in each question's heading ('Question 8' -> 8); positions if unusable."""
    ids = []
    for i, q in enumerate(questions, 1):
        m = re.match(r"\s*[A-Za-z]+\s*(\d+)", q)
        ids.append(int(m.group(1)) if m else i)
    return ids if len(set(ids)) == len(ids) else list(range(1, len(questions) + 1))


def _short(text: str, n: int = 110) -> str:
    return re.sub(r"\s+", " ", text).strip()[:n]


# ══════════════════════════════════════════════════════════════════════════════
# CLO <-> assessment
# ══════════════════════════════════════════════════════════════════════════════

class MetadataAssessmentAlignmentAgent(_AssessmentBase):
    name = "metadata_assessment_agent"

    BATCH = 12

    def run(self, state: LectioWorkflowState) -> LectioWorkflowState:
        course_id = state["course_id"]
        clos = [clo for mod in state.get("modules", []) for clo in mod.get("clos", [])]

        if not clos:
            return self._store(state, self._insufficient_data(
                "metadata_assessment", "No learning objectives found - this check was skipped."))
        if not self._has_artifacts(course_id, ["assignment"]):
            return self._store(state, self._insufficient_data(
                "metadata_assessment",
                "No exercise or exam files (type 'assignment') uploaded - this check was skipped."))

        questions = self._exam_questions(course_id)
        if not questions:
            return self._store(state, self._insufficient_data(
                "metadata_assessment", "The uploaded exam text could not be read - this check was skipped."))

        ids = question_ids(questions)
        by_id = dict(zip(ids, questions))
        q_block = "\n".join(f"Q{i}: {_short(q, QUESTION_CHARS)}" for i, q in zip(ids, questions))
        system = (
            "You check whether an exam tests the learning objectives (CLOs) of a course.\n"
            "You receive numbered exam questions and a list of CLOs. For every CLO decide how directly the "
            "questions test it. 1.0 = at least one question clearly tests it; about 0.5 = tested only partly "
            "or indirectly; 0.0 = no question tests it. Judge only from the question texts.\n"
            'Answer ONLY with JSON: {"clos": [{"code": "<code>", "score": <0.0-1.0>, '
            '"questions": [<question numbers>], "reason": "<one short sentence>"}], '
            '"unmapped_questions": [<question numbers that test none of the CLOs>]}'
        )

        gaps: List[AlignmentGap] = []
        scores: List[float] = []
        mapping: list = []
        tested_by: dict = {}
        tokens_total = 0
        judged_any = False

        for start in range(0, len(clos), self.BATCH):
            batch = clos[start:start + self.BATCH]
            clo_block = "\n".join(
                f"{c.get('code', 'CLO?')}: {_short(c['text'], 260)}" for c in batch)
            data, tokens = self._ask_json(system, f"Exam questions:\n{q_block}\n\nCLOs:\n{clo_block}")
            tokens_total += tokens
            if not data:
                continue
            judged_any = True
            by_code = {str(d.get("code")): d for d in data.get("clos", []) if isinstance(d, dict)}
            for q in data.get("unmapped_questions", []) or []:
                if str(q).isdigit():
                    tested_by.setdefault("unmapped", set()).add(int(q))
            for c in batch:
                code = c.get("code", "CLO?")
                d = by_code.get(code)
                if d is None:
                    continue
                try:
                    score = max(0.0, min(1.0, float(d.get("score", 0.0))))
                except (TypeError, ValueError):
                    score = 0.0
                qs = [int(x) for x in d.get("questions", []) if str(x).isdigit()]
                reason = str(d.get("reason", ""))[:240]
                scores.append(score)
                mapping.append({"code": code, "score": round(score, 3), "questions": qs, "reason": reason})
                if score < 0.5:
                    gaps.append(AlignmentGap(
                        gap_id=str(uuid.uuid4()),
                        gap_type="clo_not_assessed",
                        severity="critical" if score < 0.25 else "warning",
                        description=(
                            f"{code} is not tested by the exam (judged {score:.2f}). {reason} "
                            f"CLO: '{_short(c['text'], 100)}'"
                        ),
                        affected_entity_type="clo",
                        affected_entity_id=c.get("id"),
                        score=round(score, 4),
                        recommendation=f"Add an exam question that directly tests: {_short(c['text'], 80)}",
                    ))

        if not judged_any:
            return self._store(state, self._insufficient_data(
                "metadata_assessment", "The language model was unavailable - this check was skipped."))

        for n in sorted(tested_by.get("unmapped", set())):
            if n in by_id:
                gaps.append(AlignmentGap(
                    gap_id=str(uuid.uuid4()),
                    gap_type="question_without_objective",
                    severity="warning",
                    description=f"Exam question {n} tests none of the stated objectives: '{_short(by_id[n])}'",
                    affected_entity_type="assessment",
                    affected_entity_id=None,
                    score=0.0,
                    recommendation="Add an objective that covers this question, or remove the question.",
                ))

        overall = sum(scores) / len(scores) if scores else 1.0
        status = "pass" if overall >= 0.80 else "warning" if overall >= 0.60 else "fail"
        n_clo_gaps = sum(1 for g in gaps if g.gap_type == "clo_not_assessed")
        result = AlignmentResult(
            agent_name=self.name,
            report_type="metadata_assessment",
            overall_score=round(overall, 4),
            status=status,
            gaps=gaps,
            findings={"questions_found": len(questions), "clo_assessment_map": mapping},
            recommendations=[f"{n_clo_gaps} CLO(s) are not tested by the exam."] if n_clo_gaps else [],
        )
        logger.info(f"[MetaAssessment] score={overall:.3f} ({status}) | {len(gaps)} gaps")
        updated = self._store(state, result)
        updated["total_tokens"] = state.get("total_tokens", 0) + tokens_total
        return updated


# ══════════════════════════════════════════════════════════════════════════════
# Content <-> assessment
# ══════════════════════════════════════════════════════════════════════════════

class ContentAssessmentAlignmentAgent(_AssessmentBase):
    name = "content_assessment_agent"

    def run(self, state: LectioWorkflowState) -> LectioWorkflowState:
        course_id = state["course_id"]

        if not self._has_artifacts(course_id, ["assignment"]):
            return self._store(state, self._insufficient_data(
                "content_assessment",
                "No exercise or exam files (type 'assignment') uploaded - this check was skipped."))
        if not self._has_artifacts(course_id, ["slides", "transcript"]):
            return self._store(state, self._insufficient_data(
                "content_assessment", "No slides or transcripts uploaded - this check was skipped."))

        questions = self._exam_questions(course_id)
        if not questions:
            return self._store(state, self._insufficient_data(
                "content_assessment", "The uploaded exam text could not be read - this check was skipped."))

        gaps: List[AlignmentGap] = []
        scores: List[float] = []
        findings: dict = {"questions_found": len(questions), "question_scores": [], "topic_scores": []}
        tokens_total = 0

        # 1) Is every exam question taught?
        ids = question_ids(questions)
        for n, q in zip(ids, questions):
            chunks = self._retrieve(
                query=_short(q, 400),
                course_id=course_id,
                top_k=5,
                where={"artifact_type": {"$in": ["slides", "transcript"]}},
                rerank=False,
            )
            verdict = self._judge_coverage(q[:QUESTION_CHARS], chunks, kind="exam question")
            if verdict is None:
                continue
            tokens_total += verdict.get("tokens", 0)
            score = verdict["score"]
            scores.append(score)
            findings["question_scores"].append(
                {"question": n, "score": round(score, 3), "reason": verdict["reason"]})
            if score < 0.5:
                gaps.append(AlignmentGap(
                    gap_id=str(uuid.uuid4()),
                    gap_type="question_not_taught",
                    severity="critical" if score < 0.25 else "warning",
                    description=(
                        f"Exam question {n} is not covered by the lecture material (judged {score:.2f}): "
                        f"'{_short(q)}'. {verdict['reason']}"
                    ),
                    affected_entity_type="assessment",
                    affected_entity_id=None,
                    score=round(score, 4),
                    recommendation="Teach this topic in the lectures, or remove the question from the exam.",
                    evidence_chunk_ids=[c.chunk_id for c in chunks[:2]],
                ))

        if not scores:
            return self._store(state, self._insufficient_data(
                "content_assessment", "The language model was unavailable - this check was skipped."))

        # 2) Is every lecture topic tested?
        topics = [t["title"] for mod in state.get("modules", [])
                  for wk in mod.get("weeks", []) for t in wk.get("topics", [])][:25]
        if topics:
            q_block = "\n".join(f"Q{i}: {_short(q, QUESTION_CHARS)}" for i, q in zip(ids, questions))
            t_block = "\n".join(f"T{i}: {t}" for i, t in enumerate(topics, 1))
            system = (
                "You check whether lecture topics are tested in an exam.\n"
                "You receive numbered exam questions and numbered topics. For every topic decide how directly "
                "the questions test it: 1.0 = clearly tested; about 0.5 = only partly; 0.0 = not tested. "
                "Judge only from the question texts.\n"
                'Answer ONLY with JSON: {"topics": [{"n": <topic number>, "score": <0.0-1.0>, '
                '"questions": [<question numbers>]}]}'
            )
            data, tokens = self._ask_json(system, f"Exam questions:\n{q_block}\n\nTopics:\n{t_block}")
            tokens_total += tokens
            for d in (data or {}).get("topics", []) or []:
                try:
                    i = int(d["n"])
                    s = max(0.0, min(1.0, float(d.get("score", 0.0))))
                except (KeyError, TypeError, ValueError):
                    continue
                if not 1 <= i <= len(topics):
                    continue
                findings["topic_scores"].append({"topic": topics[i - 1], "score": round(s, 3)})
                if s < 0.4:
                    gaps.append(AlignmentGap(
                        gap_id=str(uuid.uuid4()),
                        gap_type="topic_not_assessed",
                        severity="warning",
                        description=f"Topic '{topics[i - 1]}' is taught but no exam question tests it (judged {s:.2f}).",
                        affected_entity_type="topic",
                        affected_entity_id=None,
                        score=round(s, 4),
                        recommendation=f"Add an exam question on '{topics[i - 1]}'.",
                    ))

        overall = sum(scores) / len(scores)
        status = "pass" if overall >= 0.75 else "warning" if overall >= 0.55 else "fail"
        n_q = sum(1 for g in gaps if g.gap_type == "question_not_taught")
        n_t = sum(1 for g in gaps if g.gap_type == "topic_not_assessed")
        recs = []
        if n_q:
            recs.append(f"{n_q} exam question(s) test material that is not in the lectures.")
        if n_t:
            recs.append(f"{n_t} taught topic(s) are not tested by the exam.")
        result = AlignmentResult(
            agent_name=self.name,
            report_type="content_assessment",
            overall_score=round(overall, 4),
            status=status,
            gaps=gaps,
            findings=findings,
            recommendations=recs,
        )
        logger.info(f"[ContentAssessment] score={overall:.3f} ({status}) | {len(gaps)} gaps")
        updated = self._store(state, result)
        updated["total_tokens"] = state.get("total_tokens", 0) + tokens_total
        return updated
