"""Page furniture is not course content: footers, bullets and agenda slides, exam title pages, coded German objectives.
Every case is a false finding seen on the AI-written test courses (2026-12-28 to 2026-12-30)."""
from types import SimpleNamespace

import pytest

from agents.content_assessment_agent import ContentAssessmentAlignmentAgent
from agents.metadata_content_agent import _COMPETENCE, _CONTENT_HINT
from knowledge.outline_rules import is_fragment_of, outcome_lines, prose_outcomes
from rag.chunking.chunk_models import RetrievedChunk
from services import delivery_check, peer_review

FOOTER = {"en": "Introduction to Artificial Intelligence", "de": "Einführung in die Künstliche Intelligenz"}
DECK = {"en": ["Agenda\n• Hash tables\n• Genetic algorithms\n• Fairness", "Hash tables\n• A hash function maps keys to slots.\n• Chaining stores colliding\nentries in a linked list.",
               "Genetic algorithms\n• Crossover combines two parents.\n• Mutation changes single genes.", "Fairness\n• Audit error rates separately for each group."],
        "de": ["Gliederung\n• Hashtabellen\n• Genetische Algorithmen\n• Fairness", "Hashtabellen\n• Eine Hashfunktion bildet Schlüssel auf Plätze ab.\n• Verkettung speichert kollidierende\nEinträge in einer Liste.",
               "Genetische Algorithmen\n• Kreuzung kombiniert zwei Eltern.\n• Mutation verändert einzelne Gene.", "Fairness\n• Fehlerraten für jede Gruppe getrennt prüfen."]}
SPOKEN = {"en": "Welcome to the introduction to artificial intelligence. The hash function maps all keys to slots. With chaining the colliding entries go into a linked list.",
          "de": "Willkommen zur Einführung in die künstliche Intelligenz. Die Hashfunktion bildet alle Schlüssel auf Plätze ab. Bei der Verkettung kommen kollidierende Einträge in eine Liste."}


def _slide(text, page, kind="slides", powerpoint=False):
    return RetrievedChunk(f"{kind}-{page}", text, 0., "artifact-" + kind, kind, "course", None if powerpoint else page, page if powerpoint else None,
                          None, text.split("\n")[0], {"filename": kind})


def _pdf(language):
    return [_slide(f"{text}\n{FOOTER[language]} {page}", page) for page, text in enumerate(DECK[language], start=2)]


@pytest.mark.parametrize("language", ["en", "de"])
def test_footers_and_agendas_are_no_planned_content_and_every_bullet_is_a_point(language):
    sections = delivery_check.planned_sections(_pdf(language))
    assert [s["title"] for s in sections] == [t.split("\n")[0] for t in DECK[language][1:]]
    assert [len(s["points"]) for s in sections] == [2, 2, 1]                    # the wrapped second bullet stays one point
    assert not any(FOOTER[language] in s["text"] or "•" in s["text"] for s in sections)


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_slide_that_was_never_lectured_is_not_partly_covered_through_its_footer(language):
    check = delivery_check.verify(_pdf(language), [_slide(SPOKEN[language], 1, "transcript")])
    assert [s["status"] for s in check["sections"]] == ["covered", "not_covered", "not_covered"]


def test_powerpoint_lines_are_points_and_short_decks_keep_repeated_lines():
    slides = [_slide("Hash tables\nA hash function maps keys to slots\nChaining stores colliding entries in a list", 1, powerpoint=True)]
    assert delivery_check.planned_sections(slides)[0]["points"] == ["A hash function maps keys to slots", "Chaining stores colliding entries in a list"]
    twice = [_slide(f"Topic {n}\nBinary search halves the array.", n) for n in (1, 2)]
    assert len(delivery_check.planned_sections(twice)) == 2                     # two pages prove no footer
    words = delivery_check.planned_sections([_slide("Collections\n• Stack\n• Queue\n• Heap", 1)])
    assert len(words) == 1 and len(words[0]["points"]) == 1                     # one-word bullets are read together, not lost


def test_a_slide_about_an_agenda_is_still_content():
    slides = [_slide("Agenda setting theory\n• Media decide which topics people discuss.", 1)]
    assert delivery_check.planned_sections(slides)[0]["title"] == "Agenda setting theory"


def _exam(*texts, kind="exam"):
    from services.course_model import _exam_questions
    artifact = SimpleNamespace(id="exam", artifact_type=kind)
    return _exam_questions([(SimpleNamespace(id=n, text=t), artifact) for n, t in enumerate(texts)])


@pytest.mark.parametrize("title,task", [
    ("Written exam\nTime: 90 minutes. Answer all questions.", "Question 1: Explain chaining. (12 points)"),
    ("Klausur\nZeit: 90 Minuten. Bearbeiten Sie alle Aufgaben.", "Aufgabe 1: Erklären Sie die Verkettung. (12 Punkte)")])
def test_the_title_of_an_exam_is_no_question(title, task):
    asked = task.split(": ")[1]
    assert _exam(title, task) == {0: [], 1: [asked]}
    assert _exam(title + "\n" + task) == {0: [asked]}                          # title and first task in one passage


def test_text_that_may_be_a_question_is_kept():
    assert _exam("Why does hashing need a good function?", "Question 1: Explain chaining.")[0]
    assert _exam("Warm-up task (5 points): name one sorting method.", "Question 1: Explain chaining.")[0]
    assert _exam("Question 1: Explain chaining.", "Use the table on page 3.")[1] == ["Use the table on page 3."]
    assert _exam("Explain chaining.", "Compare it with probing.") == {0: ["Explain chaining."], 1: ["Compare it with probing."]}


def test_points_that_were_split_from_their_question_are_no_question():
    assert _exam("Question 1: Explain chaining.", "(12 points)", "(15 Punkte)\nQuestion 2: Apply binary search.") == {
        0: ["Explain chaining."], 1: [], 2: ["Apply binary search."]}
    assert _exam("Explain chaining.", "(12 points)") == {0: ["Explain chaining."], 1: []}                 # also without numbered tasks


@pytest.mark.parametrize("heading,first,second", [
    ("Lernziele", "LZ1: Die Studierenden können die Verkettung erklären.", "LZ2: Die Studierenden können die Suche anwenden."),
    ("Learning outcomes", "LO1: The students can explain chaining in a hash table.", "LO2: The students can apply binary search to a list.")])
def test_a_coded_objective_right_after_its_heading_is_read_once_with_its_code(heading, first, second):
    text = "\n".join([heading, first, second])
    prose = prose_outcomes(text)
    lines = [l for l in outcome_lines(text, True) if not is_fragment_of(l, prose)] + prose
    assert lines == [first, second]


@pytest.mark.parametrize("text,soft", [
    ("Discuss the ethical risks of automated decisions and propose countermeasures.", False),
    ("Die Studierenden können ethische Risiken automatisierter Entscheidungen diskutieren.", False),
    ("Discuss their own results with experts.", True), ("Sie können ihre Ergebnisse kritisch diskutieren.", True),
    ("Lead a discussion with stakeholders.", True), ("Present project results convincingly in a team.", True)])
def test_discussing_a_subject_is_content_and_discussing_own_results_is_a_skill(text, soft):
    assert bool(_COMPETENCE.search(text) and not _CONTENT_HINT.search(text)) is soft


def test_a_single_question_is_named_in_its_finding_and_points_are_not_searched(monkeypatch):
    agent, searched = ContentAssessmentAlignmentAgent(), []
    chunk = SimpleNamespace(chunk_id="s", score=.2, text="Sorting.")
    monkeypatch.setattr(agent, "_retrieve", lambda text, *_, **__: searched.append(text) or [chunk])
    question = "Design an agent that uses Q-learning to leave a maze. (14 points)"
    _, gaps, _ = agent._audit_assessment({"id": "a", "title": "exam.pdf · source 1", "questions": [{"text": question}]}, "course")
    weak = next(g for g in gaps if g.gap_type == "assessment_weak_support")
    assert "14 points" not in searched[0] and "Q-learning" in searched[0]
    assert question[:60] in weak.description and peer_review._question_of(weak) == question    # the cross-check now knows it is unsupported
