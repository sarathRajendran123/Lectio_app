"""A file uploaded with the wrong type: the checks say what is missing instead of scoring 0%, and the type can be corrected."""
import time
import uuid
from pathlib import Path

from test_report_reasons import _frontend_functions
from test_security import new_lecturer

DATA = Path(__file__).resolve().parents[1] / 'datasets' / 'de_algorithmen'


def _course(client, headers, files):
    course = client.post('/api/v1/courses', headers=headers, json={'code': f'TYPE-{uuid.uuid4().hex[:6]}', 'title': 'Algorithmen'}).json()['id']
    ids = {}
    for name, kind in files:
        r = client.post(f'/api/v1/courses/{course}/artifacts', headers=headers, data={'artifact_type': kind},
                        files={'file': (name, (DATA / name).read_bytes(), 'text/plain')})
        assert r.status_code == 201, r.text
        ids[name] = r.json()['id']
    return course, ids


def _audit(client, headers, course):
    run = client.post(f'/api/v1/courses/{course}/run-audit', headers=headers).json()['run_id']
    for _ in range(300):
        if client.get('/api/v1/runs/' + run, headers=headers).json()['status'] != 'running':
            break
        time.sleep(.1)
    return {r['report_type']: r for r in client.get(f'/api/v1/courses/{course}/reports', headers=headers).json() if r['run_id'] == run}


def test_lecture_notes_uploaded_as_a_syllabus_give_not_checked_with_the_reason_instead_of_zero(client, headers):
    course, _ = _course(client, headers, [('modulhandbuch.md', 'module_manual'), ('vorlesung.txt', 'syllabus')])
    reports = _audit(client, headers, course)
    for kind in ('metadata_content', 'content_delivery'):
        report = reports[kind]
        if kind == 'content_delivery' and 'weekly' in (report.get('reason') or ''):
            continue   # no schedule found at all: a different, earlier reason
        assert report['status'] == 'needs_review', (kind, report)
        assert report['has_statistics'] is False
        assert 'Not checked' in report['reason'] and 'syllabus' in report['reason']


def test_correcting_the_type_relabels_the_file_and_its_passages_and_the_check_then_runs(client, headers):
    course, ids = _course(client, headers, [('modulhandbuch.md', 'module_manual'), ('vorlesung.txt', 'syllabus')])
    artifact = ids['vorlesung.txt']
    r = client.patch(f'/api/v1/courses/{course}/artifacts/{artifact}', headers=headers, json={'artifact_type': 'slides'})
    assert r.status_code == 200, r.text
    assert r.json()['changed'] is True
    listed = {a['id']: a for a in client.get(f'/api/v1/courses/{course}/artifacts', headers=headers).json()['artifacts']}
    assert listed[artifact]['artifact_type'] == 'slides'
    import asyncio
    from sqlalchemy import select
    from db.session import AsyncSessionLocal
    from db.models.artifact import Chunk
    async def chunk_types():
        async with AsyncSessionLocal() as db:
            return {(c.metadata_ or {}).get('artifact_type') for c in (await db.scalars(select(Chunk).where(Chunk.artifact_id == uuid.UUID(artifact)))).all()}
    assert asyncio.run(chunk_types()) == {'slides'}
    report = _audit(client, headers, course)['metadata_content']
    assert 'Not checked' not in (report.get('reason') or '')
    assert report['has_statistics'] is True


def test_the_type_change_refuses_unknown_types_and_other_lecturers_courses(client, headers):
    course, ids = _course(client, headers, [('vorlesung.txt', 'syllabus')])
    url = f"/api/v1/courses/{course}/artifacts/{ids['vorlesung.txt']}"
    assert client.patch(url, headers=headers, json={'artifact_type': 'poster'}).status_code == 422
    stranger = new_lecturer(client, headers, f'type-{uuid.uuid4().hex[:6]}')
    assert client.patch(url, headers=stranger, json={'artifact_type': 'slides'}).status_code == 403


def test_an_exam_relabelled_as_slides_loses_the_questions_read_from_it(client, headers):
    course, ids = _course(client, headers, [('modulhandbuch.md', 'module_manual'), ('klausur.txt', 'exam')])
    _audit(client, headers, course)   # the audit extracts the questions
    r = client.patch(f"/api/v1/courses/{course}/artifacts/{ids['klausur.txt']}", headers=headers, json={'artifact_type': 'slides'})
    assert r.status_code == 200, r.text
    assert r.json()['assessments_removed'] >= 1


def test_numbered_lecture_files_are_suggested_as_slides_in_german_and_english():
    guess = _frontend_functions('views/_upload.py', '_NAME_HINTS', 'guess_artifact_type')['guess_artifact_type']
    for name in ('MWI_DL_01_Einführung.pdf', 'MWI_DL_02_Neural Network Foundations.pdf', '03_Text_as_Input.pdf',
                 'VL3 Sortieren.pdf', 'Vorlesung Graphen.pdf', 'Lecture 4 - Trees.pdf', 'Folien_Hashing.pdf'):
        assert guess(name, 'syllabus') == 'slides', name
    assert guess('MWI_DL_00_Organisation.pdf', 'slides') == 'syllabus'
    assert guess('MWI_DL__Beschreibung_Modulhandbuch.pdf', 'slides') == 'module_manual'
    assert guess('Quiz_Woche_2.pdf', 'slides') == 'exam'
    assert guess('Kursbeschreibung.pdf', 'other') == 'other'          # no hint, no number: the chosen default


def test_the_audit_precheck_names_missing_slides_and_exams_in_plain_words():
    precheck = _frontend_functions('views/_upload.py', 'audit_precheck')['audit_precheck']
    only_syllabi = {'artifacts': [{'artifact_type': 'syllabus', 'processing_status': 'done'}] * 4}
    lines = precheck(only_syllabi)
    assert len(lines) == 2 and 'syllabus: 4' in lines[0] and 'exam' in lines[1]
    complete = [{'artifact_type': t, 'processing_status': 'done'} for t in ('syllabus', 'slides', 'exam')]
    assert precheck(complete) == []
    assert 'No processed files' in precheck([{'artifact_type': 'slides', 'processing_status': 'processing'}])[0]
