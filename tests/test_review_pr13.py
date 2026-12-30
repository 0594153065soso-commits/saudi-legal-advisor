"""ملاحظات المراجعة المستقلة على الطلب 13: كل اختبار هنا أعاد إنتاج عيب قبل إصلاحه."""
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import adoption, analysis, arabic, db, legal_registry, security
from app.config import settings
from app.main import app
from tests.conftest import analyze, new_case
from tests.test_monitoring import share_link


def codes(text):
    return [d["code"] for d in analysis.classify(text)]


# ---------- تسجيل الأخطاء لا يوقف الخادم
def test_a_locked_database_does_not_freeze_the_server_while_logging_an_error(client, monkeypatch):
    from app.routers import cases
    monkeypatch.setattr(cases, "q1", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    lock = sqlite3.connect(settings.db_path)
    lock.execute("BEGIN IMMEDIATE")
    try:
        t = time.monotonic()
        assert TestClient(app, raise_server_exceptions=False).get(share_link()).status_code == 500
        assert time.monotonic() - t < 1.5
    finally:
        lock.rollback()
        lock.close()
        security.flush_background_audit()


# ---------- الدين بين الأفراد
@pytest.mark.parametrize("text", [
    "كفلت صديقي في سلفة للبنك وهرب",
    "استلفت مبلغ وما سددت للبنك ورفعوا علي قضية",
    "استلفت من الاهلي قرض شخصي",
    "سلفة نقدية من بطاقتي البنكية",
    "الشهر الجاري خصموا سلفة مع رسوم بنكية وفايدة قرض",
])
def test_a_lender_in_any_form_keeps_banking(client, text):
    assert "banking" in codes(text)


def test_a_lender_named_only_by_its_name_is_still_a_lender():
    for text in ("كفلت زميلي في سلفة من الراجحي", "زوجي استلف باسمي قرض من ساب", "قريبي استلف من شركة تقسيط باسمي قرض",
                 "سلفة على الراتب والحساب الجاري في ساب", "سلفة على الحساب الجاري"):
        assert "banking" not in analysis._personal_debt_excludes(arabic.normalize(text)), text


def test_a_shared_venture_is_not_a_plain_loan():
    assert "commerce" not in analysis._personal_debt_excludes(arabic.normalize("سلفت صديقي راس مال لمشروع بنسبة من الارباح والمضاربة"))


@pytest.mark.parametrize("text", ["سلفت شريكي في المحل مبلغ لشراء بضاعة", "دفعت ثمن البضاعة مقدما سلفا لصاحب المصنع", "سلفت صديقي فاتورة للمورد"])
def test_trade_between_people_keeps_commerce(client, text):
    assert "commerce" in codes(text)


@pytest.mark.parametrize("text", ["اخذت السلفة من زميلي بتحويل بنكي", "قرض حسن حوالة بنكية"])
def test_other_words_for_a_personal_loan(client, text):
    assert "banking" not in codes(text)


# ---------- إخفاء الجوال
@pytest.mark.parametrize("s", ["سلفته في 10-5-2024 1500 ريال", "وقعت العقد في 05-10-2024 10 شهور", "في 2024-05-10 1200 ريال", "في 05-2024 1500 ريال", "شهر 05 1446 2500 ريال", "في 05-1398 1500 ريال", "سداد 10-5-2024 10-6-2024",
                               "في 5-5-2024 1500 ريال", "المبلغ 551234567 ريال", "رواتب 4000 4000 4000 ريال",
                               "عن الاعوام 2022 2023 2024", "عقود 2023-2024-2025"])
def test_dates_beside_amounts_stay_readable(s):
    assert arabic.mask_pii(s) == s


@pytest.mark.parametrize("s", ["055.123.4567", "(055) 1234567", "05 5123 4567", "+966-55-123-4567", "+966 (0)55 123 4567", "0551234567", "٠٥٥ ١٢٣ ٤٥٦٧", "5 0551234567", "0 5 5 1 2 3 4 5 6 7", "0 55 123 4567", "05 51234567",
                               "05-51234567", "05 512 34567", "05 51 23 45 67", "+966 5 5123 4567", "0-5-5-1-2-3-4-5-6-7", "055 - 123 - 4567",
                               "055/123/4567", "055  123  4567", "+966 (55) 1234567"])
def test_real_phone_layouts_are_masked(s):
    out = arabic.mask_pii(f"جوالي {s} شكراً")
    assert "[جوال مخفي]" in out and not any(c.isdigit() for c in out.replace("5 [", "["))


def test_a_phone_without_its_zero_is_masked_when_named():
    assert "551234567" not in arabic.mask_pii("جوال المدير 551234567")
    assert "551234567" not in arabic.mask_pii("رقم جواله 551234567 ولا يرد") and "551234567" not in arabic.mask_pii("واتساب: 55 123 4567")


@pytest.mark.parametrize("s", ["4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111", "3782 822463 10005"])
def test_card_numbers_are_masked(s):
    assert arabic.mask_pii(f"بطاقتي {s} انتهت") == "بطاقتي [رقم بطاقة/حساب مخفي] انتهت"


# ---------- التقرير المشترك
def test_a_shared_report_is_the_same_whichever_side_owns_it(client, user):
    h, _ = user
    seen = []
    for role in analysis.ROLES["labor"]:
        cid = new_case(client, h, "فصلني صاحب العمل دون سبب ولم يدفع راتبي الأخير", "labor")
        with db.tx() as c:
            c.execute("UPDATE cases SET user_role=?, user_role_source='user' WHERE id=?", (role, cid))
        aid = analyze(client, h, cid)["analysis_id"]
        tok = client.post(f"/api/analyses/{aid}/share", headers=h).json()["token"]
        groups = client.get(f"/api/shared/{tok}").json()["result"]["parties"]["groups"]
        assert all(g["rights"] or g["obligations"] for g in groups)
        seen.append([g["party"] for g in groups])
    assert seen[0] and all(s == seen[0] for s in seen)


# ---------- البدائل
def test_an_activated_swap_names_its_replacement_everywhere():
    s = {"url": "old", "on": "2027-01-02", "by_urls": ["new"], "proof": "دليل", "start_source": "https://www.uqn.gov.sa/x"}
    out, starts, warned, by = {}, {}, set(), {}
    legal_registry.apply_swaps({"approved_on": "2026-12-31", "swaps": [s]}, out, starts, warned, by)
    assert by == {"old": ("new", "https://www.uqn.gov.sa/x")}


@pytest.mark.parametrize("source", ["نعم", "http://laws.boe.gov.sa/x", "https://example.com/x", "https://laws.boe.gov.sa.evil.com/x"])
def test_a_replacement_date_needs_an_official_link(client, source):
    batch = {"articles": [], "replaced": [{"law": "نظام", "url": "https://x/none", "by_url": "https://x/new", "start_source": source}]}
    with pytest.raises(adoption.Mismatch):
        adoption.plan(batch)
    out = {}
    s = {"url": "old", "on": "2027-01-02", "by_urls": ["new"], "proof": "دليل", "start_source": source}
    legal_registry.apply_swaps({"approved_on": "2026-12-31", "swaps": [s]}, out, {}, set(), {})
    assert not out


def test_a_replaced_law_whose_successor_is_not_in_the_library_is_reported(client):
    from tests.test_adoption import collect
    from tests.test_boe import item
    url = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/00000000-0000-0000-0000-0000000000d1/1"
    collect("نظام اصطناعي بلا بديل", url, [item("المادة الأولى", "نص.")])
    entry = {"law": "نظام اصطناعي بلا بديل", "url": url, "by_url": "https://uqn.gov.sa/none", "start_source": "https://uqn.gov.sa/src", "evidence": "دليل"}
    assert adoption.plan({"articles": [], "replaced": [entry]})["without_replacement"] == ["نظام اصطناعي بلا بديل"]


# ---------- الترحيلات
def test_a_failed_rollback_leaves_the_database_as_it_was(tmp_path, monkeypatch):
    (tmp_path / "m" / "down").mkdir(parents=True)
    (tmp_path / "m" / "001_a.sql").write_text("CREATE TABLE a(x); CREATE TABLE b(x);")
    (tmp_path / "m" / "down" / "001_a.sql").write_text("DROP TABLE a; DROP TABLE missing;")
    monkeypatch.setattr(db, "MIGRATIONS_DIR", tmp_path / "m")
    conn = db.connect(str(tmp_path / "r.db"))
    db.migrate(conn)
    with pytest.raises(sqlite3.Error):
        db.rollback("001_a.sql", conn)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert {"a", "b"} <= names and conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1


def test_two_servers_starting_together_both_migrate_cleanly(tmp_path):
    path = str(tmp_path / "two.db")
    conns = [db.connect(path) for _ in range(4)]
    gate = threading.Barrier(4)

    def go(conn):
        gate.wait()
        db.migrate(conn)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(go, conns))
    n = len(list(db.MIGRATIONS_DIR.glob("*.sql")))
    assert conns[0].execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == n


# ---------- أدوات سطر الأوامر
def test_backup_reads_the_same_settings_file_as_the_server(tmp_path):
    data = tmp_path / "real.db"
    sqlite3.connect(data).execute("CREATE TABLE t(x)").connection.close()
    (tmp_path / "prod.env").write_text(f"DATABASE_PATH={data}\nSTORAGE_DIR={tmp_path / 'files'}\n", encoding="utf-8")
    import os
    from app.config import BASE_DIR as settings_root
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_PATH", "STORAGE_DIR")} | {"ENV_FILE": str(tmp_path / "prod.env")}
    r = subprocess.run([sys.executable, str(settings_root / "scripts/backup.py"), str(tmp_path / "out")], env=env, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert list((tmp_path / "out").glob("backup-*.tar.gz"))


def test_backup_needs_neither_the_app_packages_nor_valid_settings(tmp_path):
    """النسخة الاحتياطية تعمل ببايثون الجهاز وحده، ولا يمنعها إعداد خاطئ."""
    import os
    data = tmp_path / "real.db"
    sqlite3.connect(data).execute("CREATE TABLE t(x)").connection.close()
    base = {k: v for k, v in os.environ.items() if k != "FILE_ENCRYPTION_KEY"} | {"DATABASE_PATH": str(data), "STORAGE_DIR": str(tmp_path / "files")}
    for i, (flags, extra) in enumerate([(["-S"], {}), ([], {"MAX_UPLOAD_MB": "كثير"})]):  # -S: بلا الحزم المثبتة
        out = tmp_path / f"out{i}"
        r = subprocess.run([sys.executable, *flags, "scripts/backup.py", str(out)], env=base | extra, capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, r.stderr
        assert list(out.glob("backup-*.tar.gz"))


def test_migrate_script_prints_arabic_on_a_legacy_console(tmp_path):
    import os
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "DATABASE_PATH": str(tmp_path / "x.db")}
    r = subprocess.run([sys.executable, "scripts/migrate.py", "status"], env=env, capture_output=True)
    assert r.returncode == 0, r.stderr[-300:]
