"""ما وجدته المراجعة المستقلة للإصدار 0.13.0: لكل عيب اختبار يعيد إنتاجه."""
import hashlib
import io
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import adoption, arabic, db, legal_registry, security
from app.config import settings
from app.db import q, q1, tx
from tests.conftest import admin_headers
from tests.test_adoption import BATCH, collect, entry
from tests.test_boe import item
from tests.test_launch_accounts import analyze, new_case

ASK = "صاحب العمل فصلني دون سبب ولم يدفع راتبي الأخير"


def test_the_audit_hash_cannot_be_recomputed_from_the_question(client, user):
    h, uid = user
    analyze(client, h, new_case(client, h, ASK))
    row = q1("SELECT question_sha256 s FROM answer_audit WHERE user_id=? ORDER BY id DESC", (uid,))
    assert row["s"] != hashlib.sha256(ASK.encode()).hexdigest() and len(row["s"]) == 64


def test_a_shared_report_hides_the_side_and_its_rating(client, user):
    h, _ = user
    aid = analyze(client, h, new_case(client, h, ASK, "labor"))["analysis_id"]
    client.get(f"/api/analyses/{aid}", headers=h)
    tok = client.post(f"/api/analyses/{aid}/share", headers=h).json()["token"]
    res = client.get(f"/api/shared/{tok}").json()["result"]
    assert "assessment" not in res
    assert set(res["parties"]) == {"groups", "unattributed"}
    assert all("is_user" not in g for g in res["parties"]["groups"])


def test_every_replaced_text_has_a_dated_replacement_that_can_enter():
    assert set(legal_registry.REPLACED_FROM) == set(legal_registry.REPLACED_BY)
    for old, (new, source) in legal_registry.REPLACED_BY.items():
        assert source.startswith("https://") and new in legal_registry.GAZETTE_WITH_WARNING
        assert legal_registry.GAZETTE_STARTS[new][0] == legal_registry.REPLACED_FROM[old]
    for r in adoption.load("batch1")["replaced"]:
        assert r["start_source"] == legal_registry.REPLACED_BY[r["url"]][1]


def test_the_admin_is_told_when_a_replacement_is_due_but_missing(client, monkeypatch):
    monkeypatch.setattr(legal_registry, "REPLACED_FROM", {"https://x/old": "2020-01-01"})
    monkeypatch.setattr(legal_registry, "REPLACED_BY", {"https://x/old": ("https://x/new", "https://x/src")})
    collect("نظام اصطناعي منتهٍ", "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/00000000-0000-0000-0000-0000000000c1/1", [item("المادة الأولى", "نص.")])
    with tx() as c:
        c.execute("UPDATE documents SET official_url='https://x/old' WHERE title='نظام اصطناعي منتهٍ'")
    codes = {b["code"]: b["message"] for b in client.get("/api/admin/readiness", headers=admin_headers(client)).json()["launch_blockers"]}
    assert "نظام اصطناعي منتهٍ" in codes["replacement_missing"]


LAW = "نظام اصطناعي للمراجعة"
U = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/00000000-0000-0000-0000-0000000000c2/1"
OLD, NEW = "يعاقب المخالف الرمادي بمئة.", "يعاقب المخالف الرمادي بألف."


def test_a_mismatch_in_one_batch_stops_the_others(client, monkeypatch):
    note = "عُدلت هذه المادة وذلك بموجب المرسوم الملكي رقم (م/9) وتاريخ 1445/1/1هـ. النص بعد التعديل محل مراجعة: " + NEW
    doc = collect(LAW, U, [item("المادة الأولى", "يسري."), item("المادة الثانية", OLD, note)])
    good = {**BATCH, "replaced": [], "articles": [{**entry("المادة (2)", OLD, NEW), "law": LAW, "url": U}]}
    bad = {**good, "articles": [{**good["articles"][0], "label": "المادة (1)"}]}
    monkeypatch.setattr(adoption, "load", {"a": good, "b": bad}.__getitem__)
    before = tuple(q1("SELECT current_version_id v, (SELECT COUNT(*) FROM document_versions) n FROM documents WHERE id=?", (doc,)))
    with pytest.raises(adoption.Mismatch):
        adoption.run_all(["a", "b"], apply=True)
    assert before == tuple(q1("SELECT current_version_id v, (SELECT COUNT(*) FROM document_versions) n FROM documents WHERE id=?", (doc,)))

    # عطل غير متوقع في منتصف الكتابة يعيد كل شيء كما كان
    monkeypatch.setattr(adoption, "load", {"a": good}.__getitem__)
    real = adoption._adopt
    monkeypatch.setattr(adoption, "_adopt", lambda *a: (real(*a), 1 / 0))
    with pytest.raises(ZeroDivisionError):
        adoption.run_all(["a"], apply=True)
    assert before == tuple(q1("SELECT current_version_id v, (SELECT COUNT(*) FROM document_versions) n FROM documents WHERE id=?", (doc,)))
    monkeypatch.setattr(adoption, "_adopt", real)
    assert adoption.run_all(["a"], apply=True)["a"]["applied"]


def test_a_repeal_needs_an_official_start_source(client, monkeypatch):
    collect("نظام اصطناعي بلا سند", U.replace("c2/1", "c3/1"), [item("المادة الأولى", "نص بلا سند.")])
    one = {"law": "نظام اصطناعي بلا سند", "url": U.replace("c2/1", "c3/1"), "replaced_on": "2026-01-01", "evidence": "x", "sources": []}
    monkeypatch.setattr(adoption, "load", lambda _: {**BATCH, "articles": [], "replaced": [one]})
    with pytest.raises(adoption.Mismatch):
        adoption.run("x", apply=True)


def test_the_pilot_limit_holds_under_simultaneous_registrations(client, monkeypatch):
    monkeypatch.setattr(settings, "pilot_mode", True)
    monkeypatch.setattr(settings, "pilot_invite_code", "k")
    staff = ",".join(f"'{r}'" for r in security.STAFF_ROLES)
    monkeypatch.setattr(settings, "pilot_max_users", q1(f"SELECT COUNT(*) n FROM users WHERE role NOT IN ({staff})")["n"] + 1)
    gate = threading.Barrier(8)

    def go(i):
        gate.wait()
        return client.post("/api/auth/register", json={"email": f"race{i}@test.local", "password": "Passw0rd1234", "display_name": "سباق", "accept_terms": True, "invite_code": "k"}).status_code
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(go, range(8)))
    assert codes.count(200) == 1
    with tx() as c:  # تغيير دور المجرب لا يفتح مكاناً
        c.execute("UPDATE users SET role='pro' WHERE email LIKE 'race%'")
    assert client.post("/api/auth/register", json={"email": "after@test.local", "password": "Passw0rd1234", "display_name": "بعد", "accept_terms": True, "invite_code": "k"}).status_code == 403


@pytest.mark.parametrize("written", ["055 123 4567", "055-123-4567", "+966 55 123 4567", "00966551234567", "SA03 8000 0000 6080 1016 7519"])
def test_spaced_numbers_are_masked(written):
    assert not any(ch.isdigit() for ch in arabic.mask_pii(f"اتصل على {written} غداً"))


def test_ordinary_amounts_and_dates_are_not_masked():
    s = "المبلغ 150000 ريال في 05-10-2024 والمادة 80 من نظام صدر 1426"
    assert arabic.mask_pii(s) == s


def test_the_rate_limiter_survives_many_addresses(monkeypatch):
    class R:
        def __init__(self, ip):
            self.client = type("C", (), {"host": ip})
            self.url = type("U", (), {"path": "/api/x"})
    monkeypatch.setattr(security, "_hits", security.defaultdict(security.deque))
    monkeypatch.setattr(settings, "rate_limit_backend", "memory")
    errors = []

    def work(n):
        for i in range(3000):
            try:
                security.rate_limit(R(f"{n}.{i}"))
            except RuntimeError as e:
                errors.append(e)
    ts = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert not errors


def test_an_interrupted_migration_leaves_nothing_behind(tmp_path, monkeypatch):
    (tmp_path / "m").mkdir()
    monkeypatch.setattr(db, "MIGRATIONS_DIR", tmp_path / "m")
    f = tmp_path / "m" / "001_x.sql"
    f.write_text("CREATE TABLE t(a);\nALTER TABLE t ADD COLUMN b;\nALTER TABLE missing ADD COLUMN c;\n")
    conn = db.connect(str(tmp_path / "x.db"))
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(conn)
    f.write_text("CREATE TABLE t(a);\nALTER TABLE t ADD COLUMN b;\n")
    assert db.migrate(conn) == ["001_x.sql"]


def test_collect_prints_arabic_to_a_redirected_windows_console(tmp_path):
    import os
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "DATABASE_PATH": str(tmp_path / "c.db"), "STORAGE_DIR": str(tmp_path / "f")}
    r = subprocess.run([sys.executable, "scripts/collect.py", "adopt-amendments"], capture_output=True, env=env, cwd=db.Path(__file__).parent.parent)
    assert r.returncode == 0, r.stderr.decode()[-400:]


def test_the_privacy_page_knows_whether_files_are_deleted_automatically(client):
    assert client.get("/api/meta").json()["auto_delete_files"] is False  # خارج الإنتاج لا يعمل الحذف اليومي
