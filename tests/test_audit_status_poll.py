"""The Audit page's status line: an active audit keeps updating, a finished one says what happened and where to look.

The page refreshes an active audit by itself (a Streamlit fragment) and stops once the status is final; this tests the
message for each status without starting Streamlit."""
import ast
from pathlib import Path

import pytest


def _status_message():
    source = Path('frontend/views/_alignment_reports.py').read_text(encoding='utf-8')
    module = ast.parse(source)
    nodes = [n for n in module.body if (isinstance(n, ast.FunctionDef) and n.name == 'run_status_message')
             or (isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == 'ACTIVE' for t in n.targets))]
    ns = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), '<test>', 'exec'), ns)
    return ns['run_status_message'], ns['ACTIVE']


@pytest.mark.parametrize('status,level,expected', [
    ('needs_review', 'warning', 'need your review'),
    ('cancelled', 'warning', 'was cancelled'),
    ('completed', 'success', 'Audit complete'),
    ('waiting_for_human', 'success', '3 · Drafts'),
    ('failed', 'error', 'boom'),
    ('paused', 'info', 'continue'),
])
def test_each_audit_status_has_a_message_and_only_running_states_keep_refreshing(status, level, expected):
    message, active = _status_message()
    got_level, text = message({'status': status, 'error_message': 'boom' if status == 'failed' else None})
    assert got_level == level and expected in text
    assert (status in active) == (status in ('running', 'pending', 'paused'))
