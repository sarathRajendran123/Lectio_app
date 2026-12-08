import os
import sys
from pathlib import Path
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'backend'))
TEST_ROOT=Path(tempfile.mkdtemp(prefix='lectio-tests-'))
# LECTIO_TEST_DATABASE_URL runs the suite on another engine (CI, PostgreSQL). Never point it at a database with real data.
os.environ.update(DATABASE_URL=os.environ.get('LECTIO_TEST_DATABASE_URL') or f'sqlite+aiosqlite:///{TEST_ROOT}/test.db',
    SECRET_KEY='test-only-secret-more-than-thirty-two-characters',RUNTIME_MODE='local_test',
    ADMIN_EMAIL='admin@example.org',ADMIN_PASSWORD='LectioTestPassword!42',ARTIFACT_STORAGE_PATH=str(TEST_ROOT/'uploads'))
import pytest
from fastapi.testclient import TestClient
from main import app

@pytest.fixture(scope='session')
def client():
    with TestClient(app) as c: yield c

@pytest.fixture(autouse=True)
def _fresh_login_window(request):
    # All tests share one client address, so the 30-logins-a-minute throttle would carry over between tests and fail
    # whichever test happens to make the 31st login on a fast machine. Each test starts with an empty window.
    if 'client' in request.fixturenames:
        from api.v1.middleware.rate_limit import LoginRateLimit
        node=request.getfixturevalue('client').app.middleware_stack
        while node is not None:
            if isinstance(node,LoginRateLimit):node.windows.clear();break
            node=getattr(node,'app',None)
    yield

@pytest.fixture(scope='session')
def headers(client):
    r=client.post('/api/v1/auth/login',json={'email':'admin@example.org','password':'LectioTestPassword!42'})
    assert r.status_code==200,r.text
    return {'Authorization':'Bearer '+r.json()['access_token']}
