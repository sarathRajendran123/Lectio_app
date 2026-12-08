"""Paperclip adapter behaviour found when it first ran against a real Paperclip (2026.1117.0, 2026-11-20).

The contract tests in test_completion.py were written against the documentation; these cover what the
real server did differently: no PAPERCLIP_TASK_ID for process agents, a refused move to in_review without
a review path, and a second wake when a run leaves no comment. No network: every server is a MockTransport.
"""
import json

import httpx
import pytest

from scripts import paperclip_process as pp
from scripts import paperclip_setup as ps


def governance(handler):
    return pp.PaperclipGovernance('https://paperclip.example', 'agent-token', 'run-1', 'issue-1', httpx.MockTransport(handler))


def test_a_finished_audit_gets_a_human_only_confirmation_before_the_task_moves_to_review():
    calls = []
    def handle(request):
        calls.append((request.method, request.url.path, json.loads(request.content) if request.content else None))
        return httpx.Response(201 if request.method == 'POST' else 200, json={'id': 'x'})
    g = governance(handle)
    g.handoff({'run_id': 'lectio-7', 'status': 'completed'}, ['| content_assessment | fail | 38% | 4 |'])
    (m1, p1, card), (m2, p2, patch) = calls
    assert (m1, p1) == ('POST', '/api/issues/issue-1/interactions') and (m2, p2) == ('PATCH', '/api/issues/issue-1')
    assert card['kind'] == 'request_confirmation' and card['resolverPolicy'] == 'human_only'
    assert card['idempotencyKey'] == 'lectio-review:issue-1:lectio-7'
    assert 'approved nothing' in card['payload']['prompt'] and '38%' in card['payload']['detailsMarkdown']
    assert patch['status'] == 'in_review' and '| content_assessment | fail | 38% | 4 |' in patch['comment']


def test_a_failed_audit_is_handed_over_as_blocked_without_a_review_card():
    calls = []
    def handle(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={})
    governance(handle).handoff({'run_id': 'lectio-8', 'status': 'failed'})
    assert calls == ['/api/issues/issue-1']


def test_the_task_is_read_from_the_run_record_when_paperclip_injects_no_task_id():
    def handle(request):
        assert request.url.path == '/api/heartbeat-runs/run-9' and request.headers['authorization'] == 'Bearer agent-token'
        return httpx.Response(200, json={'id': 'run-9', 'issueId': None, 'contextSnapshot': {'issueId': 'issue-42'}})
    assert pp.PaperclipGovernance.task_of_run('https://paperclip.example', 'agent-token', 'run-9', httpx.MockTransport(handle)) == 'issue-42'


def test_checkout_accepts_a_task_paperclip_already_marked_in_progress():
    def handle(request):
        if request.url.path == '/api/agents/me': return httpx.Response(200, json={'id': 'agent-1'})
        assert 'in_progress' in json.loads(request.content)['expectedStatuses']
        return httpx.Response(200, json={'status': 'in_progress'})
    governance(handle).checkout()


def test_without_a_task_the_adapter_starts_no_audit(monkeypatch, capsys):
    for key, value in {'LECTIO_COURSE_ID': 'c', 'PAPERCLIP_API_URL': 'https://p', 'PAPERCLIP_API_KEY': 'k', 'PAPERCLIP_RUN_ID': 'r'}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('PAPERCLIP_TASK_ID', raising=False)
    monkeypatch.setattr(pp.PaperclipGovernance, 'task_of_run', staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(pp, 'LectioSession', lambda *a, **k: pytest.fail('no Lectio call may happen without a task'))
    assert pp.main() == 0 and 'no audit started' in capsys.readouterr().out


class FakeLectio:
    def __init__(self, statuses): self.statuses, self.calls = list(statuses), []
    def call(self, method, path, **kwargs):
        self.calls.append((method, path))
        if path.endswith('/run-audit'): return {'run_id': 'run-1'}
        if path.endswith('/reports'): return [{'run_id': 'run-1', 'report_type': 'metadata_content', 'status': 'pass', 'overall_score': .77, 'gap_count': 0, 'has_statistics': True},
                                              {'run_id': 'other', 'report_type': 'metadata_content', 'status': 'fail', 'overall_score': .1, 'gap_count': 9, 'has_statistics': True},
                                              {'run_id': 'run-1', 'report_type': 'content_delivery', 'status': 'needs_review', 'overall_score': 0, 'gap_count': 0, 'has_statistics': False}]
        if path.startswith('/api/v1/runs/') and method == 'GET': return {'run_id': 'run-1', 'status': self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]}
        return {}


class FakeGovernance:
    def __init__(self): self.handoffs = []
    def handoff(self, result, summary_lines=()): self.handoffs.append((result['status'], list(summary_lines)))


def test_a_paused_audit_is_waited_for_and_only_then_handed_over_with_this_runs_scores():
    lectio, gov = FakeLectio(['running', 'paused', 'paused', 'completed']), FakeGovernance()
    result = pp.run_audit(lectio, 'course-1', budget=60, governance=gov, sleep=lambda s: None)
    assert result['status'] == 'completed' and len(gov.handoffs) == 1
    status, rows = gov.handoffs[0]
    assert status == 'completed' and rows == ['| metadata_content | pass | 77% | 0 |', '| content_delivery | needs_review | not assessable | 0 |']


def test_an_audit_over_the_budget_is_cancelled_and_handed_over_as_cancelled():
    ticks = iter([0, 10, 70])                                  # start, one poll inside the budget, then past it
    lectio, gov = FakeLectio(['running']), FakeGovernance()
    with pytest.raises(RuntimeError, match='budget of 60 s'):
        pp.run_audit(lectio, 'course-1', budget=60, governance=gov, clock=lambda: next(ticks), sleep=lambda s: None)
    assert ('POST', '/api/v1/runs/run-1/cancel') in lectio.calls and [h[0] for h in gov.handoffs] == ['cancelled']


def test_an_expired_lectio_session_is_renewed_with_the_refresh_token_and_the_call_repeated():
    seen = []
    def handle(request):
        seen.append((request.url.path, request.headers.get('authorization')))
        if request.url.path == '/api/v1/auth/login': return httpx.Response(200, json={'access_token': 'a1', 'refresh_token': 'r1'})
        if request.url.path == '/api/v1/auth/refresh':
            assert json.loads(request.content) == {'refresh_token': 'r1'}
            return httpx.Response(200, json={'access_token': 'a2', 'refresh_token': 'r2'})
        return httpx.Response(401 if request.headers['authorization'] == 'Bearer a1' else 200, json={'status': 'running'})
    session = pp.LectioSession('http://lectio', 'director@example.org', 'pw', transport=httpx.MockTransport(handle))
    assert session.call('GET', '/api/v1/runs/x') == {'status': 'running'}
    assert [p for p, _ in seen] == ['/api/v1/auth/login', '/api/v1/runs/x', '/api/v1/auth/refresh', '/api/v1/runs/x'] and seen[-1][1] == 'Bearer a2'


def test_a_fixed_token_that_expires_is_not_retried_forever():
    def handle(request): return httpx.Response(401, json={'detail': 'expired'})
    session = pp.LectioSession('http://lectio', token='fixed', transport=httpx.MockTransport(handle))
    with pytest.raises(httpx.HTTPStatusError): session.call('GET', '/api/v1/runs/x')


def test_the_setup_keeps_the_password_in_a_secret_and_gives_paperclip_more_time_than_the_audit():
    class Args: python, lectio_url, email, budget_seconds = '/venv/bin/python', 'http://127.0.0.1:8000', 'director@example.org', 3600
    config = ps.adapter_config(Args, 'course-1', 'secret-1')
    assert config['env']['LECTIO_PASSWORD'] == {'type': 'secret_ref', 'secretId': 'secret-1', 'version': 'latest'}
    assert 'pw' not in json.dumps(config) and config['timeoutSec'] > 3600
    assert config['env']['LECTIO_RUN_BUDGET_SECONDS']['value'] == '3600' and config['args'][0].endswith('paperclip_process.py')
