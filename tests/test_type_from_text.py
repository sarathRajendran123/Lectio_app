"""The type a file's text suggests: lecture decks uploaded as a syllabus are noticed, a course plan is left alone."""
import time
import uuid

from services.type_check import guess, mismatch
from test_report_reasons import _frontend_functions
from test_security import new_lecturer


def _deck(title, pages=8, footer='Algorithmen: Vorlesung 3     |     Prof. Dr. Muster'):
    return [f'{title} – Teil {n}\n- Idee und Beispiel\n- Laufzeit O(log n)\n- Übung im Tutorium\n{footer} {n}' for n in range(1, pages + 1)]


def test_a_german_lecture_deck_reads_as_slides_from_its_layout_and_running_footer():
    g = guess('pdf', _deck('Binäre Suche'))
    assert g['type'] == 'slides' and g['sure']
    assert any('header or footer' in r for r in g['reasons'])
    assert mismatch('syllabus', g) and not mismatch('slides', g)


def test_an_english_deck_without_a_footer_but_with_few_words_per_page_still_reads_as_slides():
    topics = ('Hashing', 'Chaining', 'Probing', 'Load factor', 'Resizing', 'Bloom filters', 'Tries', 'Heaps', 'Graphs', 'Paths')
    g = guess('pdf', [f'{t}\nwhy {t.lower()} matters\ncost of {t.lower()}' for t in topics])
    assert g['type'] == 'slides' and not g['sure']          # no footer: suggested, but no note is shown
    assert not mismatch('syllabus', g)


def test_an_organisation_deck_with_a_weekly_schedule_stays_a_syllabus():
    pages = _deck('Organisation', pages=5)
    pages[1] = 'Grobe Struktur\nWoche | Thema\n1 | Einführung\n2 | Sortieren\n3 | Binäre Suche\n4 | Graphen\nAlgorithmen: Vorlesung 3     |     Prof. Dr. Muster 2'
    g = guess('pdf', pages)
    assert g['type'] == 'syllabus' and 'weekly schedule' in g['reasons'][-1]
    assert not mismatch('syllabus', g)


def test_module_descriptions_exams_and_transcripts_are_recognised_in_german_and_english():
    manual = guess('pdf', ['Modulhandbuch Informatik\nECTS: 5\nArbeitsaufwand: 150 h\nPrüfungsform: Klausur 90 min\n'
                           'Lernergebnisse: Die Studierenden können Algorithmen analysieren. ' * 20], 1)
    assert manual['type'] == 'module_manual' and manual['sure']
    exam = guess('txt', ['Aufgabe 1 (10 Punkte)\nErklären Sie die binäre Suche.\nAufgabe 2 (8 Punkte)\nVergleichen Sie.\nAufgabe 3 (12 Punkte)\nWenden Sie an.'])
    assert exam['type'] == 'exam' and exam['sure']
    english = guess('txt', ['Question 1. Explain binary search.\nQuestion 2. Compare hashing.\nQuestion 3. Design a DP solution.'])
    assert english['type'] == 'exam'
    assert guess('vtt', ['00:00:01.000 --> 00:00:04.000 Welcome'])['type'] == 'transcript'
    assert mismatch('syllabus', exam) and not mismatch('assignment', exam)    # exam and assignment are the same kind


def test_a_single_page_of_plain_text_gives_no_verdict():
    g = guess('txt', ['Binary search halves a sorted list on each step. ' * 12])
    assert g['type'] is None and not mismatch('syllabus', g)


def _pdf(pages):
    import fitz
    doc = fitz.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text, fontsize=14)
    data = doc.tobytes(); doc.close()
    return data


def test_the_type_check_route_flags_a_deck_uploaded_as_syllabus_and_stops_after_the_type_is_changed(client, headers):
    course = client.post('/api/v1/courses', headers=headers, json={'code': f'TXTTYPE-{uuid.uuid4().hex[:6]}', 'title': 'Algorithmen'}).json()['id']
    base = f'/api/v1/courses/{course}'
    r = client.post(base + '/artifacts', headers=headers, data={'artifact_type': 'syllabus'},
                    files={'file': ('VL_Suche.pdf', _pdf(_deck('Binäre Suche', pages=9)), 'application/pdf')})
    assert r.status_code == 201, r.text
    artifact = r.json()['id']
    for _ in range(100):
        if client.get(f'{base}/artifacts/{artifact}', headers=headers).json()['processing_status'] in ('done', 'failed'):
            break
        time.sleep(.1)
    files = client.get(base + '/artifacts/type-check', headers=headers).json()['files']
    assert [(f['suggested_type'], f['mismatch']) for f in files] == [('slides', True)], files
    assert client.get(f'{base}/artifacts/{artifact}', headers=headers).json()['artifact_type'] == 'syllabus'   # reading changes nothing
    assert client.patch(f'{base}/artifacts/{artifact}', headers=headers, json={'artifact_type': 'slides'}).status_code == 200
    assert client.get(base + '/artifacts/type-check', headers=headers).json()['files'][0]['mismatch'] is False
    outsider = new_lecturer(client, headers, f'typecheck-{uuid.uuid4().hex[:6]}')
    assert client.get(base + '/artifacts/type-check', headers=outsider).status_code == 403


def test_the_upload_page_and_the_precheck_say_which_file_looks_like_another_type():
    ns = _frontend_functions('views/_upload.py', 'type_notes', 'audit_precheck')
    checks = {'files': [{'artifact_id': 'a1', 'filename': 'MWI_DL_01_Einführung.pdf', 'artifact_type': 'syllabus', 'suggested_type': 'slides',
                         'mismatch': True, 'reasons': ['52 pages, about 52 words per page']},
                        {'artifact_id': 'a2', 'filename': 'Modulhandbuch.pdf', 'artifact_type': 'module_manual', 'suggested_type': 'module_manual',
                         'mismatch': False, 'reasons': []}]}
    notes = ns['type_notes'](checks)
    assert list(notes) == ['a1'] and 'uploaded as syllabus, but its text looks like slides' in notes['a1']
    lines = ns['audit_precheck']({'artifacts': [{'artifact_type': 'syllabus', 'processing_status': 'done'}, {'artifact_type': 'exam', 'processing_status': 'done'}]}, checks)
    assert any('MWI_DL_01_Einführung.pdf' in line for line in lines)
