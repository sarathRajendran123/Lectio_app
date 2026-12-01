"""
LECTIO - Agent-level audit log

Wraps every workflow node so that each agent run is written to the agent_steps table:
which agent, which model, how long, how many tokens, what it concluded, and any error.
Logging can never break an audit: failures here are only logged.
"""

import logging
import time
import uuid

logger = logging.getLogger(__name__)


async def _insert(row: dict) -> None:
    from db.models.generated_content import AgentStep
    from db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        db.add(AgentStep(**row))
        await db.commit()


def _summarise_output(state: dict, out: dict) -> str:
    if not isinstance(out, dict):
        return "done"
    before = state.get("alignment_results", {}) or {}
    parts = []
    for rtype, res in (out.get("alignment_results", {}) or {}).items():
        if before.get(rtype) is res:
            continue
        try:
            parts.append(f"{rtype}: score {res.overall_score:.0%}, {res.status}, {len(res.gaps)} gap(s)")
        except Exception:  # noqa: BLE001
            parts.append(f"{rtype}: done")
    if parts:
        return "; ".join(parts)
    nxt = out.get("current_node")
    return f"next step: {nxt}" if nxt else "done"


def traced(agent, step_type: str, fn):
    """Return a node function that runs fn(state) and logs one agent step."""

    def node(state):
        started = time.perf_counter()
        tokens_before = int(state.get("total_tokens", 0) or 0)
        out, status, error = None, "completed", None
        try:
            out = fn(state)
            return out
        except Exception as e:  # noqa: BLE001
            status, error = "failed", str(e)[:500]
            raise
        finally:
            try:
                run_id = state.get("run_id")
                if run_id:
                    tokens_after = int((out or {}).get("total_tokens", tokens_before) or tokens_before)
                    row = {
                        "run_id": uuid.UUID(str(run_id)),
                        "agent_name": agent.name,
                        "step_type": step_type,
                        "input_summary": (
                            f"model={getattr(agent, 'model_spec', '?')}; "
                            f"objectives={sum(len(m.get('clos', [])) for m in state.get('modules', []) or [])}; "
                            f"assessments={len(state.get('assessments', []) or [])}"
                        ),
                        "output_summary": _summarise_output(state, out) if out is not None else (error or "failed"),
                        "tokens_used": max(0, tokens_after - tokens_before),
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                        "status": status,
                        "error_message": error,
                    }
                    agent._run_async(_insert(row))
            except Exception as e:  # noqa: BLE001
                logger.warning(f"[AuditTrace] could not log step for {agent.name}: {e}")

    return node
