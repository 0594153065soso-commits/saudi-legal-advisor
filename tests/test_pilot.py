"""التجربة المحدودة: دخول بدعوة، وتقييم يحفظ السؤال بلا بيانات صاحبه."""
import csv
import io

import pytest

from app.config import settings
from app.db import q, q1
from tests.conftest import admin_headers, make_user

ASK = "صاحب العمل لم يدفع راتبي، جوالي 0551234567 وبريدي me@example.com"


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.setattr(settings, "pilot_mode", True)
    monkeypatch.setattr(settings, "pilot_invite_code", "دعوة-123")
    monkeypatch.setattr(settings, "pilot_max_users", 10_000)


def reg(client, n, **extra):
    return client.post("/api/auth/register", json={"email": f"pilot{n}@test.local", "password": "Passw0rd1234", "display_name": "مجرب", "accept_terms": True, **extra})


def send(client, h, **change):
    return client.post("/api/feedback", headers=h, json={"kind": "search", "question": ASK, "rating": "no", "reason": "wrong_law", "note": "", "article_ids": [], **change})


def test_everything_is_off_by_default(client, user):
    assert client.get("/api/meta").json()["pilot"] is False
    assert send(client, user[0]).status_code == 404


def test_registration_needs_the_invite_and_stops_at_the_limit(client, pilot, monkeypatch):
    assert client.get("/api/meta").json()["pilot"] is True
    assert reg(client, 1).status_code == 403
    assert reg(client, 1, invite_code="خطأ").status_code == 403
    assert reg(client, 1, invite_code=" دعوة-123 ").status_code == 200
    monkeypatch.setattr(settings, "pilot_max_users", 1)
    r = reg(client, 2, invite_code="دعوة-123")
    assert r.status_code == 403 and "اكتمل" in r.json()["detail"]
    monkeypatch.setattr(settings, "pilot_max_users", 10_000)
    monkeypatch.setattr(settings, "pilot_invite_code", "")  # تجربة بلا رمز مضبوط: التسجيل مغلق لا مفتوح
    assert reg(client, 3, invite_code="").status_code == 403


def test_feedback_keeps_the_question_without_its_owner(client, user, pilot):
    h, uid = user
    art = q1("SELECT a.id, a.label, d.title FROM articles a JOIN documents d ON d.current_version_id=a.version_id AND d.org_id IS NULL LIMIT 1")
    audits = q1("SELECT COUNT(*) n FROM audit_log")["n"]
    assert send(client, h, note="اتصلوا بي 0551234567", article_ids=[art["id"], 99999999]).status_code == 200
    row = dict(q("SELECT * FROM pilot_feedback ORDER BY id DESC LIMIT 1")[0])
    assert "راتبي" in row["question"] and art["title"] in row["shown"] and art["label"] in row["shown"]
    kept = str(row)
    assert "0551234567" not in kept and "me@example.com" not in kept
    assert set(row) == {"id", "day", "kind", "rating", "reason", "question", "note", "shown", "app_version"} and len(row["day"]) == 10
    assert q1("SELECT COUNT(*) n FROM audit_log")["n"] == audits  # لا أثر يربط التقييم بصاحبه


def test_the_person_sees_what_will_be_saved(client, user, pilot):
    r = client.post("/api/feedback/preview", headers=user[0], json={"text": ASK}).json()
    assert "0551234567" not in r["text"] and "راتبي" in r["text"]


def test_feedback_needs_an_account_and_valid_values(client, user, pilot):
    assert send(client, {}).status_code == 401
    assert send(client, user[0], rating="maybe").status_code == 422
    assert send(client, user[0], reason="x").status_code == 422
    assert send(client, user[0], question="  ").status_code == 422


def test_only_the_admin_reads_exports_and_deletes(client, user, pilot):
    send(client, user[0], question="=HYPERLINK(1) سؤال التصدير")
    assert client.get("/api/admin/pilot", headers=user[0]).status_code == 403
    assert client.get("/api/admin/pilot.csv", headers=user[0]).status_code == 403
    a = admin_headers(client)
    r = client.get("/api/admin/pilot", headers=a).json()
    assert r["counts"]["no"] >= 1 and "HYPERLINK" in r["items"][0]["question"]
    text = client.get("/api/admin/pilot.csv", headers=a).content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert any(x["question"].startswith("'=HYPERLINK") for x in rows)  # لا يُنفذ كمعادلة في Excel
    assert client.delete(f"/api/admin/pilot/{r['items'][0]['id']}", headers=user[0]).status_code == 403
    assert client.delete(f"/api/admin/pilot/{r['items'][0]['id']}", headers=a).status_code == 200
    assert q1("SELECT 1 FROM pilot_feedback WHERE id=?", (r["items"][0]["id"],)) is None
