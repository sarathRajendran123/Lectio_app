"""What kind of file is this, judged from its text instead of its name.

A lecture deck uploaded as "syllabus" gives the checks nothing to compare (the 0% demo course). After a file is
read, its text and page counts say a lot: slides have few words per page and a footer line repeated on every page,
an exam has numbered tasks and points, a module description has ECTS, workload and learning outcomes, a transcript
has time stamps. Rules only, no model call; German and English. The result is a suggestion with its reasons, never
applied without the lecturer.
"""
import re
from collections import Counter

FAMILY = {'syllabus': 'plan', 'module_manual': 'plan', 'schedule': 'plan',
          'exam': 'test', 'assessment': 'test', 'assignment': 'test',
          'slides': 'slides', 'transcript': 'transcript', 'reading': 'reading', 'other': 'other'}

PLAN_WORDS = ('ects', 'workload', 'arbeitsaufwand', 'modulhandbuch', 'module handbook', 'modulbeschreibung',
              'module description', 'learning outcomes', 'lernergebnisse', 'lernziele', 'qualifikationsziele',
              'kompetenzniveau', 'fachkompetenz', 'prüfungsform', 'prüfungsleistung', 'form of assessment',
              'assessment method', 'credit points', 'leistungspunkte', 'teilnahmevoraussetzungen', 'prerequisites',
              'semesterwochenstunden', 'modulverantwortlich', 'module coordinator', 'präsenzzeit', 'selbststudium',
              'self-study', 'contact hours', 'course description', 'grading', 'module manual', 'learning objectives',
              'zeitplan', 'semesterplan', 'weekly schedule', 'course schedule')
TEST_WORDS = ('klausur', 'prüfung', 'exam', 'quiz', 'bearbeitungszeit', 'hilfsmittel', 'matrikelnummer',
              'student id', 'time allowed', 'total points', 'gesamtpunktzahl', 'answer all', 'beantworten sie')
_TASK = re.compile(r'(?im)^\s*(?:aufgabe|frage|question|task|exercise|übung)\s*\d+')
_POINTS = re.compile(r'(?i)\(?\b\d+(?:[.,]5)?\s*(?:punkte|pkt\.?|points|pts\.?|marks)\b')
_STAMP = re.compile(r'\b\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?\b')
_WORD = re.compile(r'\w+')


def _running_line_share(pages):
    """Share of pages that carry the same header or footer line (digits ignored, so page numbers do not matter)."""
    seen = Counter()
    for text in pages:
        lines = {re.sub(r'\s+', ' ', re.sub(r'\d+', '', line)).strip().lower() for line in re.split(r'\n|\s{3,}\|\s{3,}', text)}
        seen.update(l for l in lines if 8 <= len(l) <= 120)
    return (seen.most_common(1)[0][1] / len(pages)) if seen and pages else 0.0


def guess(file_type, pages, page_count=None, word_count=None):
    """`pages`: the text of each page (or slide) in order. Returns {'type', 'sure', 'reasons'}; type None = no clear signal."""
    file_type = (file_type or '').lower()
    text = '\n'.join(pages)
    low = text.lower()
    n_pages = page_count or len(pages) or 1
    words = word_count or len(_WORD.findall(text))
    per_page = words / n_pages
    if file_type in ('vtt', 'srt'):
        return {'type': 'transcript', 'sure': True, 'reasons': ['a subtitle file with time stamps']}
    plan = sorted({w for w in PLAN_WORDS if w in low})
    tasks, points, stamps = len(_TASK.findall(text)), len(_POINTS.findall(text)), len(_STAMP.findall(text))
    test = sorted({w for w in TEST_WORDS if w in low})
    running = _running_line_share(pages) if len(pages) >= 5 else 0.0
    shape = f'{n_pages} pages, about {per_page:.0f} words per page'
    from knowledge.outline_rules import schedule_entries, table_schedule
    weeks = {n for n, _ in schedule_entries(text)} | {n for n, _ in table_schedule(text)}
    lines = [l for l in text.splitlines() if l.strip()]
    if file_type == 'pptx':
        return {'type': 'slides', 'sure': True, 'reasons': ['a PowerPoint file', shape]}
    if stamps >= max(10, n_pages * 3) and stamps * 15 >= words / 10:
        return {'type': 'transcript', 'sure': stamps >= 30, 'reasons': [f'{stamps} time stamps']}
    if tasks >= 3 and (points >= 2 or test or tasks * 2 >= len(lines)):
        return {'type': 'exam', 'sure': points >= 3 or tasks * 5 >= len(lines) * 3, 'reasons': [f'{tasks} numbered tasks'] + ([f'{points} point marks'] if points else []) + ([', '.join(test[:3])] if test else [])}
    kind = 'module_manual' if any(w in low for w in ('modulhandbuch', 'module handbook', 'module manual', 'modulbeschreibung')) else 'syllabus'
    if len(plan) >= 4 and (per_page >= 150 or running < .5):
        return {'type': kind, 'sure': len(plan) >= 5, 'reasons': ['course-description words: ' + ', '.join(plan[:5]), shape]}
    if len(weeks) >= 3 and plan and running < .5:
        return {'type': kind, 'sure': len(plan) >= 2, 'reasons': [f'a weekly schedule ({len(weeks)} weeks)', 'course-description words: ' + ', '.join(plan[:5])]}
    if n_pages >= 5 and per_page <= 220 and (running >= .5 or per_page <= 120):
        if len(weeks) >= 3:   # an organisation deck: the weekly schedule is only read from plan files, so keep it one
            return {'type': 'syllabus', 'sure': True, 'reasons': [shape, f'a weekly schedule ({len(weeks)} weeks), which is read only from a syllabus']}
        reasons = [shape] + ([f'the same header or footer line on {running:.0%} of the pages'] if running >= .5 else [])
        return {'type': 'slides', 'sure': running >= .5 and per_page <= 200, 'reasons': reasons}
    if n_pages >= 3 and per_page >= 350 and len(plan) < 2:
        return {'type': 'reading', 'sure': False, 'reasons': [shape + ', long running text']}
    return {'type': None, 'sure': False, 'reasons': [shape]}


def mismatch(current, suggestion):
    """A note is worth showing only when the guess is clear and names another kind of file (syllabus vs module
    manual is the same kind; anything typed "other" is left alone)."""
    new = suggestion.get('type')
    return bool(new and suggestion.get('sure') and current not in (None, 'other')
                and FAMILY.get(current, current) != FAMILY.get(new, new))


async def check_course(course_id, db):
    """One entry per processed file of the course: its type, the guess from its text and whether they disagree."""
    from sqlalchemy import select
    from db.models.artifact import Chunk, CourseArtifact
    artifacts = (await db.scalars(select(CourseArtifact).where(CourseArtifact.course_id == course_id,
                                                               CourseArtifact.processing_status == 'done'))).all()
    out = []
    for a in artifacts:
        rows = (await db.execute(select(Chunk.page_number, Chunk.slide_number, Chunk.text).where(Chunk.artifact_id == a.id)
                                 .order_by(Chunk.page_number, Chunk.slide_number, Chunk.chunk_index))).all()
        by_page = {}
        for page, slide, text in rows:
            by_page.setdefault(page or slide or 0, []).append(text)
        pages = ['\n'.join(parts) for _, parts in sorted(by_page.items())]
        g = guess(a.file_type, pages, a.page_count or a.slide_count, a.word_count)
        out.append({'artifact_id': str(a.id), 'filename': a.original_filename or a.filename, 'artifact_type': a.artifact_type,
                    'suggested_type': g['type'], 'sure': g['sure'], 'reasons': g['reasons'], 'mismatch': mismatch(a.artifact_type, g)})
    return out
