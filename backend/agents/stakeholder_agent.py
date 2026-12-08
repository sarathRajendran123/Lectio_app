"""
LECTIO — Stakeholder Agent
Final node before HITL pause.

Responsibilities:
  1. Load reviewer preferences from episodic memory
  2. Create ApprovalRequest records for every generated item
  3. Persist alignment reports and generated content to PostgreSQL
  4. Set workflow status to WAITING_FOR_HUMAN (pauses LangGraph)
  5. On resume (after human decisions): record decisions + learn preferences
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import List

from agents.base_agent import BaseAgent
from agents.graph.state import (
    ApprovalRequest, GeneratedContentItem,
    LectioWorkflowState, Node, WorkflowStatus,
)

logger = logging.getLogger(__name__)


def _as_uuid(value):
    """Coerce an agent-state id string to a UUID; None if absent or malformed."""
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError):
        return None


class StakeholderAgent(BaseAgent):
    name = "stakeholder_agent"

    def run(self, state: LectioWorkflowState) -> LectioWorkflowState:
        course_id    = state["course_id"]
        run_id       = state["run_id"]
        initiated_by = state.get("initiated_by", "")
        generated    = state.get("generated_items", [])

        from agents.quality_broker import broker
        state = {**state, "broker_review": broker(state.get("alignment_results",{}))}
        # 1. Load reviewer preferences from episodic memory
        preferences = self._load_preferences(initiated_by)

        # 2. Persist alignment reports to DB
        self._persist_reports(state, run_id, course_id)

        # 3. Persist generated content + create approval queue
        pending = self._create_approval_queue(
            generated, run_id, course_id, initiated_by
        )

        logger.info(
            f"[Stakeholder] {len(pending)} items queued for approval | "
            f"run={run_id}"
        )
        self._tell_lecturer(state, pending)

        # 4. If nothing to approve → complete workflow
        if not pending:
            return {
                **state,
                "reviewer_preferences": preferences,
                "workflow_status":      WorkflowStatus.COMPLETED,
                "current_node":         Node.END,
            }

        # 5. Pause for human review
        return {
            **state,
            "reviewer_preferences":  preferences,
            "pending_approvals":     pending,
            "workflow_status":       WorkflowStatus.WAITING,
            "current_node":          Node.END,   # LangGraph halts here
        }

    def _tell_lecturer(self, state, pending):
        """The Stakeholder agent is the lecturer's only point of contact: one summary, plus anything only they can decide."""
        from services.agent_messages import send
        gaps = [g for r in (state.get("alignment_results") or {}).values() for g in (getattr(r, "gaps", None) or [])]
        counts = {s: sum(1 for g in gaps if g.severity == s) for s in ("critical", "warning", "info")}
        cross = state.get("cross_checked") or {}
        text = (f"The audit found {len(gaps)} point(s): " + ", ".join(f"{n} {s}" for s, n in counts.items() if n) + "." if gaps
                else "The audit found nothing to raise.")
        if cross.get("checked"):
            text += (f" A second agent cross-checked {cross['checked']} serious finding(s): {cross.get('agrees', 0)} confirmed, "
                     f"{cross.get('disagrees', 0)} disputed; disputed findings were lowered and show both views.")
        text += (f" {len(pending)} draft(s) wait for your decision; nothing changes in the course until you approve and apply one."
                 if pending else " No drafts are waiting.")
        send(self.name, "lecturer", "report", text)
        for conflict in (state.get("broker_review") or {}).get("possible_conflicts") or []:
            send(self.name, "lecturer", "escalation",
                 "Two findings recommend opposite changes to the same item (one says add or raise, the other remove or lower). "
                 "Only you can decide which applies.", about={"entity_id": conflict.get("entity_id"),
                                                              "finding_ids": conflict.get("finding_ids")})

    # ── Episodic Memory ───────────────────────────────────────────────────────

    def _load_preferences(self, user_id: str) -> str:
        """
        Load reviewer preference patterns from agent_memory table.
        Returns a plain-English string injected into generation prompts.
        """
        if not user_id:
            return ""
        try:
            return self._run_async(self._async_load_prefs(user_id))
        except Exception as e:
            logger.warning(f"[Stakeholder] Could not load preferences: {e}")
            return ""

    async def _async_load_prefs(self, user_id: str) -> str:
        from db.session import AsyncSessionLocal
        from sqlalchemy import select
        from db.models.agent_memory import AgentMemory

        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(AgentMemory)
                .where(
                    AgentMemory.user_id == uuid.UUID(user_id),
                    AgentMemory.memory_type == "reviewer_preference",
                )
                .order_by(AgentMemory.updated_at.desc())
                .limit(1)
            )
            record = result.scalar_one_or_none()
            if record:
                return record.content.get("preferences", "")
        return ""

    # ── DB Persistence ────────────────────────────────────────────────────────

    def _persist_reports(self, state: LectioWorkflowState, run_id: str, course_id: str):
        """Write alignment reports to PostgreSQL alignment_reports table."""
        try:
            self._run_async(self._async_persist_reports(state, run_id, course_id))
        except Exception as e:
            logger.error(f"[Stakeholder] Failed to persist reports: {e}", exc_info=True)
            raise

    async def _async_persist_reports(self, state, run_id, course_id):
        from db.session import AsyncSessionLocal
        from db.models.report import AlignmentReport, AlignmentGapRecord

        async with AsyncSessionLocal() as db:
            for report_type, result in state.get("alignment_results", {}).items():
                result.findings["broker_review"] = state.get("broker_review",{})
                result.findings["source_manifest"] = state.get("source_manifest",[])
                result.findings["analysis_method"] = __import__("config").settings.runtime_mode
                result.findings["score_notice"] = "Heuristic evidence score, not a calibrated probability"
                if not hasattr(result, "to_dict"):
                    continue
                report = AlignmentReport(
                    run_id=uuid.UUID(run_id),
                    course_id=uuid.UUID(course_id),
                    report_type=report_type,
                    overall_score=result.overall_score,
                    status=result.status,
                    gap_count=len(result.gaps),
                    findings=result.to_dict(),
                    recommendations=result.recommendations,
                )
                db.add(report)
                await db.flush()

                for gap in result.gaps:
                    db.add(AlignmentGapRecord(
                        id=uuid.UUID(gap.gap_id),
                        report_id=report.id,
                        gap_type=gap.gap_type,
                        severity=gap.severity,
                        description=gap.description,
                        affected_entity_type=gap.affected_entity_type,
                        affected_entity_id=(
                            uuid.UUID(gap.affected_entity_id)
                            if gap.affected_entity_id else None
                        ),
                        score=gap.score,
                        recommendation=gap.recommendation,
                    ))
                    from services import trace
                    await trace.aemit("finding_recorded", {"dimension": report_type, "gap_type": gap.gap_type, "severity": gap.severity,
                        "evidence_chunk_ids": list(gap.evidence_chunk_ids or []), "source_agent": result.agent_name},
                        db=db, subject=("gap", gap.gap_id), run_id=run_id, course_id=course_id, agent=self.name,
                        task_id=f"{run_id}:{result.agent_name}:{report_type}")

            await db.commit()

    def _create_approval_queue(
        self,
        generated:    List[GeneratedContentItem],
        run_id:       str,
        course_id:    str,
        reviewer_id:  str,
    ) -> List[ApprovalRequest]:
        """Persist generated content and build ApprovalRequest list."""
        try:
            return self._run_async(
                self._async_create_queue(generated, run_id, course_id, reviewer_id)
            )
        except Exception as e:
            logger.error(f"[Stakeholder] Failed to create approval queue: {e}", exc_info=True)
            raise

    async def _async_create_queue(self, generated, run_id, course_id, reviewer_id):
        from db.session import AsyncSessionLocal
        from db.models.generated_content import GeneratedContentRecord

        pending = []
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            known = set((await db.execute(select(GeneratedContentRecord.content_type, GeneratedContentRecord.content)
                .where(GeneratedContentRecord.course_id == uuid.UUID(course_id)))).all())
            for item in generated:
                if (item.content_type, item.content) in known:
                    continue   # identical draft already in the lecturer's queue
                known.add((item.content_type, item.content))
                record = GeneratedContentRecord(
                    id=uuid.UUID(item.item_id),
                    run_id=uuid.UUID(run_id),
                    course_id=uuid.UUID(course_id),
                    content_type=item.content_type,
                    title=item.title,
                    content=item.content,
                    bloom_level=item.bloom_level,
                    citations=item.citations,
                    confidence_score=item.confidence,
                    approval_status="pending",
                    model_used=__import__("config").settings.openrouter_model if __import__("config").settings.runtime_mode == "live" else "local-test-template",
                    source_gap_id=_as_uuid(item.source_gap_id),
                )
                db.add(record)
                review = getattr(item, "review", None) or {}
                if review:
                    await db.flush()
                    from db.models.governance import DraftReview
                    intent = review.get("intent") or {}
                    db.add(DraftReview(content_id=record.id, score=review.get("score", 0.0), threshold=review.get("threshold", 0.0),
                        passed=bool(review.get("passed")), attempts=review.get("attempts", 1), issues=review.get("issues", []),
                        checks=review.get("checks", {}), rationale=review.get("rationale", ""), task_id=review.get("task_id"),
                        intent_id=intent.get("id"), intent_version=intent.get("version"), constraint_ids=review.get("constraint_ids", [])))
                from services import trace
                await trace.aemit("draft_queued", {"gap_id": item.source_gap_id, "content_type": item.content_type,
                    "quality_score": review.get("score"), "quality_passed": review.get("passed"), "attempts": review.get("attempts", 1)},
                    db=db, subject=("draft", item.item_id), run_id=run_id, course_id=course_id, agent=self.name,
                    task_id=review.get("task_id"))
                pending.append(ApprovalRequest(
                    request_id=str(uuid.uuid4()),
                    content_item_id=item.item_id,
                    content_type=item.content_type,
                    title=item.title,
                    content=item.content,
                    reviewer_id=reviewer_id or None,
                    created_at=datetime.now(timezone.utc).isoformat(),
                ))

            await db.commit()

        return pending