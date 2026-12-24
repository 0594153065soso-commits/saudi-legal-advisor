import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="sla-test-")
os.environ.update({
    "ENV_FILE": os.path.join(_tmp, "none.env"),
    "DATABASE_PATH": os.path.join(_tmp, "test.db"), "STORAGE_DIR": os.path.join(_tmp, "files"),
    "ADMIN_EMAIL": "admin@test.local", "ADMIN_PASSWORD": "AdminPass123", "SEED_DEMO_DATA": "true",
    "LLM_PROVIDER": "extractive", "RATE_LIMIT_PER_MINUTE": "10000",
})

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app import security  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


_n = [0]


def make_user(client, role=None, plan=None):
    _n[0] += 1
    email = f"user{_n[0]}@test.local"
    r = client.post("/api/auth/register", json={"email": email, "password": "Passw0rd1234", "display_name": f"مستخدم {_n[0]}", "accept_terms": True})
    assert r.status_code == 200, r.text
    tok, uid = r.json()["token"], r.json()["user"]["id"]
    if role or plan:
        a = admin_headers(client)
        body = {k: v for k, v in (("role", role), ("plan_code", plan)) if v}
        assert client.patch(f"/api/admin/users/{uid}", json=body, headers=a).status_code == 200
        tok = client.post("/api/auth/login", json={"email": email, "password": "Passw0rd1234"}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}, uid


def admin_headers(client):
    r = client.post("/api/auth/login", json={"email": "admin@test.local", "password": "AdminPass123"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def user(client):
    return make_user(client, plan="pro")


@pytest.fixture(autouse=True)
def _reset_rl():
    security.reset_rate_limits()


def new_case(client, headers, text, domain=None, answers=None):
    r = client.post("/api/cases", json={"description": text, "domain": domain}, headers=headers)
    assert r.status_code == 200, r.text
    cid = r.json()["case"]["id"]
    nq = r.json()["next_question"]
    answers = answers or {}
    while nq:
        r = client.post(f"/api/cases/{cid}/answers", json={"key": nq["key"], "answer": answers.get(nq["key"], "لا أعرف")}, headers=headers)
        nq = r.json()["next_question"]
    return cid


def analyze(client, headers, cid):
    r = client.post(f"/api/cases/{cid}/analyze", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()
