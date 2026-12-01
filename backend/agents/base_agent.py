"""
LECTIO — Base Agent
All specialised agents inherit from this class.
Provides: LLM access, RAG retrieval, structured JSON parsing, error handling.
"""

import asyncio
import concurrent.futures
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from agents.graph.state import LectioWorkflowState, WorkflowError

logger = logging.getLogger(__name__)


class BaseAgent:
    """
    Abstract base for all LECTIO agents.

    Subclasses implement `run(state) → LectioWorkflowState`.
    """

    name: str = "base_agent"

    def __init__(self):
        self._llm = None
        self._rag = None

    # ── Sync/Async Bridge ───────────────────────────────────────────────────────
    # LangGraph nodes run synchronously, but our DB/RAG calls are async. We're
    # always invoked from inside FastAPI's already-running event loop, so plain
    # asyncio.run(...) fails with "cannot be called from a running event loop".
    # This runs the coroutine on its own dedicated thread/loop instead, which
    # works whether or not a loop is already running on the calling thread.
    @staticmethod
    def _run_async(coro):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            # No loop running on this thread — safe to use asyncio.run() directly.
            return asyncio.run(coro)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()

    # ── LLM ───────────────────────────────────────────────────────────────────

    def _get_llm(self):
        if self._llm is None:
            from langchain_groq import ChatGroq
            from config import settings
            self._llm = ChatGroq(
                model=settings.groq_model,
                groq_api_key=settings.groq_api_key,
                temperature=0.0,      # Low temperature for factual analysis
                max_tokens=4000,
                timeout=90,
            )
        return self._llm

    # ── RAG ───────────────────────────────────────────────────────────────────

    def _get_rag(self):
        if self._rag is None:
            from rag.rag_service import RAGService
            self._rag = RAGService.get_instance()
        return self._rag

    def _retrieve(self, query: str, course_id: str, top_k: int = 8, where: Optional[dict] = None,
                  rerank: bool = True):
        """Retrieve grounded context chunks."""
        return self._get_rag().retrieve(
            query=query,
            course_id=course_id,
            top_k=top_k,
            where=where,
            rerank=rerank,
        )

    def _has_artifacts(self, course_id: str, types: list) -> bool:
        """True if at least one processed artifact of one of these types exists for the course."""
        import uuid
        from sqlalchemy import func, select
        from db.models.artifact import CourseArtifact
        from db.session import AsyncSessionLocal

        async def _count():
            async with AsyncSessionLocal() as db:
                res = await db.execute(
                    select(func.count()).select_from(CourseArtifact).where(
                        CourseArtifact.course_id == uuid.UUID(str(course_id)),
                        CourseArtifact.artifact_type.in_(types),
                        CourseArtifact.processing_status == "done",
                    )
                )
                return int(res.scalar() or 0)

        return self._run_async(_count()) > 0

    def _insufficient_data(self, report_type: str, message: str):
        """Result for a check that cannot run because the material was not uploaded."""
        import uuid
        from agents.graph.state import AlignmentGap, AlignmentResult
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

    # ── LLM Utilities ─────────────────────────────────────────────────────────

    def _invoke(self, system: str, human: str) -> tuple[str, int]:
        """
        Call the LLM and return (content, tokens_used).
        Handles token tracking for cost monitoring.
        """
        from langchain_core.messages import HumanMessage, SystemMessage
        llm = self._get_llm()
        response = llm.invoke([
            SystemMessage(content=system),
            HumanMessage(content=human),
        ])
        tokens = response.response_metadata.get("token_usage", {}).get("total_tokens", 0)
        return response.content, tokens

    def _judge_coverage(self, statement: str, chunks: list, kind: str = "learning objective"):
        """
        Ask the LLM how well the excerpts cover the statement. (Search similarity cannot be used for
        this: its values sit in a narrow band and do not separate covered from not covered.)
        Returns {"score": 0..1, "covered_by": [excerpt numbers], "reason": str, "tokens": int} or None.
        """
        import time

        if not chunks:
            return None
        parts = []
        for i, c in enumerate(chunks[:5], start=1):
            page = c.page_number or c.slide_number or "?"
            parts.append(f"[{i}] ({c.artifact_type}, p.{page}) {c.text[:600]}")
        human = f"{kind.capitalize()}: {statement}\n\nExcerpts:\n" + "\n\n".join(parts)
        system = (
            "You judge whether course material covers a learning objective or a lecture topic.\n"
            "You receive the statement and numbered excerpts from slides or transcripts. The excerpts may be "
            "in a different language than the statement. Judge only from the excerpts.\n"
            'Answer ONLY with JSON: {"score": <0.0-1.0>, "covered_by": [<excerpt numbers>], '
            '"reason": "<one short sentence>"}\n'
            "score 1.0 = clearly taught in the excerpts; about 0.5 = touched on or only partly covered; "
            "0.0 = not in the excerpts."
        )
        for attempt in range(1, 5):
            try:
                content, tokens = self._invoke(system, human)
                data = self._parse_json(content)
                score = max(0.0, min(1.0, float(data["score"])))
                covered = [int(x) for x in data.get("covered_by", []) if str(x).isdigit()]
                return {"score": score, "covered_by": covered,
                        "reason": str(data.get("reason", ""))[:300], "tokens": tokens}
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if any(k in msg.lower() for k in ("invalid api key", "error code: 401", "model_not_found", "per day")):
                    logger.warning(f"[Judge] LLM refused the request, giving up: {msg[:200]}")
                    return None
                wait = 10.0 * attempt
                m = re.search(r"try again in\s+(?:(\d+)m)?\s*(\d+(?:\.\d+)?)s", msg, re.I)
                if m:
                    wait = int(m.group(1) or 0) * 60 + float(m.group(2)) + 1
                logger.warning(f"[Judge] attempt {attempt}/4 failed: {msg[:160]}")
                if attempt < 4:
                    time.sleep(min(wait, 60))
        return None

    def _parse_json(self, text: str) -> Any:
        """
        Extract and parse JSON from LLM output.
        Handles markdown code fences and stray text around JSON.
        """
        # Strip markdown fences
        text = re.sub(r"```(?:json)?\s*", "", text)
        text = re.sub(r"```", "", text)
        text = text.strip()

        # Try direct parse first
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Find first JSON object or array
        for pattern in [r"\{.*\}", r"\[.*\]"]:
            m = re.search(pattern, text, re.DOTALL)
            if m:
                try:
                    return json.loads(m.group(0))
                except json.JSONDecodeError:
                    continue

        raise ValueError(f"Could not extract valid JSON from LLM output: {text[:200]}")

    # ── State Helpers ─────────────────────────────────────────────────────────

    def _log_error(self, state: LectioWorkflowState, message: str) -> LectioWorkflowState:
        err = WorkflowError(
            agent=self.name,
            message=message,
            ts=datetime.now(timezone.utc).isoformat(),
        )
        errors = list(state.get("error_log", []))
        errors.append(err)
        return {**state, "error_log": errors}

    def _add_tokens(self, state: LectioWorkflowState, n: int) -> dict:
        return {"total_tokens": state.get("total_tokens", 0) + n}

    def _gap_id(self) -> str:
        return str(uuid.uuid4())

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    # ── Abstract ──────────────────────────────────────────────────────────────

    def run(self, state: LectioWorkflowState) -> LectioWorkflowState:
        raise NotImplementedError(f"{self.name}.run() must be implemented")