"""Agents talk to each other: assignments and reports, a cross-check round, draft requests and revision requests.

The sample course has an objective (dynamic programming) that is neither taught nor answered by teaching material,
and two exam questions that are taught in other words. The cross-check must lower the second kind and confirm the first.
"""
import time
from types import SimpleNamespace

import pytest

from test_file_review import _course


def _audit(client, headers):
    course, ids = _course(client, headers)
    run = client.post(f'/api/v1/courses/{course}/run-audit', headers=headers).json()['run_id']
    for _ in range(600):
        if client.get('/api/v1/runs/' + run, headers=headers).json()['status'] not in ('running', 'pending'):
            break
        time.sleep(.1)
    return course, run


def test_an_audit_is_a_conversation_every_question_gets_an_answer_and_the_log_is_intact(client, headers):
    course, run = _audit(client, headers)
    conv = client.get(f'/api/v1/runs/{run}/conversation', headers=headers).json()
    assert conv['integrity']['valid']
    messages = conv['messages']
    kinds = {m['kind'] for m in messages}
    assert {'task_assignment', 'report', 'broadcast', 'question', 'answer', 'update'} <= kinds
    assert all(m['text'] for m in messages)
    reports = [m for m in messages if m['kind'] == 'report' and m['to'] == 'course_director']
    assert {m['from'] for m in reports} == {'metadata_content_agent', 'content_assessment_agent', 'metadata_assessment_agent', 'content_delivery_agent'}
    questions = {m['id'] for m in messages if m['kind'] == 'question'}
    answers = [m for m in messages if m['kind'] == 'answer']
    assert questions and questions == {a['reply_to'] for a in answers}
    assert all(a['verdict'] in ('agrees', 'disagrees') for a in answers)
    for q in [m for m in messages if m['kind'] == 'question']:
        assert q['from'] != q['to']                                   # a finding is checked by another agent
    final = [m for m in messages if m['to'] == 'lecturer']
    assert final and 'cross-checked' in final[0]['text']


def test_the_cross_check_lowers_findings_another_agent_can_disprove_and_keeps_the_rest(client, headers):
    course, run = _audit(client, headers)
    reports = {r['report_type']: client.get('/api/v1/reports/' + r['id'], headers=headers).json()
               for r in client.get(f'/api/v1/courses/{course}/reports', headers=headers).json() if r['run_id'] == run}
    weak = [g for g in reports['content_assessment']['gaps'] if g['gap_type'] == 'assessment_weak_support']
    binary = next(g for g in weak if 'binary search' in g['description'])
    dynamic = next(g for g in weak if 'subsequence' in g['description'])
    assert binary['peer_review']['verdict'] == 'disagrees' and binary['severity'] == 'info'
    assert binary['peer_review']['severity_before'] == 'warning' and binary['peer_review']['evidence_chunk_ids']
    assert dynamic['peer_review']['verdict'] == 'agrees' and dynamic['severity'] == 'warning'
    untaught = next(g for g in reports['metadata_content']['gaps'] if g['gap_type'] == 'clo_not_covered')
    assert untaught['peer_review']['by'] == 'content_assessment_agent' and untaught['peer_review']['verdict'] == 'agrees'


def test_draft_requests_come_from_the_agent_that_raised_the_finding_and_each_gets_a_reply(client, headers):
    course, run = _audit(client, headers)
    messages = client.get(f'/api/v1/runs/{run}/conversation', headers=headers).json()['messages']
    requests = [m for m in messages if m['kind'] == 'draft_request']
    replies = [m for m in messages if m['kind'] == 'draft_reply']
    assert requests and all(r['to'] == 'content_generation_agent' and r['from'].endswith('_agent') for r in requests)
    for r in requests:
        reply = next(x for x in replies if x['about']['gap_id'] == r['about']['gap_id'])
        assert reply['to'] == r['from']


def test_the_log_analysis_counts_only_assignments_as_delegation_and_summarises_the_conversation(client, headers):
    course, run = _audit(client, headers)
    analysis = client.get(f'/api/v1/runs/{run}/trace/analysis', headers=headers).json()
    assert analysis['delegation']['steps_without_assignment'] == [] and analysis['delegation']['assigned_more_than_once'] == {}
    talk = analysis['communication']
    assert talk['questions_without_answer'] == 0 and talk['draft_requests_without_reply'] == 0
    assert talk['cross_check_answers'].get('disagrees', 0) >= 2 and talk['by_kind']['question'] == sum(talk['cross_check_answers'].values())


def test_a_weak_draft_is_sent_back_with_the_reasons(monkeypatch):
    from services import agent_messages, stakeholder_gate
    sent = []
    monkeypatch.setattr(agent_messages, 'send', lambda *a, **k: sent.append((a, k)))
    monkeypatch.setattr(stakeholder_gate.settings, 'quality_max_retries', 1)
    drafts = iter([SimpleNamespace(content='Too short.', citations=[], model='m', tokens_used=1),
                   SimpleNamespace(content='Explain how binary search halves a sorted array and why it needs log n steps; '
                                   'use the 64-entry example from the slides.', citations=[{'chunk_id': 'c1', 'quote': 'x'}], model='m', tokens_used=1)])
    stakeholder_gate.produce(lambda extra, model: next(drafts), content_type='exercise', target='binary search', intent=None,
                             constraint_ids=[], rejected_fingerprints=set())
    (sender, recipient, kind, text), _ = sent[0]
    assert (sender, recipient, kind) == ('stakeholder_agent', 'content_generation_agent', 'revision_request')
    assert 'below the bar' in text and 'fix' in text


def test_the_cross_check_never_lowers_a_dismissed_finding_and_answers_every_question(monkeypatch):
    from agents.graph.state import AlignmentGap, AlignmentResult
    from services import peer_review
    sent = []
    monkeypatch.setattr(peer_review, 'send', lambda *a, **k: sent.append((a, k)) or f'msg{len(sent)}')
    gap = lambda kind, entity=None, **kw: AlignmentGap('g-' + kind, kind, 'warning', kw.get('desc', 'x'), 'clo', entity, .2, 'r', [], **{k: v for k, v in kw.items() if k != 'desc'})
    taught = AlignmentResult('metadata_content_agent', 'metadata_content', .8, 'pass', [],
                             {'clo_scores': [{'code': 'LO1', 'text': 'Explain binary search on sorted arrays', 'score': .9, 'evidence_chunk_ids': ['c9']}]})
    tested = AlignmentResult('content_assessment_agent', 'content_assessment', .4, 'fail',
                             [gap('assessment_weak_support', detail={'question': 'Explain binary search on a sorted array of 64 entries.'})])
    assessed = AlignmentResult('metadata_assessment_agent', 'metadata_assessment', .5, 'warning', [gap('clo_not_assessed', 'o1', dismissed_by='rule-1')])
    state = {'run_id': 'r', 'course_id': 'c', 'modules': [{'clos': [{'id': 'o1', 'code': 'LO1', 'text': 'Explain binary search on sorted arrays'}]}],
             'assessments': [], 'alignment_results': {'metadata_content': taught, 'content_assessment': tested, 'metadata_assessment': assessed}}
    summary = peer_review.cross_check(state)
    assert summary == {'checked': 1, 'agrees': 0, 'disagrees': 1, 'lowered': 1}
    assert tested.gaps[0].severity == 'info' and tested.gaps[0].detail['peer_review']['evidence_chunk_ids'] == ['c9']
    assert assessed.gaps[0].severity == 'warning' and 'peer_review' not in assessed.gaps[0].detail   # the lecturer's dismissal stands
    kinds = [a[2] for a, _ in sent]
    assert kinds.count('question') == kinds.count('answer') == 1


def _taught_by(*scores):
    from services.peer_review import _objective_taught
    results = {'metadata_content': SimpleNamespace(findings={'clo_scores': list(scores)})}
    return _objective_taught(results, [{'code': c['code'], 'text': c['code']} for c in scores], 'subject')


def test_closest_passages_of_an_unclear_objective_are_no_evidence_against_a_finding():
    unclear = {'code': 'LO5', 'score': .78, 'unclear': True, 'status': 'needs_review', 'evidence_chunk_ids': ['near']}
    assert _taught_by(unclear)[0] == 'agrees' and _taught_by(unclear)[2] == []
    clear = {'code': 'LO4', 'score': .76, 'unclear': False, 'status': 'pass', 'evidence_chunk_ids': ['real']}
    assert _taught_by(unclear, clear)[0] == 'disagrees' and _taught_by(unclear, clear)[2] == ['real']


def test_a_competence_objective_without_a_score_does_not_stop_the_cross_check():
    ethics = {'code': 'LO6', 'score': None, 'status': 'not_assessable', 'evidence_chunk_ids': []}
    weak = {'code': 'LO7', 'score': .3, 'status': 'fail', 'evidence_chunk_ids': []}
    assert _taught_by(ethics)[0] == 'agrees'
    assert _taught_by(ethics, weak)[0] == _taught_by(weak, ethics)[0] == 'agrees'


@pytest.mark.parametrize('objective,question,passages', [
    ('Design a reinforcement learning agent with Q-learning', 'Design a reinforcement learning agent that uses Q-learning to leave a maze.', []),
    ('Einen Agenten für bestärkendes Lernen mit Q-Learning entwerfen', 'Entwerfen Sie einen Agenten für bestärkendes Lernen mit Q-Learning.', []),
    ('Design a reinforcement learning agent with Q-learning', 'Design a reinforcement learning agent that uses Q-learning to leave a maze.', [.9])])
def test_a_question_without_any_teaching_passage_is_no_evidence_that_its_objective_is_taught(monkeypatch, objective, question, passages):
    """Seen in the live runs of 2026-12-30: Q-learning is examined but never taught, and the finding was lowered with a false answer."""
    from agents.content_assessment_agent import ContentAssessmentAlignmentAgent
    from agents.graph.state import AlignmentGap, AlignmentResult
    from services import peer_review
    monkeypatch.setattr(peer_review, 'send', lambda *a, **k: 'm')
    agent = ContentAssessmentAlignmentAgent()
    monkeypatch.setattr(agent, '_retrieve', lambda *a, **k: [SimpleNamespace(chunk_id='s', score=p, text='Q-learning') for p in passages])
    exam = {'id': 'a', 'title': 'exam.pdf · source 1', 'questions': [{'text': question}]}
    gaps = agent._audit_assessment(exam, 'c')[1]
    untaught = AlignmentGap('g', 'clo_not_covered', 'warning', 'x', 'clo', 'o8', .1, 'r', [])
    state = {'run_id': 'r', 'course_id': 'c', 'modules': [{'clos': [{'id': 'o8', 'code': 'LO8', 'text': objective}]}], 'assessments': [exam],
             'alignment_results': {'metadata_content': AlignmentResult('metadata_content_agent', 'metadata_content', .4, 'fail', [untaught], {}),
                                   'content_assessment': AlignmentResult('content_assessment_agent', 'content_assessment', 0., 'fail', gaps)}}
    summary = peer_review.cross_check(state)
    assert summary['disagrees'] == (1 if passages else 0) and untaught.severity == ('info' if passages else 'warning')
    if not passages:
        assert [g.gap_type for g in gaps] == ['assessment_no_content'] and question[:60] in gaps[0].description
