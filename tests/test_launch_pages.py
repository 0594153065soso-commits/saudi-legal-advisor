"""ما تحتاجه صفحات الإطلاق من الخادم: هوية المشغّل والدعم، وإثبات قبول الشروط، وموانع الإطلاق في فحص الجاهزية."""
from app.config import settings
from app.db import q1
from tests.conftest import admin_headers, make_user


def test_operator_and_support_come_from_settings(client, monkeypatch):
    monkeypatch.setattr(settings, "operator_name", "مؤسسة التجربة")
    monkeypatch.setattr(settings, "support_email", "help@example.sa")
    meta = client.get("/api/meta").json()
    assert meta["operator"] == {"name": "مؤسسة التجربة", "support_email": "help@example.sa"}
    assert meta["terms_version"] and meta["file_retention_days"] == settings.file_retention_days


def test_accepted_terms_version_is_recorded(client):
    _, uid = make_user(client)
    row = q1("SELECT details FROM audit_log WHERE action='user.register' AND target=?", (f"user:{uid}",))
    assert client.get("/api/meta").json()["terms_version"] in row["details"]


def test_readiness_names_what_blocks_a_public_launch(client, monkeypatch):
    monkeypatch.setattr(settings, "operator_name", "")
    monkeypatch.setattr(settings, "support_email", "")
    r = client.get("/api/admin/readiness", headers=admin_headers(client)).json()
    assert {"operator_name", "support_email", "prices", "production_mode"} <= {b["code"] for b in r["launch_blockers"]}
    monkeypatch.setattr(settings, "operator_name", "مؤسسة")
    monkeypatch.setattr(settings, "support_email", "a@b.sa")
    codes = {b["code"] for b in client.get("/api/admin/readiness", headers=admin_headers(client)).json()["launch_blockers"]}
    assert not {"operator_name", "support_email"} & codes
