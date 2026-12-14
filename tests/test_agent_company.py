"""Lectio as the agent company of the project description: the organisation, and what each member did in one audit,
counted from the audit's own log."""
import uuid

from test_agent_communication import _audit
from test_report_reasons import _frontend_functions

CHECKERS = ('metadata_content_agent', 'content_assessment_agent', 'metadata_assessment_agent', 'content_delivery_agent')


def test_the_company_of_an_audit_matches_the_description_and_its_log(client, headers):
    course, run = _audit(client, headers)
    data = client.get(f'/api/v1/runs/{run}/company', headers=headers).json()
    assert data['integrity']['valid']
    assert [u['name'] for u in data['units']] == ['Lecturer', 'Stakeholder Management', 'Course Director',
                                                 'Division 1 · Alignment Auditing', 'Division 2 · Content Creation', 'Agent Pool']
    members = {m['agent']: m for m in data['members']}
    for agent in CHECKERS:                                  # Division 1: every check got its task and reported back
        assert members[agent]['unit'] == 'division1'
        assert members[agent]['tasks_received'] >= 1 and members[agent]['messages_sent'] >= 1
    director = members['course_director']
    assert director['messages_sent'] >= len(CHECKERS)      # the Director hands out the tasks
    assert members['content_generation_agent']['unit'] == 'division2'
    assert members['content_generation_agent']['tasks_received'] >= 1   # draft requests from the checkers

    # Every count comes from the log: findings and drafts agree with the audit's own records.
    reports = [r for r in client.get(f'/api/v1/courses/{course}/reports', headers=headers).json() if r['run_id'] == run]
    gaps = sum(len(client.get('/api/v1/reports/' + r['id'], headers=headers).json()['gaps']) for r in reports)
    assert sum(members[a]['findings'] for a in CHECKERS) == gaps
    drafts = client.get(f'/api/v1/approvals?course_id={course}', headers=headers).json()
    assert members['content_generation_agent']['drafts'] == len(drafts)
    assert data['totals']['tasks_handed_out'] >= len(CHECKERS) and data['totals']['messages_between_agents'] > 0
    assert members['file_review_agent']['status'].startswith('works outside audits')
    for m in data['members']:
        assert m['limit']                                   # every member has the limit it works under
    assert 'cluster_division1' in data['org_chart_dot'] and 'cluster_division2' in data['org_chart_dot']


def test_messages_name_the_division_of_their_sender(client, headers):
    course, run = _audit(client, headers)
    messages = client.get(f'/api/v1/runs/{run}/conversation', headers=headers).json()['messages']
    reports = [m for m in messages if m['kind'] == 'report' and m['to'] == 'course_director']
    assert reports and all(m['from_unit'] == 'Division 1 · Alignment Auditing' for m in reports)
    assert {m['from_unit'] for m in messages if m['from'] == 'course_director'} == {'Course Director'}


def test_another_lecturer_cannot_see_the_company_of_my_audit(client, headers):
    course, run = _audit(client, headers)
    email = f'other-{uuid.uuid4().hex[:8]}@example.org'
    client.post('/api/v1/admin/users', headers=headers, json={'email': email, 'full_name': 'Other', 'password': 'Other-pass-2026', 'role': 'lecturer'})
    token = client.post('/api/v1/auth/login', json={'email': email, 'password': 'Other-pass-2026'}).json()['access_token']
    assert client.get(f'/api/v1/runs/{run}/company', headers={'Authorization': 'Bearer ' + token}).status_code in (403, 404)


def test_the_activity_table_leaves_out_columns_that_are_empty_for_the_whole_division():
    ns = _frontend_functions('views/_alignment_reports.py', 'COMPANY_COLUMNS', 'company_rows')
    members = [{'unit': 'division1', 'role': 'A', 'status': 'done', 'limit': 'x', 'tasks_received': 1, 'findings': 0, 'tokens': 0},
               {'unit': 'division1', 'role': 'B', 'status': 'done', 'limit': 'x', 'tasks_received': 2, 'findings': 3, 'tokens': 0},
               {'unit': 'division2', 'role': 'C', 'status': 'done', 'limit': 'y', 'drafts': 4}]
    rows = ns['company_rows'](members, 'division1')
    assert len(rows) == 2 and 'Findings' in rows[0] and 'Tasks received' in rows[0]
    assert 'Tokens' not in rows[0] and 'Drafts' not in rows[0]
