"""المرحلة 5: التحقق بخطوتين (TOTP) وفرضه على صلاحيات الإدارة."""
import time

import pytest

from app import security
from app.config import settings
from tests.conftest import make_user

PW = "Passw0rd1234"


def _step():
    return int(time.time() // 30)


def _email(client, h):
    return client.get("/api/me", headers=h).json()["user"]["email"]


def _wrong(secret, st):
    valid = {security.totp_code(secret, s) for s in range(st - 2, st + 3)}
    return next(c for c in ("000000", "111111", "222222") if c not in valid)


def _enable(client, h):
    secret = client.post("/api/me/mfa/setup", headers=h).json()["secret"]
    st = _step()
    r = client.post("/api/me/mfa/enable", json={"code": security.totp_code(secret, st)}, headers=h)
    assert r.status_code == 200, r.text
    return secret, st, {"Authorization": f"Bearer {r.json()['token']}"}


def test_totp_matches_rfc6238_vector():
    # متجه الاختبار من RFC 6238 (SHA1، السر "12345678901234567890"، T=59) => 94287082 بثمانية أرقام؛ الستة الأخيرة 287082
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert security.totp_code(secret, 59 // 30) == "287082"


def test_verify_window_and_replay():
    secret = security.totp_new_secret()
    now = 1_700_000_000.0
    st = int(now // 30)
    assert security.totp_verify(secret, security.totp_code(secret, st), None, now) == st
    assert security.totp_verify(secret, security.totp_code(secret, st - 1), None, now) == st - 1
    assert security.totp_verify(secret, security.totp_code(secret, st - 3), None, now) is None
    # إعادة استخدام نفس الخطوة مرفوضة
    assert security.totp_verify(secret, security.totp_code(secret, st), st, now) is None
    assert security.totp_verify(secret, "12ab56", None, now) is None


def test_setup_enable_login_requires_code_and_rejects_replay(client):
    h, uid = make_user(client)
    email = _email(client, h)
    secret, st, _ = _enable(client, h)
    assert client.get("/api/me", headers=h).json()["user"]["mfa_enabled"] is True

    r = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200 and r.json().get("mfa_required") is True and "token" not in r.json()

    r = client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": _wrong(secret, st)})
    assert r.status_code == 401

    # نفس رمز التفعيل لا يُقبل مرة أخرى (إعادة استخدام)
    r = client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": security.totp_code(secret, st)})
    assert r.status_code == 401

    code = security.totp_code(secret, st + 1)
    r = client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": code})
    assert r.status_code == 200 and "token" in r.json()
    r = client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": code})
    assert r.status_code == 401


def test_secret_stored_encrypted(client):
    from app.db import q1
    h, uid = make_user(client)
    secret = client.post("/api/me/mfa/setup", headers=h).json()["secret"]
    row = q1("SELECT mfa_secret_enc FROM users WHERE id=?", (uid,))
    assert row["mfa_secret_enc"] and secret not in row["mfa_secret_enc"]


def test_disable_needs_password_and_code(client):
    h, uid = make_user(client)
    secret, st, h2 = _enable(client, h)
    assert client.post("/api/me/mfa/disable", json={"password": "wrong-pass1", "code": security.totp_code(secret, st + 1)}, headers=h2).status_code == 401
    assert client.post("/api/me/mfa/disable", json={"password": PW, "code": security.totp_code(secret, st)}, headers=h2).status_code == 401
    assert client.post("/api/me/mfa/disable", json={"password": PW, "code": security.totp_code(secret, st + 1)}, headers=h2).status_code == 200
    email = _email(client, h2)
    r = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert "token" in r.json()


@pytest.fixture
def enforce(monkeypatch):
    """يُستدعى بعد إنشاء المستخدمين (إنشاؤهم يستعمل جلسة مدير بلا MFA)."""
    return lambda: monkeypatch.setattr(settings, "require_mfa_for_staff", True)


def test_staff_blocked_without_mfa_session(client, enforce):
    h, uid = make_user(client, role="reviewer")
    enforce()
    r = client.get("/api/admin/review-queue", headers=h)
    assert r.status_code == 403 and "التحقق بخطوتين" in r.json()["detail"]
    login = client.post("/api/auth/login", json={"email": _email(client, h), "password": PW}).json()
    assert login.get("mfa_setup_required") is True
    # بعد التفعيل يحصل على جلسة MFA فيسمح له
    secret, st, h2 = _enable(client, h)
    assert client.get("/api/admin/review-queue", headers=h2).status_code == 200


def test_old_mfa_token_rejected_after_disable(client, enforce):
    h, uid = make_user(client, role="reviewer")
    enforce()
    secret, st, h2 = _enable(client, h)
    assert client.get("/api/admin/review-queue", headers=h2).status_code == 200
    assert client.post("/api/me/mfa/disable", json={"password": PW, "code": security.totp_code(secret, st + 1)}, headers=h2).status_code == 200
    assert client.get("/api/admin/review-queue", headers=h2).status_code == 403


def test_end_user_unaffected_by_enforcement(client, enforce):
    h, uid = make_user(client, plan="pro")
    enforce()
    assert client.get("/api/cases", headers=h).status_code == 200
    r = client.post("/api/auth/login", json={"email": _email(client, h), "password": PW}).json()
    assert "token" in r and "mfa_setup_required" not in r
