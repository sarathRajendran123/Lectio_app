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

TEACHING_TYPES = ("slides", "transcript", "reading", "other")   # the file types the content checks search
DELIVERY_TYPES = ("slides", "transcript")


def missing_material_reason(state, types, wanted: str, subject: str) -> Optional[str]:
    """Why a check cannot run when no processed file of the types it searches exists, else None.
    Searching an empty set would score every item 0 and read as a failing course, when the data is only missing
    (or a file carries the wrong type, such as slides uploaded as a syllabus)."""
    manifest = state.get("source_manifest")
    if manifest is None:   # a state built without the file list (older runs, direct agent calls): make no claim
        return None
    done = [a for a in manifest if a.get("status") == "done"]
    if any(a.get("type") in types for a in done):
        return None
    labels = sorted({a.get("type") for a in done if a.get("type")})
    labelled = f" Your processed files are labelled: {', '.join(labels)}." if labels else ""
    return (f"Not checked: no {wanted} uploaded, so there is nothing to compare {subject} with.{labelled} "
            "If a file has the wrong type (for example lecture slides uploaded as a syllabus), change its type on the upload page and run the check again.")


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
            from config import settings
            from llm.openrouter import OpenRouterChat
            self._llm = OpenRouterChat(
                prompt_version="audit-review/3",
                temperature=0.1,      # Low temperature for factual analysis
                max_tokens=settings.llm_max_tokens_audit,
            )
        return self._llm

    # ── RAG ───────────────────────────────────────────────────────────────────

    def _get_rag(self):
        if self._rag is None:
            from rag.rag_service import RAGService
            self._rag = RAGService.get_instance()
        return self._rag

    def _retrieve(self, query: str, course_id: str, top_k: int = 8, where: Optional[dict] = None, rerank: bool = True):
        """Retrieve grounded context chunks."""
        chunks = self._get_rag().retrieve(
            query=query,
            course_id=course_id,
            top_k=top_k,
            where=where,
            rerank=rerank,
        )
        from services import trace
        trace.emit("tool_call", {"tool": "retrieve", "query_fingerprint": trace.fingerprint(query)[:16], "top_k": top_k,
                                 "filter": where, "results": len(chunks), "chunk_ids": [c.chunk_id for c in chunks[:8]]})
        return chunks

    def _closest(self, query: str, course_id: str, top_k: int = 8, where: Optional[dict] = None):
        """The nearest passages by measured similarity, for a query whose results the reranker all dropped. They are no
        clear match: the reranker also drops taught material that is worded differently, so show them as "please check"."""
        return sorted(self._retrieve(query, course_id, max(top_k, 10), where, rerank=False), key=lambda c: c.score, reverse=True)[:top_k]

    # ── LLM Utilities ─────────────────────────────────────────────────────────

    def _invoke(self, system: str, human: str, validate=None) -> tuple[str, int]:
        """
        Call the LLM and return (content, tokens_used); cached results cost 0 tokens.
        `validate(content)` must raise on unusable output so it is never cached.
        """
        from langchain_core.messages import HumanMessage, SystemMessage
        llm = self._get_llm()
        response = llm.invoke([
            SystemMessage(content=system),
            HumanMessage(content=human),
        ], validate=validate)
        tokens = response.response_metadata.get("token_usage", {}).get("total_tokens", 0)
        return response.content, tokens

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