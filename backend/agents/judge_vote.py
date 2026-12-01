"""
LECTIO - Judge stabilisation for borderline scores

The LLM judge runs at temperature 0, but a score that lands close to a decision threshold
can still flip between runs. For those borderline scores only, the judge is asked again
with the excerpts in a different order, and the median of the judgements is used.
Clear passes and clear failures are not re-judged, so the extra cost stays small.

Settings (optional, in .env):
  JUDGE_VOTES=3        number of judgements for a borderline score (1 turns voting off)
  JUDGE_BAND=0.07      how close to a threshold counts as borderline
"""

import logging
import os

logger = logging.getLogger(__name__)

THRESHOLDS = (0.25, 0.40, 0.50, 0.55)   # critical / warning limits used by the alignment checks


def _settings():
    try:
        votes = max(1, int(os.environ.get("JUDGE_VOTES", "3")))
    except ValueError:
        votes = 3
    try:
        band = float(os.environ.get("JUDGE_BAND", "0.07"))
    except ValueError:
        band = 0.07
    return votes, band


def is_borderline(score: float, band: float) -> bool:
    return any(abs(score - t) <= band for t in THRESHOLDS)


def _views(chunks: list, n: int) -> list:
    """n-1 different orderings of the same excerpts."""
    views = [list(reversed(chunks)), list(chunks[1:]) + list(chunks[:1]), list(chunks[2:]) + list(chunks[:2])]
    return views[: max(0, n - 1)]


def combine(results: list) -> dict:
    """Median score of several judgements; keeps the reason of the judgement closest to the median."""
    scores = sorted(float(r["score"]) for r in results)
    med = scores[len(scores) // 2]
    pick = min(results, key=lambda r: abs(float(r["score"]) - med))
    out = dict(pick)
    out["score"] = med
    out["tokens"] = sum(int(r.get("tokens") or 0) for r in results)
    out["reason"] = (f"{pick.get('reason') or ''} "
                     f"[median of {len(results)} judgements: {', '.join(f'{s:.2f}' for s in scores)}]").strip()
    return out


def install() -> bool:
    from agents.base_agent import BaseAgent
    orig = getattr(BaseAgent, "_judge_coverage", None)
    if orig is None or getattr(orig, "_voting", False):
        return False

    def voted(self, statement, chunks, *args, **kwargs):
        first = orig(self, statement, chunks, *args, **kwargs)
        votes, band = _settings()
        if votes <= 1 or not first or not chunks or len(chunks) < 2:
            return first
        try:
            if not is_borderline(float(first["score"]), band):
                return first
            results = [first]
            for view in _views(list(chunks), votes):
                r = orig(self, statement, view, *args, **kwargs)
                if r and r.get("score") is not None:
                    results.append(r)
            return combine(results) if len(results) > 1 else first
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[JudgeVote] voting failed, using the first judgement: {e}")
            return first

    voted._voting = True
    BaseAgent._judge_coverage = voted
    logger.info("[JudgeVote] borderline-score voting enabled")
    return True
