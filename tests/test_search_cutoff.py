"""What the reranker drops is no proof of absence: an objective whose passages were all dropped is scored on the closest ones."""
from types import SimpleNamespace

import pytest

from agents.metadata_content_agent import MetadataContentAlignmentAgent
from config import settings
from rag.chunking.chunk_models import RetrievedChunk
from rag.rag_service import RAGService
from rag.retrieval.reranker import CrossEncoderReranker

EN = ("LO5: Explain how a neural network learns its weights from training data.",
      "Backpropagation: the gradient of the loss changes the weights of the network after every batch of training data.")
DE = ("LZ5: Die Studierenden können erklären, wie ein neuronales Netz seine Gewichte lernt.",
      "Backpropagation: Der Gradient des Fehlers verändert die Gewichte der neuronalen Netze nach jedem Durchlauf.")


def agent_with(passages, logits, monkeypatch):
    """The real search service and reranker with stand-ins for the two models: `passages` = [(id, text, similarity)] in fused order."""
    monkeypatch.setattr(settings, "runtime_mode", "live")
    monkeypatch.setattr(settings, "retrieval_backend", "neural")
    ranker = CrossEncoderReranker()
    ranker._model = SimpleNamespace(predict=lambda pairs: [logits.get(text, -9.0) for _, text in pairs])
    service = object.__new__(RAGService)
    service._load_sparse_chunks = lambda course_id: [{"chunk_id": p[0]} for p in passages]
    service._hybrid = SimpleNamespace(retrieve=lambda **kw: [RetrievedChunk(i, t, s, "a", "slides", "course", n, None, None, None)
                                                             for n, (i, t, s) in enumerate(passages, 1)])
    service._reranker = ranker
    agent = MetadataContentAlignmentAgent()
    agent._rag, agent.search_query = service, None
    return agent


def others(n=12):
    return [(f"other-{k}", f"Unrelated passage number {k} about the history of chess clubs in town {k}.", .30) for k in range(n)]


@pytest.mark.parametrize("objective,passage", [EN, DE])
def test_a_taught_objective_the_reranker_does_not_recognise_is_scored_on_its_closest_passage(objective, passage, monkeypatch):
    agent = agent_with(others()[:4] + [("week5", passage, .60)] + others()[4:], {}, monkeypatch)
    score, gap, _ = agent._audit_clo({"id": "o5", "code": "LO5", "text": objective}, "course")
    assert agent.last_evidence[0] == "week5" and score > .4 and agent.unclear
    assert gap is None or (gap.severity == "warning" and "Unclear, please check" in gap.description and gap.evidence_chunk_ids[0] == "week5")


@pytest.mark.parametrize("objective", ["LO8: Design a reinforcement learning agent that uses Q-learning.",
                                       "LZ8: Die Studierenden können einen Agenten für bestärkendes Lernen entwerfen."])
def test_an_objective_taught_nowhere_is_still_reported_and_never_passes(objective, monkeypatch):
    agent = agent_with(others(), {}, monkeypatch)
    score, gap, _ = agent._audit_clo({"id": "o8", "code": "LO8", "text": objective}, "course")
    assert score < .55 and gap.gap_type == "clo_not_covered" and gap.severity == "warning" and gap.affected_entity_id == "o8"


def test_a_clear_match_is_scored_as_before_and_closest_passages_are_not_mixed_in(monkeypatch):
    objective, passage = EN
    agent = agent_with([("near", "A closer but unrecognised passage.", .70)] + others() + [("week5", passage, .60)], {passage: 3.0}, monkeypatch)
    score, _, _ = agent._audit_clo({"id": "o5", "code": "LO5", "text": objective}, "course")
    assert agent.last_evidence == ["week5"] and not agent.unclear


def test_other_checks_still_see_an_empty_result(monkeypatch):
    """The week check reads "nothing found" as an untaught topic, so the default search must keep the cut-off."""
    agent = agent_with(others(), {}, monkeypatch)
    assert agent._retrieve("lecture slides covering Bayesian networks", "course", 6, {}) == []


def test_nothing_uploaded_on_the_subject_keeps_the_old_finding(monkeypatch):
    agent = agent_with([], {}, monkeypatch)
    score, gap, _ = agent._audit_clo({"id": "o5", "code": "LO5", "text": EN[0]}, "course")
    assert score == 0.0 and "No supporting evidence found" in gap.description and not agent.unclear
