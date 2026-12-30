"""The model review is shown every objective, so evidence for every objective has to be searched and supplied."""
import json

import pytest

from agents.live_review import _compute, _review_passages
from rag.chunking.chunk_models import RetrievedChunk

ENGLISH = ['Explain search algorithms.', 'Implement a nearest-neighbour classifier.', 'Build a decision tree.',
           'Evaluate a classifier.', 'Explain how a neural network learns.', 'Design a Q-learning agent.']
GERMAN = ['Suchverfahren erklären.', 'Einen Klassifikator implementieren.', 'Einen Entscheidungsbaum aufbauen.',
          'Präzision und Trefferquote bewerten.', 'Erklären, wie ein neuronales Netz lernt.', 'Einen Agenten für bestärkendes Lernen entwerfen.']


def passage(ident, kind='slides'):
    return RetrievedChunk(ident, f'Passage {ident}', .7, 'artifact', kind, 'course', 1, None, None, None)


class Agent:
    """Finds `hits` passages per search, except for the objectives in `unfound` in the teaching material.
    For those, `closest` passages come back when the search is asked for the nearest ones instead."""
    def __init__(self, hits=3, unfound=(), closest=0):
        self.hits, self.unfound, self.closest, self.human = hits, unfound, closest, ''

    def _retrieve(self, query, course_id, top_k, where):
        kinds = where['artifact_type']['$in']
        if query in self.unfound and 'slides' in kinds:
            return []
        return [passage(f'{query}|{kinds[0]}|{n}', kinds[0]) for n in range(self.hits)]

    def _closest(self, query, course_id, top_k, where):
        return [passage(f'{query}|closest|{n}') for n in range(self.closest)]

    def _parse_json(self, raw):
        return json.loads(raw)

    def _invoke(self, system, human, validate=None):
        self.human = human
        return json.dumps({'findings': [], 'limitations': 'None.'}), 1


def state(objectives):
    return {'course_id': 'course', 'course_metadata': {'title': 'Course'},
            'modules': [{'clos': [{'id': str(n), 'text': text} for n, text in enumerate(objectives)]}]}


@pytest.mark.parametrize('objectives', [ENGLISH, GERMAN])
def test_every_objective_gets_teaching_evidence_not_only_the_first_three(objectives):
    agent = Agent()
    _, sources, _ = _compute(agent, state(objectives), 'metadata_content')
    supplied = {c.chunk_id for c in sources.values()}
    for text in objectives:
        assert f'{text}|slides|0' in supplied and f'Passage {text}|slides|0' in agent.human
    assert 'The search found no passage' not in agent.human and 'left out for length' not in agent.human


@pytest.mark.parametrize('objectives', [ENGLISH, GERMAN])
def test_an_objective_without_a_match_is_named_as_a_search_miss(objectives):
    agent = Agent(unfound=(objectives[4],))
    _compute(agent, state(objectives), 'metadata_content')
    note = agent.human.split('The search found no passage', 1)[1]
    assert objectives[4] in note and 'slides' in note and 'never that the course lacks it' in note
    assert not any(text in note for text in objectives if text != objectives[4])


def test_passages_stay_within_the_limit_and_the_best_ones_come_first():
    groups = (['syllabus'], ['slides'])
    context, not_found, unclear, left_out = _review_passages(Agent(), 'course', groups, ENGLISH, 12)
    assert [c.chunk_id for c in context] == [f'{q}|{g[0]}|0' for q in ENGLISH for g in groups]
    assert not_found == [] and unclear == [] and left_out == []


def test_objectives_that_do_not_fit_are_named_so_nothing_is_reported_missing_for_them(monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, 'live_review_max_passages', 4)
    agent = Agent()
    _, sources, _ = _compute(agent, state(ENGLISH), 'metadata_content')
    assert len({c.chunk_id for c in sources.values()}) == 4
    note = agent.human.split('left out for length', 1)[1]
    assert all(text in note for text in ENGLISH[2:]) and not any(text in note for text in ENGLISH[:2])


def test_a_passage_found_by_several_objectives_is_supplied_once():
    class Same(Agent):
        def _retrieve(self, *args): return [passage('shared')]
    context, not_found, unclear, left_out = _review_passages(Same(), 'course', (['slides'],), ENGLISH, 30)
    assert [c.chunk_id for c in context] == ['shared'] and not_found == [] and unclear == [] and left_out == []


@pytest.mark.parametrize('objectives', [ENGLISH, GERMAN])
def test_an_objective_without_a_clear_match_gets_its_closest_passages_and_is_named_unclear(objectives):
    agent = Agent(unfound=(objectives[4],), closest=2)
    _, sources, _ = _compute(agent, state(objectives), 'metadata_content')
    assert f'{objectives[4]}|closest|0' in {c.chunk_id for c in sources.values()}
    assert 'The search found no passage' not in agent.human
    note = agent.human.split('no clear match', 1)[1]
    assert objectives[4] in note and 'never that the course lacks it' in note
    assert not any(text in note for text in objectives if text != objectives[4])


def test_an_unclear_objective_that_does_not_fit_is_only_named_as_left_out():
    agent = Agent(unfound=(ENGLISH[4],), closest=2)
    _, not_found, unclear, left_out = _review_passages(agent, 'course', (['slides'],), ENGLISH, 2)
    assert not_found == [] and unclear == [] and any(ENGLISH[4] in name for name in left_out)


@pytest.mark.parametrize('objectives', [ENGLISH, GERMAN])
def test_closest_passages_come_from_different_pages_before_a_second_one_from_the_same_page(objectives):
    class Pages(Agent):
        def _closest(self, query, course_id, top_k, where):
            return [RetrievedChunk(f'page{page}-{n}', f'Text {page} {n}', .6, 'artifact', 'slides', 'course', page, None, None, None)
                    for n, page in enumerate((1, 1, 2, 3))][:top_k]
    context, _, unclear, _ = _review_passages(Pages(unfound=(objectives[4],)), 'course', (['slides'],), [objectives[4]], 30)
    assert [c.page_number for c in context] == [1, 2, 3] and len(unclear) == 1
