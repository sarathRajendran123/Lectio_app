import json

import pytest

from agents.live_review import DIMENSIONS, _compute
from config import settings
from rag.chunking.chunk_models import RetrievedChunk


class Agent:
    """Search stand-in: each objective has its own three passages per document group, except the (objective, group) pairs in `missing`."""

    pages = [5] * 10

    def __init__(self, missing=(), closest=()):
        self.missing, self.closest, self.human = missing, closest, None

    def _retrieve(self, query, course_id, top_k, where):
        kind = where['artifact_type']['$in'][0]
        if (query, kind) in self.missing:
            return []
        return [RetrievedChunk(f'{query}-{kind}-{n}', f'Passage {n} on {query} from {kind}.', .7, 'artifact', kind, course_id, 1, None, None, None)
                for n in range(top_k)]

    def _closest(self, query, course_id, top_k, where):
        kind = where['artifact_type']['$in'][0]
        return [RetrievedChunk(f'closest-{query}-{kind}-{n}', f'Weights change during training, part {n}.', .55, 'artifact', kind, course_id, self.pages[n], None, None, None)
                for n in range(top_k)] if (query, kind) in self.closest else []

    def _parse_json(self, raw):
        return json.loads(raw)

    def _invoke(self, system, human, validate):
        self.human = human
        raw = json.dumps({'findings': [], 'limitations': 'None.'})
        validate(raw)
        return raw, 10


def state(texts):
    return {'modules': [{'clos': [{'text': t} for t in texts]}], 'course_id': 'course', 'course_metadata': {'title': 'Course'}}


@pytest.mark.parametrize('dimension', sorted(DIMENSIONS))
def test_every_objective_has_its_best_passage_from_both_document_groups(dimension):
    texts = [f'Lernziel {n}: Verfahren {n} erklären' for n in range(1, 9)]
    agent = Agent()
    _, sources, _ = _compute(agent, state(texts), dimension)
    for text in texts:
        for group in DIMENSIONS[dimension]:
            assert f'{text}-{group[0]}-0' in sources
    assert 'left out for length' not in agent.human and 'found no passage' not in agent.human


def test_passages_stay_within_the_limit(monkeypatch):
    monkeypatch.setattr(settings, 'live_review_max_passages', 10)
    agent = Agent()
    _compute(agent, state([f'LO{n}: topic {n}' for n in range(1, 9)]), 'metadata_content')
    assert agent.human.count('source_id=') == 10


def test_objectives_that_do_not_fit_are_named_so_they_are_not_called_missing(monkeypatch):
    monkeypatch.setattr(settings, 'live_review_max_passages', 4)
    agent = Agent()
    _compute(agent, state(['LO1: search', 'LO2: trees', 'LO3: ethics']), 'metadata_content')
    note = agent.human.split('left out for length')[1]
    assert 'LO3: ethics (searched in: syllabus' in note and 'LO3: ethics (searched in: slides' in note and 'LO1' not in note


def test_an_objective_found_only_in_the_syllabus_is_described_as_a_possible_search_miss_in_the_slides():
    agent = Agent(missing=(('LO2: neural networks', 'slides'),))
    _compute(agent, state(['LO1: search', 'LO2: neural networks']), 'metadata_content')
    note = agent.human.split('The search found no passage')[1]
    assert 'can be a search miss' in note and 'LO2: neural networks (searched in: slides' in note
    assert 'searched in: syllabus' not in note and 'LO1' not in note


def test_an_objective_without_a_clear_match_gets_its_closest_passages_and_is_named():
    unmatched = (('LZ2: neuronale Netze', 'slides'),)
    agent = Agent(missing=unmatched, closest=unmatched)
    _, sources, _ = _compute(agent, state(['LZ1: Suche', 'LZ2: neuronale Netze']), 'metadata_content')
    assert 'closest-LZ2: neuronale Netze-slides-0' in sources and 'found no passage' not in agent.human
    note = agent.human.split('no clear match')[1]
    assert 'LZ2: neuronale Netze (searched in: slides' in note and 'searched in: syllabus' not in note and 'LZ1' not in note


def test_all_closest_passages_of_an_unclear_objective_come_before_second_best_ones(monkeypatch):
    monkeypatch.setattr(settings, 'live_review_max_passages', 8)
    unmatched = (('LO3: neural networks', 'slides'),)
    _, sources, _ = _compute(Agent(missing=unmatched, closest=unmatched), state(['LO1: search', 'LO2: trees', 'LO3: neural networks']), 'metadata_content')
    assert {f'closest-LO3: neural networks-slides-{n}' for n in range(3)} <= set(sources)
    assert all(f'{o}-{kind}-0' in sources for o in ('LO1: search', 'LO2: trees') for kind in ('syllabus', 'slides'))
    assert 'LO1: search-slides-1' not in sources


def test_closest_passages_come_from_different_pages_first():
    unmatched = (('LZ5: neuronale Netze', 'slides'),)
    agent = Agent(missing=unmatched, closest=unmatched)
    agent.pages = [1, 1, 1, 1, 5, 1, 1, 7, 1, 1]
    _, sources, _ = _compute(agent, state(['LZ5: neuronale Netze']), 'metadata_content')
    assert {k for k in sources if k.startswith('closest')} == {f'closest-LZ5: neuronale Netze-slides-{n}' for n in (0, 4, 7)}


def test_a_course_without_objectives_is_still_searched_by_its_title():
    agent = Agent()
    _, sources, _ = _compute(agent, state([]), 'metadata_content')
    assert any(key.startswith('Course-') for key in sources)
