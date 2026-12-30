"""Two uploads that finish close together must not save the exam questions twice.

Found in the live runs: the structure build looks which questions exist, asks a model for their Bloom levels and only
then saves. A second build that started during the model call saw no questions yet and saved every one again.
"""
import asyncio
import time
import uuid
from types import SimpleNamespace

import pytest

from config import settings

ENGLISH = "Question 1: Sketch the heap after three insertions.\n\nQuestion 2: Explain binary search on a sorted array.\n"
GERMAN = "Aufgabe 1: Skizzieren Sie den Heap nach drei Einfügungen.\n\nAufgabe 2: Erklären Sie die binäre Suche in einem sortierten Feld.\n"


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(settings, "runtime_mode", "live")
    monkeypatch.setattr(settings, "openrouter_api_key", "sk-or-test-key-for-readiness-check")


def _exam(client, headers, monkeypatch, text, code, kind="exam"):
    from services import auto_build
    with monkeypatch.context() as m:
        m.setattr(settings, "runtime_mode", "local_test")
        m.setattr(auto_build, "maybe_auto_extract", lambda course_id, db: asyncio.sleep(0))   # built below, not at upload
        course = client.post("/api/v1/courses", headers=headers, json={"code": code, "title": "Saved once"}).json()["id"]
        assert client.post(f"/api/v1/courses/{course}/artifacts", headers=headers, data={"artifact_type": kind},
                           files={"file": (kind + ".txt", text.encode(), "text/plain")}).status_code == 201
    return course


def _one_topic(chunks):
    """Stand-in for the topic clusters, which need the embedding model in live mode."""
    return [{"label": "Heaps", "chunk_ids": [str(c.id) for c in chunks]}]


async def _titles(course):
    from sqlalchemy import select
    from db.models.course import Assessment
    from db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        return list((await db.scalars(select(Assessment.title).where(Assessment.course_id == uuid.UUID(course)))).all())


@pytest.mark.parametrize("text,code", [(ENGLISH, "ONCE-EN"), (GERMAN, "ONCE-DE")])
def test_two_uploads_finishing_together_save_each_question_once(client, headers, monkeypatch, live, text, code):
    import knowledge.bloom_classifier as bloom
    from services import course_model, ingestion_task
    course = _exam(client, headers, monkeypatch, text, code)
    calls = []
    monkeypatch.setattr(course_model, "classify_text", lambda t: (None, None))      # every question goes to the model
    monkeypatch.setattr(bloom, "classify_many_with_llm", lambda texts, llm=None: calls.append(texts) or time.sleep(.5) or {})

    async def ingested(**kwargs):
        return 1
    monkeypatch.setattr(ingestion_task.RAGService, "get_instance", lambda: SimpleNamespace(ingest_artifact=ingested))

    async def both():
        upload = lambda: ingestion_task._run_ingestion_pipeline(str(uuid.uuid4()), course, "x", "txt", "slides")
        await asyncio.gather(upload(), upload())
        return await _titles(course)

    titles = asyncio.run(both())
    assert titles and len(titles) == len(set(titles)), titles
    assert len(calls) == 1                                                          # the second build found nothing left to ask


def test_questions_another_process_saved_during_the_model_call_are_not_saved_again(client, headers, monkeypatch, live):
    import knowledge.bloom_classifier as bloom
    from db.session import AsyncSessionLocal
    from services import course_model
    course = _exam(client, headers, monkeypatch, ENGLISH, "ONCE-PROCESS")
    monkeypatch.setattr(course_model, "classify_text", lambda t: (None, None))

    async def build():
        async with AsyncSessionLocal() as db:
            result = await course_model.extract_course_model(uuid.UUID(course), db)
            await db.commit()
            return result["assessments_added"]
    added = []

    def model(texts, llm=None):
        if not added:
            added.append(0)
            added[0] = asyncio.run(build())      # the other process does not share this one's lock
        return {}
    monkeypatch.setattr(bloom, "classify_many_with_llm", model)

    async def outer():
        return await build(), await _titles(course)
    late, titles = asyncio.run(outer())
    assert added[0] > 0 and late == 0
    assert len(titles) == added[0] == len(set(titles))


@pytest.mark.parametrize("text,code", [(ENGLISH, "AUDIT-EN"), (GERMAN, "AUDIT-DE")])
def test_an_audit_started_during_the_build_after_an_upload_saves_each_question_once(client, headers, monkeypatch, live, text, code):
    """The audit start builds the structure itself, without the lock that the builds after an upload share."""
    import threading
    import knowledge.bloom_classifier as bloom
    from api.v1.routes import workflow_routes
    from db.session import AsyncSessionLocal
    from services import auto_build, auto_derive, course_model
    course = _exam(client, headers, monkeypatch, text, code)
    waiting, overlap = threading.Event(), []
    monkeypatch.setattr(course_model, "classify_text", lambda t: (None, None))

    def model(texts, llm=None):
        overlap.append(waiting.is_set())
        waiting.set()
        time.sleep(.8)
        return {}
    monkeypatch.setattr(bloom, "classify_many_with_llm", model)

    async def nothing(*args, **kwargs):
        return None

    async def run(**kwargs):
        return str(uuid.uuid4())
    monkeypatch.setattr(auto_derive, "derive_missing_objectives", nothing)
    monkeypatch.setattr(workflow_routes.workflow_service, "start_run", run)      # only the start is tested, not the audit
    failed = []

    async def build():
        async with AsyncSessionLocal() as db:
            await auto_build.maybe_auto_extract(course, db)
            await db.commit()

    def upload():
        try:
            asyncio.run(build())
        except Exception as error:
            failed.append(error)
    thread = threading.Thread(target=upload)
    thread.start()
    assert waiting.wait(10)
    time.sleep(.2)
    started = client.post(f"/api/v1/courses/{course}/run-audit", headers=headers)
    thread.join(30)
    assert started.status_code == 202, started.text
    assert not failed and overlap == [False, True]                                  # both were past their first look
    titles = asyncio.run(_titles(course))
    assert titles and len(titles) == len(set(titles)), titles


def test_the_audit_start_does_not_hold_the_write_lock_during_the_model_call(client, headers, monkeypatch, live):
    """Found in the whole-app test: the call's own trace event waited 15 seconds for the lock and was then lost."""
    import knowledge.bloom_classifier as bloom
    from api.v1.routes import workflow_routes
    from services import auto_derive, course_model, trace
    course = _exam(client, headers, monkeypatch, ENGLISH, "AUDIT-LOCK")
    monkeypatch.setattr(course_model, "classify_text", lambda t: (None, None))
    seen = []

    def model(texts, llm=None):
        started = time.monotonic()
        seen.append((trace.emit("unit_test", {"during": "audit start"}, run_id=f"lock-{uuid.uuid4()}"), time.monotonic() - started))
        return {}
    monkeypatch.setattr(bloom, "classify_many_with_llm", model)

    async def nothing(*args, **kwargs):
        return None

    async def run(**kwargs):
        return str(uuid.uuid4())
    monkeypatch.setattr(auto_derive, "derive_missing_objectives", nothing)
    monkeypatch.setattr(workflow_routes.workflow_service, "start_run", run)
    assert client.post(f"/api/v1/courses/{course}/run-audit", headers=headers).status_code == 202
    assert len(seen) == 1 and seen[0][0] is not None and seen[0][1] < 2, seen       # asked once, and another writer was not blocked


@pytest.mark.parametrize("text,code", [("Heaps keep the largest key at the root. Sorting networks compare fixed pairs.\n", "DERIVE-EN"),
                                       ("Ein Heap hält den größten Schlüssel an der Wurzel. Sortiernetze vergleichen feste Paare.\n", "DERIVE-DE")])
def test_two_audit_starts_at_the_same_moment_derive_the_objectives_once(client, headers, monkeypatch, live, text, code):
    from sqlalchemy import select
    from db.models.course import LearningObjective, Module
    from db.session import AsyncSessionLocal
    from services import auto_derive
    course = uuid.UUID(_exam(client, headers, monkeypatch, text, code, "slides"))
    calls = []
    monkeypatch.setattr(auto_derive, "cluster", _one_topic)
    monkeypatch.setattr(auto_derive, "_llm_texts", lambda *args: calls.append(1) or time.sleep(.5) or {})

    async def one():
        async with AsyncSessionLocal() as db:
            result = await auto_derive.derive_missing_objectives(course, db)
            await db.commit()
            return result["objectives_derived"]

    async def both():
        derived = await asyncio.gather(one(), one())
        async with AsyncSessionLocal() as db:
            return derived, (await db.scalars(select(LearningObjective.code).join(Module).where(Module.course_id == course))).all()
    derived, codes = asyncio.run(both())
    assert len(calls) == 2 and sorted(derived)[0] == 0 and max(derived) == len(codes) == len(set(codes)) > 0


@pytest.mark.parametrize("text,code", [("Heaps keep the largest key at the root. Sorting networks compare fixed pairs.\n", "DERIVE-LOCK-EN"),
                                       ("Ein Heap hält den größten Schlüssel an der Wurzel. Sortiernetze vergleichen feste Paare.\n", "DERIVE-LOCK-DE")])
def test_the_audit_start_does_not_hold_the_write_lock_while_objectives_are_derived(client, headers, monkeypatch, live, text, code):
    """A course that states no objectives: the second model call of an audit start, after the structure build."""
    from api.v1.routes import workflow_routes
    from services import auto_derive, trace
    course = _exam(client, headers, monkeypatch, text, code, "slides")
    seen = []

    def model(*args):
        started = time.monotonic()
        seen.append((trace.emit("unit_test", {"during": "derivation"}, run_id=f"lock-{uuid.uuid4()}"), time.monotonic() - started))
        return {}
    monkeypatch.setattr(auto_derive, "cluster", _one_topic)
    monkeypatch.setattr(auto_derive, "_llm_texts", model)

    async def run(**kwargs):
        return str(uuid.uuid4())
    monkeypatch.setattr(workflow_routes.workflow_service, "start_run", run)
    assert client.post(f"/api/v1/courses/{course}/run-audit", headers=headers).status_code == 202
    assert len(seen) == 1 and seen[0][0] is not None and seen[0][1] < 2, seen
