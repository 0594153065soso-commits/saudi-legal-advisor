"""تنبيهات التشغيل: ما يحتاج المدير أن يعرفه خلال يوم، بلا محتوى طلب ولا بريد ولا رمز."""
import json
import sqlite3
import subprocess
import sys

import jwt
import pytest
from fastapi.testclient import TestClient

from app import security
from app.config import settings
from app.db import q, tx
from app.main import app
from tests.conftest import admin_headers, make_user


@pytest.fixture(autouse=True)
def _clean(client):
    with tx() as c:
        c.execute("DELETE FROM audit_log WHERE action IN ('server.error','auth.locked','backup.done','auth.mfa_failed')")


def share_link():
    return "/api/shared/" + jwt.encode({"typ": "share", "aid": 1}, settings.jwt_secret, algorithm="HS256")


def alerts(client):
    r = client.get("/api/admin/alerts", headers=admin_headers(client))
    assert r.status_code == 200, r.text
    return {a["code"]: a for a in r.json()["alerts"]}


def test_account_lock_is_recorded_once_without_the_email(client):
    for _ in range(security.MAX_LOGIN_FAILURES + 2):
        client.post("/api/auth/login", json={"email": "victim@example.com", "password": "wrong-pass-1"})
    logged = [dict(r) for r in q("SELECT * FROM audit_log WHERE action='auth.locked'")]
    assert len(logged) == 1
    assert "victim" not in json.dumps(logged)
    assert alerts(client)["auth_locked"]["count"] == 1


def test_unexpected_error_is_recorded_by_route_and_type_only(client, monkeypatch):
    from app.routers import cases
    monkeypatch.setattr(cases, "q1", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("نص سري من الطلب")))
    r = TestClient(app, raise_server_exceptions=False).get(share_link())
    assert r.status_code == 500
    security.flush_background_audit()
    row = dict(q("SELECT * FROM audit_log WHERE action='server.error'")[0])
    assert row["target"] == "/api/shared/{token}" and row["details"] == "RuntimeError"
    assert alerts(client)["server_error"]["count"] == 1


def test_error_logging_never_hides_the_answer_when_the_database_is_down(client, monkeypatch):
    from app.routers import cases
    monkeypatch.setattr(cases, "q1", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O error")))
    monkeypatch.setattr(settings, "db_path", "/nonexistent/app.db")
    r = TestClient(app, raise_server_exceptions=False).get(share_link())
    security.flush_background_audit()
    assert r.status_code == 500 and "حدث خطأ" in r.json()["detail"]


def test_missing_backup_alert_clears_after_a_real_backup(client, tmp_path):
    assert "backup_old" in alerts(client)
    r = subprocess.run([sys.executable, "scripts/backup.py", str(tmp_path)], capture_output=True, text=True, encoding="utf-8",
                       env={**__import__("os").environ, "DATABASE_PATH": settings.db_path, "STORAGE_DIR": settings.storage_dir})
    assert r.returncode == 0, r.stderr
    assert "backup_old" not in alerts(client)


def test_low_disk_alert(client, monkeypatch):
    from app.routers import admin
    monkeypatch.setattr(admin.shutil, "disk_usage", lambda p: (10**12, 10**12, 200 * 1024 * 1024))
    assert "disk_low" in alerts(client)


def test_only_staff_with_audit_right_see_alerts(client):
    headers, _ = make_user(client)
    assert client.get("/api/admin/alerts", headers=headers).status_code == 403
    assert client.get("/api/admin/alerts").status_code == 401
