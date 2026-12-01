"""
LECTIO — Structure Extractor

Reads the text of an uploaded module handbook / syllabus and fills the course
model automatically:

    handbook text  ->  Module  ->  LearningObjective (CLO)
                              ->  Week 1 + Topic      (content list)
                  ->  Assessment (exam form of each module)

Without this step the alignment agents report "Insufficient data (no CLOs ...)"
because modules, CLOs and assessments are otherwise created by hand.

Flow:
  1. Load the chunk texts of every processed module_manual / syllabus artifact
  2. Cut the text into overlapping windows (small enough for the free Groq tier)
  3. Ask the LLM to return the modules in each window as JSON
     (every answer is saved to a cache file, so an interrupted run continues)
  4. Merge duplicates (modules cut by a window border, or two handbook versions)
  5. Write the result to PostgreSQL

Runs as a FastAPI background task; progress is kept in STATUS (in memory).

Optional settings in .env:
  EXTRACTION_MODEL       model for this step only (default: GROQ_MODEL)
  EXTRACTION_DELAY       seconds between LLM calls (default 6)
  EXTRACTION_MAX_TOKENS  response limit per call (default 4000)
  EXTRACTION_REASONING   low | medium | high  (reasoning models such as gpt-oss only)
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import delete, func, select

from config import settings
from db.models.artifact import Chunk, CourseArtifact
from db.models.course import Assessment, LearningObjective, Module, Topic, Week
from db.session import AsyncSessionLocal
from knowledge.bloom_classifier import classify_text

logger = logging.getLogger(__name__)

SOURCE_TYPES      = ("module_manual", "syllabus")
WINDOW_CHARS      = 7000      # ~1800 tokens of input per LLM call
OVERLAP_CHARS     = 600       # so a module cut by a window border is still seen whole once
MAX_RETRIES       = 8
WINDOW_TIMEOUT    = 1200      # hard stop per window in seconds, in case a call hangs
INTER_CALL_DELAY  = 6         # seconds between LLM calls (free-tier rate limit)
RATE_LIMIT_PAD    = 2.0       # extra seconds on top of the wait Groq asks for
MAX_RATE_WAIT     = 120.0
MAX_CLOS          = 12
MAX_TOPICS        = 12
HANDBOOK_TAG      = "[handbook] "   # marks assessments created by this extractor

# Progress per course_id (single backend process -> in-memory is enough)
STATUS: dict[str, dict] = {}


class FatalLLMError(RuntimeError):
    """Errors that retrying cannot fix (bad key, unknown model, daily limit used up)."""


_FATAL_MARKERS = (
    "invalid api key", "invalid_api_key", "error code: 401",
    "model_not_found", "does not exist or you do not have access",
    "tokens per day", "per day (tpd)", "requests per day",
    "request too large", "organization has been restricted",
)


SYSTEM_PROMPT = """You extract structured course data from a university module handbook.
The text may be German or English and may contain tables. Copy the wording from the text. Never invent content.

Return ONLY valid JSON, no prose, in exactly this shape:
{"modules":[{"title":"...","code":"..." or null,"credits":number or null,"description":"..." or null,"learning_objectives":["..."],"topics":["..."],"assessment":{"type":"...","description":"..."} or null}]}

Rules:
- Extract a module only if the text contains its own module description (learning outcomes, content or examination). Do NOT extract study-programme areas, profiles, specialisations, category headings, or entries that only appear in a curriculum table or overview.
- Use the official module title exactly once, without an abbreviation in brackets. If a module is cut off at the start or end of the text, still include it with whatever is visible.
- learning_objectives: the intended learning outcomes / competences (Lernziele, Kompetenzen) of that module, at most 12, each under 300 characters. Write every objective as a complete sentence. If the handbook introduces a list with a stem such as "Students can ..." or "Students know ...", put that stem in front of each list item so every objective keeps its verb. Keep the original language.
- topics: the content items (Inhalte) of that module as short titles, at most 12.
- assessment: the examination form of the module (for example written exam, project, presentation, Klausur, Hausarbeit) with a short description, or null if not stated.
- credits: ECTS credits as a number if stated.
- Ignore tables of contents, general regulations and pages that are not module descriptions. If the text contains no module description, return {"modules":[]}."""


# ═══════════════════════════════════════════════════════════════════════════
# Pure helpers (no DB / no LLM) — easy to test
# ═══════════════════════════════════════════════════════════════════════════

def make_windows(text: str, size: int = WINDOW_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    """Cut text into overlapping windows, preferring paragraph/sentence borders."""
    text = (text or "").strip()
    if not text:
        return []
    windows: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + size, n)
        if end < n:
            lo = max(start + 1, start + size - 800)
            cut = text.rfind("\n\n", lo, end)
            if cut != -1:
                end = cut
            else:
                cut = text.rfind(". ", lo, end)
                if cut != -1:
                    end = cut + 1
        piece = text[start:end].strip()
        if piece:
            windows.append(piece)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return windows


def _parse_json(text: str) -> Any:
    """Extract JSON from LLM output (handles code fences and stray text)."""
    text = re.sub(r"```(?:json)?\s*", "", text or "")
    text = text.replace("```", "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for pattern in (r"\{.*\}", r"\[.*\]"):
        m = re.search(pattern, text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                continue
    raise ValueError(f"No valid JSON in LLM output: {text[:200]}")


def _norm(s: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", "", (s or "").lower())


# "(XAI)" / "[ML]" after a title is an abbreviation, not part of the name
_ACRONYM_BRACKET = re.compile(r"\s*[\(\[]\s*[A-Z][A-Z0-9&/\-]{1,9}\s*[\)\]]")


def _title_key(title: str) -> str:
    return _norm(_ACRONYM_BRACKET.sub("", title or ""))


def _to_number(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        val = float(v)
    else:
        m = re.search(r"\d+(?:[.,]\d+)?", str(v))
        if not m:
            return None
        val = float(m.group(0).replace(",", "."))
    return val if 0 < val < 1000 else None


def _clean_list(items: Any, min_len: int, max_len: int) -> list[str]:
    out: list[str] = []
    if not isinstance(items, list):
        return out
    for it in items:
        s = re.sub(r"\s+", " ", str(it or "")).strip()
        if len(s) >= min_len:
            out.append(s[:max_len])
    return out


def map_assessment_type(raw: Optional[str]) -> str:
    """Map free text to the types the audit agents know."""
    s = (raw or "").lower()
    if any(k in s for k in ("exam", "klausur", "written", "schriftlich", "oral", "mündlich", "muendlich")):
        return "exam"
    if any(k in s for k in ("project", "projekt")):
        return "project"
    if any(k in s for k in ("quiz", "test", "multiple")):
        return "quiz"
    if any(k in s for k in ("practical", "lab", "praktikum", "praktisch")):
        return "practical"
    return "assignment"


# Handbooks mostly say "understand" / "know" / German verbs, which the standard
# classifier (measurable verbs only) does not contain. Highest level first.
_BLOOM_FALLBACK: list[tuple[str, tuple[str, ...]]] = [
    ("create",     ("entwickeln", "entwerfen", "konzipieren", "gestalten", "entwurf")),
    ("evaluate",   ("bewerten", "beurteilen", "bewertung", "reflektieren")),
    ("analyse",    ("analysieren", "untersuchen", "vergleichen", "analyse")),
    ("apply",      ("anwenden", "umsetzen", "einsetzen", "implementieren", "durchf\u00fchren", "nutzen")),
    ("understand", ("understand", "comprehend", "familiar", "insight", "aware",
                    "verstehen", "erkl\u00e4ren", "beschreiben", "erl\u00e4utern", "einordnen",
                    "darstellen", "diskutieren")),
    ("remember",   ("know", "knowledge", "acquire", "kennen", "wissen", "benennen", "nennen",
                    "wiedergeben", "kenntnisse")),
]


def _classify(text: str) -> tuple[Optional[str], Optional[str]]:
    """Standard Bloom classifier first, then the handbook-wording fallback."""
    level, verb = classify_text(text)
    if level:
        return level, verb
    low = (text or "").lower()
    for lvl, stems in _BLOOM_FALLBACK:
        for stem in stems:
            m = re.search(rf"\b{re.escape(stem)}\w*", low)
            if m:
                return lvl, m.group(0)
    return None, None


def _retry_after_seconds(msg: str) -> Optional[float]:
    """Parse 'Please try again in 16.36s' / '1m3.2s' / '850ms' from a rate-limit error."""
    m = re.search(r"try again in\s+([0-9hms.]+)", msg or "", re.I)
    if not m:
        return None
    total, found = 0.0, False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", m.group(1)):
        found = True
        v = float(num)
        total += {"ms": v / 1000, "s": v, "m": v * 60, "h": v * 3600}[unit]
    return total if found else None


_STOPWORDS = {"of", "for", "and", "the", "in", "to", "with", "a", "an", "on",
              "und", "der", "die", "das", "f\u00fcr", "im", "zu", "mit", "von"}

# Headings that are not modules
_GENERIC_TITLE_KEYS = {"aiprofile", "aiprofiles", "profile", "profiles", "electivecourses",
                       "electives", "elective", "wahlpflichtmodule", "wahlpflichtmodul", "wahlmodule"}


def _title_tokens(title: str) -> frozenset:
    """Word set of a title for fuzzy matching (spelling variants, plural, word order)."""
    t = _ACRONYM_BRACKET.sub("", title or "").lower()
    out = set()
    for w in re.findall(r"[a-z\u00e4\u00f6\u00fc\u00df0-9]+", t):
        if w in _STOPWORDS:
            continue
        w = w.replace("isation", "ization")
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return frozenset(out)


def _similar_titles(a: frozenset, b: frozenset) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    return len(a) >= 3 and len(b) >= 3 and len(a & b) / len(a | b) >= 0.85


def _clean_module(m: Any) -> Optional[dict]:
    if not isinstance(m, dict):
        return None
    title = re.sub(r"\s+", " ", str(m.get("title") or "")).strip()
    if len(title) < 3 or not _title_key(title):
        return None
    assess = m.get("assessment") if isinstance(m.get("assessment"), dict) else None
    if assess and not (assess.get("type") or assess.get("description")):
        assess = None
    return {
        "title":               title[:500],
        "code":                str(m.get("code") or "").strip() or None,
        "credits":             _to_number(m.get("credits")),
        "description":         re.sub(r"\s+", " ", str(m.get("description") or "")).strip() or None,
        "learning_objectives": _clean_list(m.get("learning_objectives"), 10, 500),
        "topics":              _clean_list(m.get("topics"), 3, 500),
        "assessment":          ({"type": str(assess.get("type") or "").strip(),
                                 "description": str(assess.get("description") or "").strip()}
                                if assess else None),
        "_artifact_id":        m.get("_artifact_id"),
    }


def _absorb(cur: dict, new: dict) -> None:
    """Merge module `new` into `cur`: longer description, union of CLOs and topics."""
    if new["description"] and (not cur["description"] or len(new["description"]) > len(cur["description"])):
        cur["description"] = new["description"]
    if cur["credits"] is None:
        cur["credits"] = new["credits"]
    if not cur["code"]:
        cur["code"] = new["code"]
    for name in ("learning_objectives", "topics"):
        seen = {_norm(x) for x in cur[name]}
        for x in new[name]:
            if _norm(x) not in seen:
                cur[name].append(x)
                seen.add(_norm(x))
    a = new["assessment"]
    if a and (cur["assessment"] is None
              or len(a.get("description", "")) > len(cur["assessment"].get("description", ""))):
        cur["assessment"] = a


def _is_junk(m: dict) -> bool:
    """A generic heading, or an entry with nothing the audit could use."""
    if _title_key(m["title"]) in _GENERIC_TITLE_KEYS:
        return True
    return not (m["learning_objectives"] or m["topics"] or m["assessment"])


def merge_modules(window_results: list[list[dict]]) -> list[dict]:
    """
    Merge the module lists of all windows:
      1. same title (abbreviations in brackets ignored)  -> one module
      2. near-identical titles (Visualisation/Visualization, word order, plural) -> one module
      3. generic headings and empty entries are dropped
    """
    exact: dict[str, dict] = {}
    for mods in window_results:
        for m in mods:
            c = _clean_module(m)
            if c is None:
                continue
            key = _title_key(c["title"])
            if key in exact:
                _absorb(exact[key], c)
            else:
                exact[key] = c

    kept: list[dict] = []
    kept_tokens: list[frozenset] = []
    for c in exact.values():
        tok = _title_tokens(c["title"])
        for i, other in enumerate(kept_tokens):
            if _similar_titles(tok, other):
                _absorb(kept[i], c)
                break
        else:
            kept.append(c)
            kept_tokens.append(tok)

    result, dropped = [], []
    for m in kept:
        (dropped if _is_junk(m) else result).append(m)
    if dropped:
        logger.info("[Extractor] dropped %d entries that are not modules: %s",
                    len(dropped), "; ".join(m["title"] for m in dropped[:20]))
    for m in result:
        m["learning_objectives"] = m["learning_objectives"][:MAX_CLOS]
        m["topics"]              = m["topics"][:MAX_TOPICS]
    return result


# ═══════════════════════════════════════════════════════════════════════════
# Cache — every answered window is kept, so an interrupted run can continue
# ═══════════════════════════════════════════════════════════════════════════

def _model_name() -> str:
    return os.environ.get("EXTRACTION_MODEL") or settings.groq_model


def _cache_file(course_id: str) -> Path:
    # /app/uploads is a Docker volume, so the cache survives container restarts
    return Path(settings.artifact_storage_path) / ".extraction_cache" / f"{course_id}.json"


def _system_prompt(language: str = "") -> str:
    """Base prompt; with a language, objectives/topics are written (translated) in that language."""
    lang = re.sub(r"[^A-Za-z ]", "", language or "").strip()[:20]
    if not lang:
        return SYSTEM_PROMPT
    lang = {"en": "English", "de": "German"}.get(lang.lower(), lang)
    return (SYSTEM_PROMPT + f"\n- OUTPUT LANGUAGE: Write title, learning_objectives, topics and assessment in {lang}. "
            "If the handbook text is in another language, translate it faithfully: "
            "do not summarise, shorten or add anything.")


def _window_key(model: str, window: str, language: str = "") -> str:
    # model, prompt and language are part of the key: changing any of them invalidates old answers
    return hashlib.sha1((model + "\x00" + _system_prompt(language) + "\x00" + window).encode("utf-8")).hexdigest()


def _load_cache(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_cache(path: Path, cache: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[Extractor] could not write cache: {e}")


# ═══════════════════════════════════════════════════════════════════════════
# LLM
# ═══════════════════════════════════════════════════════════════════════════

def _make_llm():
    from langchain_groq import ChatGroq
    kwargs: dict[str, Any] = {}
    effort = os.environ.get("EXTRACTION_REASONING")
    if effort:
        kwargs["reasoning_effort"] = effort   # older langchain-groq versions move it into model_kwargs by themselves
    return ChatGroq(
        model=_model_name(),
        groq_api_key=settings.groq_api_key,
        temperature=0.0,
        max_tokens=int(os.environ.get("EXTRACTION_MAX_TOKENS") or 4000),
        timeout=60,
        max_retries=0,
        **kwargs,
    )


def _call_llm_sync(llm, window: str, deadline: Optional[float] = None, language: str = "") -> dict:
    """One extraction call. Waits exactly as long as Groq asks when rate-limited."""
    from langchain_core.messages import HumanMessage, SystemMessage

    last: Optional[Exception] = None
    attempt = 0
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = llm.invoke([
                SystemMessage(content=_system_prompt(language)),
                HumanMessage(content=f'Text:\n"""\n{window}\n"""'),
            ])
            data = _parse_json(resp.content)
            if isinstance(data, list):
                data = {"modules": data}
            return data if isinstance(data, dict) else {"modules": []}
        except Exception as e:  # noqa: BLE001
            last = e
            msg = str(e)
            if any(k in msg.lower() for k in _FATAL_MARKERS):
                raise FatalLLMError(msg[:300]) from e

            retry_in = _retry_after_seconds(msg)
            if retry_in is not None:
                wait = min(retry_in + RATE_LIMIT_PAD, MAX_RATE_WAIT)
            elif isinstance(e, ValueError):      # answer was not JSON: just ask again
                wait = 3.0
            else:
                wait = min(15.0 * attempt, 60.0)

            if deadline is not None and time.time() + wait > deadline:
                break
            logger.warning(f"[Extractor] LLM attempt {attempt}/{MAX_RETRIES} failed: {msg[:200]} - retry in {wait:.0f}s")
            time.sleep(wait)
    raise RuntimeError(f"LLM failed after {attempt} attempts: {last}")


# ═══════════════════════════════════════════════════════════════════════════
# Database
# ═══════════════════════════════════════════════════════════════════════════

async def count_modules(db, course_id: str) -> int:
    res = await db.execute(
        select(func.count()).select_from(Module).where(Module.course_id == uuid.UUID(course_id))
    )
    return int(res.scalar() or 0)


async def count_sources(db, course_id: str) -> int:
    res = await db.execute(
        select(func.count()).select_from(CourseArtifact).where(
            CourseArtifact.course_id == uuid.UUID(course_id),
            CourseArtifact.artifact_type.in_(SOURCE_TYPES),
            CourseArtifact.processing_status == "done",
        )
    )
    return int(res.scalar() or 0)


async def _load_sources(db, course_id: str) -> list[tuple[uuid.UUID, str, str]]:
    """[(artifact_id, filename, full_text)] for every processed handbook/syllabus."""
    cid = uuid.UUID(course_id)
    arts = (await db.execute(
        select(CourseArtifact)
        .where(
            CourseArtifact.course_id == cid,
            CourseArtifact.artifact_type.in_(SOURCE_TYPES),
            CourseArtifact.processing_status == "done",
        )
        .order_by(CourseArtifact.uploaded_at)
    )).scalars().all()

    sources = []
    for a in arts:
        texts = (await db.execute(
            select(Chunk.text).where(Chunk.artifact_id == a.id).order_by(Chunk.chunk_index)
        )).scalars().all()
        if texts:
            sources.append((a.id, a.original_filename or a.filename, "\n\n".join(texts)))
    return sources


async def _persist(db, course_id: str, modules: list[dict], replace: bool) -> dict:
    cid = uuid.UUID(course_id)

    if replace:
        await db.execute(delete(Module).where(Module.course_id == cid))
        await db.execute(delete(Assessment).where(
            Assessment.course_id == cid,
            Assessment.description.like(HANDBOOK_TAG + "%"),
        ))
        await db.flush()

    n_clo = n_assess = 0
    for i, m in enumerate(modules, start=1):
        mod = Module(
            course_id=cid,
            title=m["title"],
            description=m["description"],
            sequence_number=i,
            credit_weight=m["credits"],
        )
        db.add(mod)
        await db.flush()

        for j, text in enumerate(m["learning_objectives"], start=1):
            level, verb = _classify(text)
            db.add(LearningObjective(
                module_id=mod.id,
                text=text,
                code=f"M{i}-CLO{j}",
                bloom_level=level,
                bloom_verb=verb,
                source_document_id=m.get("_artifact_id"),
                is_generated=False,
            ))
            n_clo += 1

        if m["topics"]:
            week = Week(module_id=mod.id, week_number=1, title="Handbook content")
            db.add(week)
            await db.flush()
            for k, t in enumerate(m["topics"], start=1):
                db.add(Topic(week_id=week.id, title=t, sequence_order=k))

        a = m.get("assessment")
        if a:
            raw_type = a.get("type") or "assessment"
            db.add(Assessment(
                course_id=cid,
                title=f"{m['title']} - {raw_type}"[:500],
                type=map_assessment_type(f"{raw_type} {a.get('description', '')}"),
                description=HANDBOOK_TAG + (a.get("description") or raw_type),
            ))
            n_assess += 1

    await db.flush()
    return {"modules": len(modules), "learning_objectives": n_clo, "assessments": n_assess}


# ═══════════════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════════════

def get_status(course_id: str) -> Optional[dict]:
    return STATUS.get(course_id)


def _set(course_id: str, **kw) -> None:
    STATUS.setdefault(course_id, {}).update(kw)


async def run_extraction(course_id: str, replace: bool = False,
                         start_window: int = 0, max_windows: int = 0, language: str = "") -> None:
    """Background task. Never raises — errors end up in STATUS[course_id]."""
    STATUS[course_id] = {
        "state": "running", "phase": "loading text",
        "windows_done": 0, "windows_total": 0, "windows_failed": 0, "windows_cached": 0,
        "modules": 0, "learning_objectives": 0, "assessments": 0,
        "error": None,
    }
    try:
        async with AsyncSessionLocal() as db:
            sources = await _load_sources(db, course_id)
        if not sources:
            raise RuntimeError(
                "No processed module_manual/syllabus found. Upload one and wait until its status is 'done'."
            )

        jobs = [(aid, w) for aid, _name, text in sources for w in make_windows(text)]
        in_text = len(jobs)
        if start_window:
            jobs = jobs[start_window:]
        if max_windows:
            jobs = jobs[:max_windows]
        total = len(jobs)
        if total == 0:
            raise RuntimeError(f"No text windows in this range (the text has {in_text} windows).")
        _set(course_id, phase="reading with LLM", windows_total=total, windows_in_text=in_text)
        logger.info(f"[Extractor] course {course_id}: {len(sources)} source(s), {total} window(s)")

        model      = _model_name()
        cache_path = _cache_file(course_id)
        cache      = _load_cache(cache_path)
        delay      = float(os.environ.get("EXTRACTION_DELAY") or INTER_CALL_DELAY)
        llm        = None        # created on first real call, so a fully cached run needs no key
        collected: list[list[dict]] = []
        failed = cached = 0

        for idx, (aid, window) in enumerate(jobs, start=1):
            key = _window_key(model, window, language)
            from_cache = key in cache
            try:
                if from_cache:
                    mods = cache[key]
                    cached += 1
                else:
                    if llm is None:
                        llm = _make_llm()
                    deadline = time.time() + WINDOW_TIMEOUT - 30
                    data = await asyncio.wait_for(
                        asyncio.to_thread(_call_llm_sync, llm, window, deadline, language),
                        timeout=WINDOW_TIMEOUT,
                    )
                    mods = [m for m in data.get("modules", []) if isinstance(m, dict)]
                    cache[key] = mods
                    _save_cache(cache_path, cache)
                collected.append([dict(m, _artifact_id=aid) for m in mods])
                logger.info(f"[Extractor] window {idx}/{total}: {len(mods)} module(s)"
                            f"{' (from cache)' if from_cache else ''}")
            except FatalLLMError as e:
                raise FatalLLMError(
                    f"Stopped at window {idx}/{total}. Progress is saved ({len(cache)} windows) - "
                    f"run the same command again later to continue. Reason: {e}"
                ) from e
            except Exception as e:  # noqa: BLE001
                failed += 1
                logger.error(f"[Extractor] window {idx}/{total} failed: {type(e).__name__}: {e}")
            _set(course_id, windows_done=idx, windows_failed=failed, windows_cached=cached)
            if not from_cache and idx < total:
                await asyncio.sleep(delay)

        if failed == total:
            raise RuntimeError("All LLM calls failed. See: docker compose logs backend | grep -i extractor")

        _set(course_id, phase="saving")
        modules = merge_modules(collected)
        if not modules:
            raise RuntimeError("The LLM found no module descriptions in the text.")

        async with AsyncSessionLocal() as db:
            counts = await _persist(db, course_id, modules, replace)
            await db.commit()

        _set(course_id, state="done", phase="finished", **counts)
        logger.info(f"[Extractor] course {course_id} done: {counts}")

    except Exception as e:  # noqa: BLE001
        logger.error(f"[Extractor] course {course_id} FAILED: {e}", exc_info=True)
        _set(course_id, state="error", phase="failed", error=str(e)[:500])
