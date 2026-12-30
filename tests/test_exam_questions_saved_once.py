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


def _exam(client, headers, monkeypatch, text, code):
    from services import auto_build
    with monkeypatch.context() as m:
        m.setattr(settings, "runtime_mode", "test")
        m.setattr(auto_build, "maybe_auto_extract", lambda course_id, db: asyncio.sleep(0))   # built below, not at upload
        course = client.post("/api/v1/courses", headers=headers, json={"code": code, "title": "Saved once"}).json()["id"]
        assert client.post(f"/api/v1/courses/{course}/artifacts", headers=headers, data={"artifact_type": "exam"},
                           files={"file": ("exam.txt", text.encode(), "text/plain")}).status_code == 201
    return course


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


def test_a_single_question_gets_enough_room_for_the_reply(monkeypatch):
    import llm.openrouter as openrouter
    from knowledge.bloom_classifier import classify_many_with_llm
    room = []

    class Model:
        def __init__(self, max_tokens=None, **kwargs):
            room.append(max_tokens)

        def invoke(self, messages):
            return SimpleNamespace(content='{"items": [{"n": 1, "level": "apply", "verb": "sketch"}]}')
    monkeypatch.setattr(openrouter, "OpenRouterChat", Model)
    assert classify_many_with_llm(["Sketch the heap."]) == {0: ("apply", "sketch")}
    classify_many_with_llm(["Sketch the heap."] * 40)
    assert room == [440, 1900]                   # live, one item was cut off at 100 tokens
