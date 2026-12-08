"""Reviewing one file on its own (POST /courses/{id}/artifacts/{id}/review), in test mode and with a stand-in model."""
import json
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

DATA = Path(__file__).resolve().parents[1] / 'datasets' / 'en_algorithms'
PLAN = ("# CS-REVIEW Algorithms\n\n## Learning outcomes\n"
        "Students will be able to explain the running time of binary search on a sorted array.\n"
        "Students will be able to understand hash tables.\n"
        "Students will be able to implement a dynamic programming solution for the longest common subsequence.\n\n"
        "## Weekly schedule\nWeek 1: Binary search\nWeek 2: Hash tables\nWeek 3: Dynamic programming\n")


def _course(client, headers):
    course = client.post('/api/v1/courses', headers=headers, json={'code': f'FR-{uuid.uuid4().hex[:6]}', 'title': 'Algorithms review'}).json()['id']
    ids = {}
    for name, kind, body, mime in (('syllabus.md', 'syllabus', PLAN.encode(), 'text/markdown'),
                                   ('slides.txt', 'slides', (DATA / 'lecture_slides.txt').read_bytes(), 'text/plain'),
                                   ('exam.txt', 'exam', (DATA / 'exam.txt').read_bytes(), 'text/plain')):
        r = client.post(f'/api/v1/courses/{course}/artifacts', headers=headers, data={'artifact_type': kind}, files={'file': (name, body, mime)})
        assert r.status_code == 201, r.text
        ids[kind] = r.json()['id']
    for aid in ids.values():
        for _ in range(200):
            if client.get(f'/api/v1/courses/{course}/artifacts/{aid}/status', headers=headers).json()['processing_status'] in ('done', 'error'):
                break
            time.sleep(.05)
    client.post(f'/api/v1/courses/{course}/extract-model', headers=headers)
    return course, ids


def _review(client, headers, course, aid):
    r = client.post(f'/api/v1/courses/{course}/artifacts/{aid}/review', headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_planning_file_review_names_vague_untaught_and_untested_objectives_and_says_why(client, headers):
    course, ids = _course(client, headers)
    review = _review(client, headers, course, ids['syllabus'])
    kinds = {i['kind'] for i in review['issues']}
    assert review['role'] == 'plan' and review['stats']['objectives_in_course'] == 3
    assert 'objective_vague' in kinds                              # "understand hash tables"
    assert 'objective_not_taught' in kinds                         # dynamic programming is not in the slides
    for issue in review['issues']:
        assert issue['why'] and issue['suggestion'] and issue['severity'] in ('critical', 'warning', 'info')
        assert issue['needs_new_content'] == (issue['content_type'] is not None)
    untaught = next(i for i in review['issues'] if i['kind'] == 'objective_not_taught')
    assert untaught['content_type'] == 'slide_outline' and len(untaught['objective_ids']) == 1
    assert review['model_review']['ran'] is False and 'Test mode' in review['model_review']['reason']


def test_a_slide_file_review_lists_the_objectives_it_teaches(client, headers):
    course, ids = _course(client, headers)
    review = _review(client, headers, course, ids['slides'])
    taught = ' '.join(o['text'] for o in review['covered_objectives'])
    assert review['role'] == 'teaching' and 'binary search' in taught and 'dynamic programming' not in taught
    assert all(o['chunk_id'] for o in review['covered_objectives'])
    outside = [i['title'] for i in review['issues'] if i['kind'] == 'section_without_objective']
    assert any('Graph traversal' in t for t in outside) and not any('Binary search' in t for t in outside)


def test_an_exam_review_finds_a_question_no_teaching_material_supports_and_cites_it(client, headers):
    course, ids = _course(client, headers)
    review = _review(client, headers, course, ids['exam'])
    assert review['role'] == 'assessment' and review['stats']['questions'] >= 3
    unsupported = [i for i in review['issues'] if i['kind'] == 'question_not_taught']
    assert any('subsequence' in i['why'] for i in unsupported)
    for issue in unsupported:
        for ref in issue['evidence']:
            assert ref in review['sources'] and review['sources'][ref]['text']


def test_the_latest_review_of_each_file_is_kept_and_listed(client, headers):
    course, ids = _course(client, headers)
    first = _review(client, headers, course, ids['slides'])
    second = _review(client, headers, course, ids['slides'])
    listed = client.get(f'/api/v1/courses/{course}/file-reviews', headers=headers).json()
    assert listed[ids['slides']]['review_id'] == second['review_id'] != first['review_id']
    assert listed[ids['slides']]['reviewed_at'] and ids['exam'] not in listed


def test_a_file_from_another_course_is_not_found(client, headers):
    course, ids = _course(client, headers)
    other, _ = _course(client, headers)
    r = client.post(f"/api/v1/courses/{other}/artifacts/{ids['slides']}/review", headers=headers)
    assert r.status_code == 404


def test_the_model_review_drops_an_issue_that_cites_a_passage_it_was_not_given(monkeypatch):
    from services import file_review
    from agents.base_agent import BaseAgent
    answer = {'summary': 'The slides explain search and hashing but give students nothing to practise.', 'strengths': ['clear examples'],
              'issues': [{'title': 'No worked hashing example', 'why': 'Collision handling is described but never shown step by step.',
                          'suggestion': 'Add a worked example.', 'severity': 'warning', 'content_type': 'exercise', 'evidence_ids': ['S1'],
                          'objective_codes': ['LO2']},
                         {'title': 'Invented source', 'why': 'This cites a passage the model never saw.', 'suggestion': 'None.',
                          'severity': 'info', 'content_type': None, 'evidence_ids': ['S9'], 'objective_codes': []}],
              'limitations': 'Only two passages were seen.'}
    monkeypatch.setattr(BaseAgent, '_invoke', lambda self, system, human, validate=None: (validate(json.dumps(answer)) or json.dumps(answer), 42))
    monkeypatch.setattr(BaseAgent, '_get_llm', lambda self: SimpleNamespace(model='stand-in-model'))
    passages = [SimpleNamespace(chunk_id='c1', text='Hash tables map keys to slots; collisions are resolved by chaining or probing.', page_number=None,
                                slide_number=4, artifact_id='a1', artifact_type='slides', section_title=None, metadata={}),
                SimpleNamespace(chunk_id='c2', text='Binary search halves a sorted array in every step, so it needs logarithmic time.', page_number=None,
                                slide_number=3, artifact_id='a1', artifact_type='slides', section_title=None, metadata={})]
    context = {'modules': [{'clos': [{'id': 'o2', 'code': 'LO2', 'text': 'Students can compare collision strategies.', 'bloom_level': 'analyse'}]}]}
    model, outcome = file_review._model_review({'filename': 'slides.txt', 'artifact_type': 'slides'}, 'teaching', context, [], [], passages)
    assert outcome['ran'] and outcome['dropped_for_invalid_citation'] == 1 and outcome['tokens'] == 42
    assert [i['title'] for i in model['issues']] == ['No worked hashing example']
    kept = model['issues'][0]
    assert kept['source'] == 'model' and kept['objective_ids'] == ['o2'] and kept['content_type'] == 'exercise'
    assert kept['evidence'] in (['c1'], ['c2'])


def test_a_failing_model_review_leaves_the_rule_results_standing(monkeypatch):
    from services import file_review
    from agents.base_agent import BaseAgent
    def broken(self, system, human, validate=None):
        raise RuntimeError('provider down')
    monkeypatch.setattr(BaseAgent, '_invoke', broken)
    passages = [SimpleNamespace(chunk_id='c1', text='Binary search halves a sorted array in every step and needs logarithmic time.',
                                page_number=1, slide_number=None, artifact_id='a1', artifact_type='slides', section_title=None, metadata={})]
    model, outcome = file_review._model_review({'filename': 'x.txt', 'artifact_type': 'slides'}, 'teaching', {'modules': []}, [], [], passages)
    assert model is None and outcome['ran'] is False and 'rule checks still apply' in outcome['error']
