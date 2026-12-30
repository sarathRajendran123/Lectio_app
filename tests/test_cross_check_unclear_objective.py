"""The cross-check may only lower a finding with real teaching evidence, not with an unclear or missing score."""
from types import SimpleNamespace

import pytest

from services.peer_review import _objective_taught

EN = {"code": "LO5", "text": "Explain how a neural network learns with gradient descent"}
DE = {"code": "LZ5", "text": "Die Studierenden können erklären, wie ein neuronales Netz lernt"}


def _results(*scores):
    return {"metadata_content": SimpleNamespace(findings={"clo_scores": list(scores)}, gaps=[])}


@pytest.mark.parametrize("objective", [EN, DE])
def test_an_unclear_objective_is_not_strong_evidence(objective):
    verdict, answer, refs = _objective_taught(_results({**objective, "score": .78, "status": "needs_review", "evidence_chunk_ids": ["c1"]}),
                                              [objective], "x")
    assert verdict == "agrees" and "unclear" in answer and refs == []


def test_a_not_assessable_objective_does_not_stop_the_cross_check():
    ethics = {"code": "LO6", "text": "Act responsibly in a team"}
    assert _objective_taught(_results({**ethics, "score": None, "status": "not_assessable"}), [ethics], "x")[0] == "agrees"


def test_a_clearly_taught_objective_still_counts_next_to_an_unclear_one():
    verdict, answer, refs = _objective_taught(_results({**EN, "score": .95, "status": "needs_review"},
                                                       {**DE, "score": .8, "status": "pass", "evidence_chunk_ids": ["c2"]}), [EN, DE], "x")
    assert verdict == "disagrees" and "LZ5" in answer and refs == ["c2"]
