"""The lecturer's reply to a finding is shown on its card and decides which 'Your answer' filter it falls under."""
from tests.test_report_reasons import _frontend_functions

ns = _frontend_functions('views/_alignment_reports.py', 'ANSWER_GROUPS', 'ANSWER_LINE', 'answer_group', 'answer_text')
group, text = ns['answer_group'], ns['answer_text']


def test_each_reply_falls_under_one_filter():
    assert group(None, {}) == 'Not answered yet'
    assert group({'decision': 'approved'}, {}) == 'Agreed'
    assert group({'decision': 'rejected'}, {}) == 'Dismissed'
    assert group({'decision': 'revised'}, {}) == 'Something else / not sure'
    assert group({'decision': 'needs_review'}, {}) == 'Something else / not sure'


def test_a_finding_dismissed_in_an_earlier_audit_counts_as_dismissed_until_answered_again():
    earlier = {'dismissed_by': 'constraint-1'}
    assert group(None, earlier) == 'Dismissed'
    assert 'earlier audit' in text(None, earlier)
    assert group({'decision': 'approved'}, earlier) == 'Agreed'      # a new reply wins over the old dismissal


def test_the_card_line_says_what_was_answered_when_and_why():
    line = text({'decision': 'revised', 'created_at': '2026-12-14T22:51:03', 'rationale': 'taught in lecture 5',
                 'revised_recommendation': 'add one exercise instead of a slide'}, {})
    assert 'something else' in line and '14 Dec 2026' in line
    assert 'taught in lecture 5' in line and 'add one exercise' in line
    assert text(None, {}) == ''
    assert 'You agreed' in text({'decision': 'approved', 'created_at': None}, {})
