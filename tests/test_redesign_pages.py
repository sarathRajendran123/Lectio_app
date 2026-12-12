"""The plainer page set: findings shared across checks, the what-if projection and the objectives table."""
import time
import uuid
from types import SimpleNamespace as NS

from agents.quality_broker import shared_subjects
from test_multilingual_model import _upload
from test_report_reasons import _frontend_functions


def _gap(dimension, description, entity=None, gap_type='topic_not_assessed'):
    return NS(gap_id=f'{dimension}-{uuid.uuid4().hex[:4]}', gap_type=gap_type, severity='warning', affected_entity_id=entity, description=description)


def test_findings_about_the_same_topic_from_two_checks_are_put_side_by_side():
    results = {'content_assessment': NS(gaps=[_gap('ca', "Topic 'Hash Tables' has lecture content but no assessment questions.")]),
               'content_delivery': NS(gaps=[_gap('cd', "Topic 'hash tables' was planned but not found in the transcript.", gap_type='topic_not_delivered')]),
               'metadata_content': NS(gaps=[_gap('mc', "Topic 'Graphs' is taught but no objective covers it.")])}
    shared = shared_subjects(results)
    assert len(shared) == 1
    assert shared[0]['checks'] == ['content_assessment', 'content_delivery'] and shared[0]['subject_kind'] == 'topic'


def test_german_thema_and_course_item_ids_are_matched_across_checks():
    item = uuid.uuid4()
    results = {'content_assessment': NS(gaps=[_gap('ca', "Thema 'Binäre Suche' wird gelehrt, aber nicht geprüft."), _gap('ca', 'x', entity=item)]),
               'metadata_assessment': NS(gaps=[_gap('ma', "Thema 'binäre suche' hat keine Prüfungsfrage."), _gap('ma', 'y', entity=item)])}
    kinds = sorted(s['subject_kind'] for s in shared_subjects(results))
    assert kinds == ['course_item', 'topic']


def test_a_finding_reported_by_one_check_only_is_not_called_shared():
    results = {'content_assessment': NS(gaps=[_gap('ca', "Topic 'Heaps' has lecture content but no assessment questions.")]),
               'content_delivery': NS(gaps=[])}
    assert shared_subjects(results) == []


def test_objectives_table_says_how_each_objective_was_found_and_what_the_check_said():
    ns = _frontend_functions('views/_course_structure.py', 'HOW_FOUND', 'objective_rows')
    structure = {'modules': [{'title': 'Week 1', 'objectives': [
        {'code': 'EXT-1', 'text': 'Explain binary search', 'bloom_level': 'understand', 'source_document_id': 'f1'},
        {'code': 'DER-2', 'text': 'Analyse hashing', 'bloom_level': None, 'source_document_id': None},
        {'code': None, 'text': 'Eigenes Lernziel', 'bloom_level': 'apply'}]}]}
    matrix = {'rows': [{'outcome': 'EXT-1', 'content': 'covered', 'content_score': .8, 'assessment': 'assessed'}]}
    rows = ns['objective_rows'](structure, matrix, {'f1': 'syllabus.pdf'})
    assert [r['How it was found'] for r in rows] == ['Read from your file', 'Written by AI (no objectives were stated)', 'Added by you or from an approved draft']
    assert rows[0]['Source file'] == 'syllabus.pdf' and rows[0]['Taught?'] == 'covered (80%)' and rows[0]['Tested?'] == 'assessed'
    assert rows[1]['Taught?'] == 'No check yet' and rows[1]['Thinking level'] == 'not set' and rows[2]['Objective'] == 'Eigenes Lernziel'


def _course_with_pending_draft(client, headers, code):
    course = client.post('/api/v1/courses', headers=headers, json={'code': code, 'title': 'Algorithms'}).json()['id']
    base = f'/api/v1/courses/{course}'
    for name, kind, mime in [('syllabus.md', 'syllabus', 'text/markdown'), ('lecture_slides.txt', 'slides', 'text/plain'), ('exam.txt', 'exam', 'text/plain')]:
        _upload(client, headers, base, 'en_algorithms', name, kind, mime)
    run = client.post(base + '/run-audit', headers=headers).json()['run_id']
    for _ in range(300):
        if client.get('/api/v1/runs/' + run, headers=headers).json()['status'] != 'running':
            break
        time.sleep(.1)
    pending = [i for i in client.get('/api/v1/approvals?status=pending', headers=headers).json() if i['course_id'] == course]
    return base, pending


def test_what_if_projection_counts_a_pending_draft_only_for_its_own_course(client, headers):
    base, pending = _course_with_pending_draft(client, headers, f'WHATIF-{uuid.uuid4().hex[:6]}')
    other = client.post('/api/v1/courses', headers=headers, json={'code': f'WHATIF-O-{uuid.uuid4().hex[:6]}', 'title': 'Other'}).json()['id']
    assert pending, 'audit should have drafted fixes for the gaps'
    draft = pending[0]['id']
    plain = client.get(base + '/projection', headers=headers).json()
    assert plain['approved_drafts'] == 0 and plain['included_drafts'] == []
    what_if = client.get(base + '/projection', headers=headers, params={'include': draft}).json()
    assert what_if['included_drafts'] == [draft] and what_if['approved_drafts'] == 1
    elsewhere = client.get(f'/api/v1/courses/{other}/projection', headers=headers, params={'include': draft}).json()
    assert elsewhere['included_drafts'] == [] and elsewhere['approved_drafts'] == 0
    assert client.get(base + '/projection', headers=headers, params={'include': 'not-an-id'}).status_code == 422
    assert any(i["id"] == draft for i in client.get('/api/v1/approvals?status=pending', headers=headers).json())
