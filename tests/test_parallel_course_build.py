"""Two uploads that finish close together both build the course structure. Seen live on 2026-12-29 and 2026-12-30: every exam
question was saved twice, because the second build read the course while the first was still waiting for the model."""
import asyncio
import time
import uuid

import pytest
from sqlalchemy import func, select

import knowledge.bloom_classifier as bloom
from config import settings
from db.models.course import Assessment, AssessmentQuestion, LearningObjective, Module, Week
from db.session import AsyncSessionLocal
from services import auto_build, course_model

EN = ("Learning outcomes\nStudents will be able to sketch the heap property.\nWeek 1: Heaps\nWeek 2: Sorting\n",
      "Question 1: Name-dropping aside, what about heaps?\n\nQuestion 2: Sorting networks and you?\n")
DE = ("Lernziele\nDie Studierenden können die Heap-Eigenschaft skizzieren.\nWoche 1: Heaps\nWoche 2: Sortieren\n",
      "Aufgabe 1: Wie steht es um Heaps?\n\nAufgabe 2: Und die Sortiernetze?\n")


def course_with(client, headers, monkeypatch, files):
    """A course whose files are read but whose structure is not built yet, with a slow stand-in for the Bloom model."""
    monkeypatch.setattr(auto_build, "maybe_auto_extract", lambda course_id, db: asyncio.sleep(0))
    course = client.post("/api/v1/courses", headers=headers, json={"code": "PAR-" + uuid.uuid4().hex[:6], "title": "Parallel"}).json()["id"]
    for kind, text in files:
        assert client.post(f"/api/v1/courses/{course}/artifacts", headers=headers, data={"artifact_type": kind},
                           files={"file": (kind + ".txt", text.encode(), "text/plain")}).status_code == 201
    monkeypatch.undo()
    calls = []

    def model(texts, llm=None):
        calls.append(list(texts))
        time.sleep(.3)
        return {}

    monkeypatch.setattr(bloom, "classify_many_with_llm", model)
    monkeypatch.setattr(settings, "runtime_mode", "live")
    monkeypatch.setattr(settings, "openrouter_api_key", "sk-or-test-key-for-readiness-check")
    return uuid.UUID(course), calls


def twice(build):
    async def one(delay):
        await asyncio.sleep(delay)
        async with AsyncSessionLocal() as db:
            result = await build(db)
            await db.commit()
            return result

    async def both():
        return await asyncio.gather(one(0), one(.1))
    return asyncio.run(both())


def stored(course):
    async def read():
        async with AsyncSessionLocal() as db:
            titles = (await db.scalars(select(Assessment.title).where(Assessment.course_id == course))).all()
            questions = (await db.scalars(select(AssessmentQuestion.text).join(Assessment).where(Assessment.course_id == course))).all()
            objectives = (await db.scalars(select(LearningObjective.text).join(Module).where(Module.course_id == course))).all()
            modules = (await db.scalars(select(Module.title).where(Module.course_id == course))).all()
            weeks = await db.scalar(select(func.count(Week.id)).join(Module).where(Module.course_id == course))
            return titles, questions, objectives, modules, weeks
    return asyncio.run(read())


@pytest.mark.parametrize("syllabus,exam", [EN, DE])
def test_two_overlapping_extractions_save_everything_once(syllabus, exam, client, headers, monkeypatch):
    course, calls = course_with(client, headers, monkeypatch, [("exam", exam), ("syllabus", syllabus)])
    results = twice(lambda db: course_model.extract_course_model(course, db))
    assert len(calls) == 2                                                       # they really overlapped
    titles, questions, objectives, modules, weeks = stored(course)
    assert titles and questions and objectives and weeks == 2
    for values in (titles, questions, objectives, modules):
        assert len(values) == len(set(values)), values
    assert sorted(r["assessments_added"] for r in results) == [0, len(titles)]   # the second reports what it really added


@pytest.mark.parametrize("exam", [EN[1], DE[1]])
def test_an_exam_uploaded_before_the_syllabus_is_saved_once(exam, client, headers, monkeypatch):
    """The live case: no objectives yet, so nothing with a fixed id stopped the second build."""
    course, _ = course_with(client, headers, monkeypatch, [("exam", exam)])
    twice(lambda db: course_model.extract_course_model(course, db))
    titles, questions, *_ = stored(course)
    assert titles and len(titles) == len(set(titles)) and len(questions) == len(set(questions))


def test_the_build_after_an_upload_waits_for_the_one_before_and_does_not_ask_the_model_again(client, headers, monkeypatch):
    course, calls = course_with(client, headers, monkeypatch, [("exam", EN[1])])
    twice(lambda db: auto_build.maybe_auto_extract(course, db))
    titles, *_ = stored(course)
    assert len(titles) == len(set(titles)) and len(calls) == 1


def test_a_failed_build_does_not_block_the_next_one(client, headers, monkeypatch):
    course, _ = course_with(client, headers, monkeypatch, [("exam", EN[1])])
    real, attempts = course_model.extract_course_model, []

    async def fails_once(course_id, db):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("first build failed")
        return await real(course_id, db)

    monkeypatch.setattr(course_model, "extract_course_model", fails_once)
    first, second = twice(lambda db: auto_build.maybe_auto_extract(course, db))
    assert first is None and second["assessments_added"] >= 1
