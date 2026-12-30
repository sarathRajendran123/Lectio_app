"""The reranker also drops taught material that is worded differently, so an empty search is no proof of absence."""
import pytest

from agents.base_agent import BaseAgent
from agents.metadata_content_agent import MetadataContentAlignmentAgent
from rag.chunking.chunk_models import RetrievedChunk

CASES = [('Explain how a neural network learns its weights.', 'Backpropagation passes the error back through the layers.'),
         ('Erklären, wie ein neuronales Netz seine Gewichte lernt.', 'Der Fehler wird durch die Schichten zurückgeführt.')]


def passage(ident, text, score):
    return RetrievedChunk(ident, text, score, 'artifact', 'slides', 'course', None, None, None, None)


class Rag:
    """The reranker keeps `kept`; without reranking the search returns `near`."""
    def __init__(self, kept=(), near=()):
        self.kept, self.near, self.calls = list(kept), list(near), []

    def retrieve(self, query, course_id, top_k, where, rerank):
        self.calls.append(rerank)
        return (self.kept if rerank else self.near)[:top_k]


def audited(rag, objective):
    agent = MetadataContentAlignmentAgent()
    agent._rag, agent.search_query = rag, None
    return agent, agent._audit_clo({'id': '1', 'code': 'LO5', 'text': objective}, 'course')


@pytest.mark.parametrize('objective,text', CASES)
def test_the_closest_passage_is_shown_and_the_result_is_unclear_not_zero(objective, text):
    agent, (score, gap, _) = audited(Rag(near=[passage('near', text, .55)]), objective)
    assert agent.unclear and 0 < score < .55 and agent.last_evidence == ['near']
    assert gap.gap_type == 'clo_not_covered' and gap.severity == 'warning'          # never critical on an unclear search
    assert 'Unclear, please check' in gap.description and '0.55' in gap.description


@pytest.mark.parametrize('objective,text', CASES)
def test_a_clear_match_is_judged_as_before_and_searched_once(objective, text):
    rag = Rag(kept=[passage('kept', text, .3)], near=[passage('near', text, .9)])
    agent, (_, gap, _) = audited(rag, objective)
    assert rag.calls == [True] and not agent.unclear and agent.last_evidence == ['kept']
    assert gap.severity == 'critical' and 'is below threshold' in gap.description


def test_nothing_at_all_is_still_reported_as_no_evidence():
    agent, (score, gap, _) = audited(Rag(), CASES[0][0])
    assert score == 0.0 and not agent.unclear and 'No supporting evidence found' in gap.description


def test_the_closest_passages_are_ordered_by_similarity():
    agent = MetadataContentAlignmentAgent()
    agent._rag = Rag(near=[passage('b', 'B', .4), passage('a', 'A', .6), passage('c', 'C', .2)])
    assert [c.chunk_id for c in BaseAgent._closest(agent, 'query', 'course', 2)] == ['a', 'b']
