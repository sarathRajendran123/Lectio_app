"""
LECTIO — Course Director Agent
Supervisor node in the LangGraph graph.

Responsibilities:
  1. Load course context from PostgreSQL on first invocation
  2. Route to the correct next agent based on workflow state
  3. Merge alignment results from parallel agents
  4. Decide when to trigger generation vs proceed to HITL
  5. Guard against infinite loops (max_iterations)

Routing logic:
  START  → load context → META_CONTENT (always first)
         → CONTENT_ASSESSMENT (parallel in concept, sequential in graph)
         → META_ASSESSMENT
         → CONTENT_DELIVERY
         → CONTENT_GENERATION (only if gaps found requiring content)
         → STAKEHOLDER (always last)
         → END
"""

import logging
from typing import List

from agents.base_agent import BaseAgent
from agents.graph.state import (
    AlignmentGap, AlignmentResult, LectioWorkflowState,
    Node, WorkflowStatus,
)

logger = logging.getLogger(__name__)

# Alignment agents in execution order
ALIGNMENT_SEQUENCE = [
    Node.META_CONTENT,
    Node.CONTENT_ASSESSMENT,
    Node.META_ASSESSMENT,
    Node.CONTENT_DELIVERY,
]


class CourseDirectorAgent(BaseAgent):
    name = "course_director"

    def run(self, state: LectioWorkflowState) -> LectioWorkflowState:
        iteration = state.get("iteration", 0) + 1

        # Safety guard
        if iteration > state.get("max_iterations", 20):
            logger.error("Max iterations exceeded — aborting workflow")
            return {
                **state,
                "iteration": iteration,
                "workflow_status": WorkflowStatus.FAILED,
                "current_node": Node.END,
            }

        updates: dict = {"iteration": iteration}

        # ── Step 1: Load course context (first call only) ──────────────────────
        if not state.get("course_metadata"):
            logger.info(f"[Director] Loading course context for {state['course_id']}")
            context = self._load_course_context(state["course_id"], state.get("initiated_by"))
            updates.update(context)

        state = {**state, **updates}

        # ── Step 2: Determine next node ────────────────────────────────────────
        completed = set(state.get("alignment_results", {}).keys())
        # Merge before routing, otherwise generation is skipped on the fourth report.
        if len(completed) == 4:
            if not state.get("cross_checked"):
                # Agents check each other's serious findings with their own results before anything is merged or drafted.
                from services.peer_review import cross_check
                updates["cross_checked"] = cross_check(state) or {"checked": 0}
            updates["all_gaps"] = self._merge_gaps(state.get("alignment_results", {}))
            updates["gap_sources"] = {g.gap_id: r.agent_name for r in state.get("alignment_results", {}).values()
                                      if isinstance(r, AlignmentResult) for g in r.gaps}
            state = {**state, **updates}
        next_node  = self._route(completed, state)
        updates["current_node"] = next_node

        # ── Step 3: If all alignment done → merge gaps ─────────────────────────
        alignment_keys = {
            Node.META_CONTENT:       "metadata_content",
            Node.CONTENT_ASSESSMENT: "content_assessment",
            Node.META_ASSESSMENT:    "metadata_assessment",
            Node.CONTENT_DELIVERY:   "content_delivery",
        }
        all_done = all(
            alignment_keys[n] in completed for n in ALIGNMENT_SEQUENCE
        )

        if all_done and not state.get("all_gaps"):
            merged = self._merge_gaps(state.get("alignment_results", {}))
            updates["all_gaps"] = merged
            logger.info(
                f"[Director] All alignment checks done. "
                f"Merged {len(merged)} unique gaps."
            )

        from services import trace
        from services.intent import ref as intent_ref
        from services.agent_messages import send
        serious = sum(1 for g in state.get("all_gaps") or [] if isinstance(g, AlignmentGap) and g.severity in ("critical", "warning"))
        intent = state.get("course_intent") or {}
        under = f" Work under the course intent (version {intent.get('version')})." if intent else ""
        text = {
            Node.META_CONTENT: "Please check whether each learning objective is taught in the slides, readings and transcripts.",
            Node.CONTENT_ASSESSMENT: "Please check whether each exam question is supported by the teaching material.",
            Node.META_ASSESSMENT: "Please check whether each learning objective is tested by an exam question.",
            Node.CONTENT_DELIVERY: "Please check whether the planned topics have material, and compare transcripts with the plan.",
            Node.CONTENT_GENERATION: f"The cross-check is done and {serious} serious finding(s) remain. Please write drafts "
                                     "where new content can fix one; the agent that raised each finding sends you its request.",
            Node.STAKEHOLDER: "Please sort all findings and drafts, check what needs the lecturer, and prepare the report.",
        }.get(next_node, "All steps are done; the run ends.")
        send(self.name, next_node, "task_assignment", text + (under if next_node not in (Node.END, Node.STAKEHOLDER) else ""),
             extra={"intent": intent_ref(state.get("course_intent")),
                    "constraint_ids": [c["id"] for c in state.get("lecturer_constraints") or []],
                    "completed_dimensions": sorted(completed), "iteration": iteration},
             run_id=state.get("run_id"), course_id=state.get("course_id"))
        logger.info(f"[Director] Routing → {next_node} (iteration {iteration})")
        return {**state, **updates}

    # ── Routing ───────────────────────────────────────────────────────────────

    def _route(self, completed: set, state: LectioWorkflowState) -> str:
        alignment_keys = {
            "metadata_content":    Node.META_CONTENT,
            "content_assessment":  Node.CONTENT_ASSESSMENT,
            "metadata_assessment": Node.META_ASSESSMENT,
            "content_delivery":    Node.CONTENT_DELIVERY,
        }

        # Run alignment agents in order
        for key, node in alignment_keys.items():
            if key not in completed:
                return node

        # All alignment done — decide on generation
        gaps = state.get("all_gaps") or []
        from config import settings
        needs_generation = settings.generation_auto_enabled and any(
            g.severity in ("critical", "warning") for g in gaps
            if isinstance(g, AlignmentGap)
        )
        already_attempted = state.get("generation_attempted", False)

        if needs_generation and not already_attempted:
            return Node.CONTENT_GENERATION

        # Nothing left to do — go to HITL
        return Node.STAKEHOLDER

    # ── Context Loader ────────────────────────────────────────────────────────

    def _load_course_context(self, course_id: str, user_id: str = "") -> dict:
        """
        Load structured course data from PostgreSQL synchronously.
        Called once at the start of each workflow run.
        Note: agents run in sync context (LangGraph nodes are sync by default).
        """
        return self._run_async(self._async_load(course_id, user_id))

    async def _async_load(self, course_id: str, user_id: str = "") -> dict:
        from db.session import AsyncSessionLocal
        from db.repositories.course_repository import CourseRepository

        async with AsyncSessionLocal() as db:
            repo   = CourseRepository(db)
            course = await repo.get_by_id_with_modules(__import__("uuid").UUID(course_id))

            if not course:
                return {"course_metadata": {}, "modules": [], "assessments": [], "course_intent": None, "lecturer_constraints": [], "guidance": "", "dismissed_findings": {}}

            metadata = {
                "id":       str(course.id),
                "code":     course.code,
                "title":    course.title,
                "level":    course.level,
                "credits":  course.credits,
                "semester": course.semester,
                "year":     course.year,
                "description": course.description,
                "model_version": course.updated_at.isoformat(),
            }

            modules = []
            for mod in course.modules:
                clos = [
                    {
                        "id":          str(clo.id),
                        "code":        clo.code,
                        "text":        clo.text,
                        "bloom_level": clo.bloom_level,
                    }
                    for clo in mod.learning_objectives
                ]
                weeks = []
                for wk in mod.weeks:
                    topics = [
                        {"id": str(t.id), "title": t.title}
                        for t in wk.topics
                    ]
                    weeks.append({
                        "week_number": wk.week_number,
                        "title":       wk.title,
                        "topics":      topics,
                    })
                modules.append({
                    "id":              str(mod.id),
                    "title":           mod.title,
                    "sequence_number": mod.sequence_number,
                    "clos":            clos,
                    "weeks":           weeks,
                })

            assessments = [
                {
                    "id":             str(a.id),
                    "title":          a.title,
                    "type":           a.type,
                    "weight_percent": float(a.weight_percent or 0),
                    "week_due":       a.week_due,
                    "description": a.description,
                    "questions": [{"id":str(q.id),"text":q.text,"bloom_level":q.bloom_level} for q in a.questions],
                }
                for a in course.assessments
            ]

            from sqlalchemy import select
            from db.models.artifact import CourseArtifact
            import uuid
            artifacts=list((await db.scalars(select(CourseArtifact).where(CourseArtifact.course_id==uuid.UUID(course_id)))).all())
            manifest=[{"id":str(a.id),"filename":a.original_filename,"checksum":a.checksum,"type":a.artifact_type,"status":a.processing_status,"processed_at":a.processed_at.isoformat() if a.processed_at else None} for a in artifacts]
            # Goal propagation: the lecturer's stated intent and constraints travel with the run from here on.
            from services import constraints as lecturer_constraints, intent as course_intent
            intent = await course_intent.active(db, course_id)
            rules = await lecturer_constraints.active(db, user_id, course_id) if user_id else []
            return {
                "course_intent": intent,
                "lecturer_constraints": rules,
                "guidance": lecturer_constraints.guidance(intent, rules),
                "dismissed_findings": await lecturer_constraints.dismissed_findings(db, course_id),
                "source_manifest": manifest,
                "artifact_ids": [a["id"] for a in manifest if a["status"]=="done"],
                "course_metadata": metadata,
                "modules":         modules,
                "assessments":     assessments,
            }

    # ── Gap Merging ───────────────────────────────────────────────────────────

    def _merge_gaps(self, results: dict) -> List[AlignmentGap]:
        """
        Merge gaps from all agents, deduplicating by (gap_type, affected_entity_id).
        When the same entity is flagged by multiple agents, keep the highest severity.
        """
        seen:   dict = {}

        severity_rank = {"critical": 3, "warning": 2, "info": 1, "pass": 0}

        for result in results.values():
            if not isinstance(result, AlignmentResult):
                continue
            for gap in result.gaps:
                key = (gap.gap_type, gap.affected_entity_id or gap.description[:50])
                if key in seen:
                    existing = seen[key]
                    if severity_rank.get(gap.severity, 0) > severity_rank.get(existing.severity, 0):
                        seen[key] = gap
                else:
                    seen[key] = gap

        return list(seen.values())