"""المرحلة الثانية: رموز استرداد MFA، حد طلبات مشترك، البحث برقم المادة وسبب الاختيار، استبعاد المستبدل،
سلسلة التعديل، الترقية من قاعدة الإصدار السادس، والنسخ الاحتياطي والاستعادة. كل البيانات اصطناعية."""
import os
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

from app import db, library, security
from app.config import settings
from app.db import q1, tx
from tests.conftest import make_user
from tests.test_mfa import PW, _email, _enable, _step

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ رموز الاسترداد
def test_recovery_codes_issued_once_and_single_use(client):
    h, uid = make_user(client)
    secret = client.post("/api/me/mfa/setup", headers=h).json()["secret"]
    r = client.post("/api/me/mfa/enable", json={"code": security.totp_code(secret, _step())}, headers=h)
    codes = r.json()["recovery_codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    stored = [x["code_hash"] for x in db.rows(db.q("SELECT code_hash FROM mfa_recovery_codes WHERE user_id=?", (uid,)))]
    assert len(stored) == 10 and not any(c.replace("-", "") in "".join(stored) for c in codes), "تُخزن مجزأة لا صريحة"
    h2 = {"Authorization": f"Bearer {r.json()['token']}"}
    email = _email(client, h2)
    ok = client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": codes[0]})
    assert ok.status_code == 200 and "token" in ok.json()
    again = client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": codes[0]})
    assert again.status_code == 401, "الرمز يُستخدم مرة واحدة"
    assert client.get("/api/me", headers=h2).json()["mfa_recovery_codes_left"] == 9
    assert client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": "zzzzz-zzzzz"}).status_code == 401
    assert q1("SELECT COUNT(*) n FROM audit_log WHERE actor_id=? AND action='auth.mfa_recovery_used'", (uid,))["n"] == 1


def test_regenerate_invalidates_old_and_disable_clears(client):
    h, uid = make_user(client)
    secret, st, h2 = _enable(client, h)
    old = q1("SELECT COUNT(*) n FROM mfa_recovery_codes WHERE user_id=?", (uid,))["n"]
    assert old == 10
    bad = client.post("/api/me/mfa/recovery-codes", json={"password": "wrong-pass-1", "code": security.totp_code(secret, st + 1)}, headers=h2)
    assert bad.status_code == 401
    r = client.post("/api/me/mfa/recovery-codes", json={"password": PW, "code": security.totp_code(secret, st + 1)}, headers=h2)
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10
    email = _email(client, h2)
    new_code = r.json()["recovery_codes"][0]
    assert client.post("/api/auth/login", json={"email": email, "password": PW, "mfa_code": new_code}).status_code == 200
    with tx() as c:  # نافذة TOTP ضيقة؛ نعيد ضبط آخر خطوة لاختبار التعطيل برمز صالح الآن
        c.execute("UPDATE users SET mfa_last_step=NULL WHERE id=?", (uid,))
    r = client.post("/api/me/mfa/disable", json={"password": PW, "code": security.totp_code(secret, _step())}, headers=h2)
    assert r.status_code == 200, r.text
    assert q1("SELECT COUNT(*) n FROM mfa_recovery_codes WHERE user_id=?", (uid,))["n"] == 0


# ------------------------------------------------------------------ حد الطلبات المشترك
def test_db_rate_limit_backend_blocks_and_is_shared(client):
    old = (settings.rate_limit_backend, settings.rate_limit_per_minute)
    settings.rate_limit_backend, settings.rate_limit_per_minute = "db", 3
    try:
        security.reset_rate_limits()
        codes = [client.get("/api/glossary").status_code for _ in range(4)]
        assert codes[:3] == [200, 200, 200] and codes[3] == 429
        # العداد في قاعدة البيانات لا في ذاكرة العملية: مسح الذاكرة لا يعيد السماح
        security._hits.clear()
        assert client.get("/api/glossary").status_code == 429
        assert q1("SELECT SUM(hits) n FROM rate_limit_hits")["n"] >= 4
    finally:
        settings.rate_limit_backend, settings.rate_limit_per_minute = old
        security.reset_rate_limits()


# ------------------------------------------------------------------ البحث
def test_search_by_article_number_and_reasons(client):
    d = q1("""SELECT d.title, a.article_no, a.id FROM articles a JOIN documents d ON d.id=a.document_id
              WHERE d.is_demo=1 AND d.domain_code='labor' AND a.article_no>=3 AND a.version_id=d.current_version_id ORDER BY a.article_no LIMIT 1""")
    r = client.get("/api/library/search", params={"q": f"المادة ({d['article_no']}) من نظام العمل"}).json()["results"]
    assert r and r[0]["id"] == d["id"], "طلب مادة بعينها يُرجعها أولاً"
    assert any("رقم المادة المطلوب" in x for x in r[0]["match_reasons"])
    r2 = client.get("/api/library/search", params={"q": "إنهاء عقد العامل"}).json()["results"]
    assert r2 and all(x["match_reasons"] for x in r2), "لكل نتيجة سبب اختيار معروض"


def test_article_ref_parser():
    from app.arabic import parse_article_ref
    ref = parse_article_ref("المادة (12) من نظام الإثبات")
    assert ref["article_no"] == 12 and len(ref["title_hint"]) == 1
    assert parse_article_ref("ما نص الماده الثالثة")["article_no"] == 3
    assert parse_article_ref("مادة ١٥")["article_no"] == 15
    assert parse_article_ref("أريد إخلاء المستأجر") is None


def _approved_doc(title, text):
    rid = q1("SELECT id FROM users WHERE role='admin'")["id"]
    r = library.create_document({"title": title, "doc_type": "law", "issuer": "جهة اصطناعية", "domain_code": "labor", "is_demo": 1}, text, None)
    library.review_version(r["version_id"], rid, True, "اختبار")
    return r["document_id"]


def test_superseded_document_not_used_and_chain_visible(client):
    old = _approved_doc("نظام اصطناعي قديم للقمر", "المادة (1): تختص لجنة القمر الاصطناعية بالنظر في نزاعات القمر.")
    new = _approved_doc("نظام اصطناعي جديد للقمر", "المادة (1): تختص هيئة القمر الاصطناعية بالنظر في نزاعات القمر الحديثة.")
    hits = lambda: {x["document_id"] for x in library.search_articles("نزاعات القمر")}
    assert old in hits()
    with tx() as c:
        c.execute("UPDATE documents SET superseded_by_document_id=? WHERE id=?", (new, old))
    assert old not in hits() and new in hits(), "الوثيقة المستبدلة لا تُستخدم في الإجابة"
    d = client.get(f"/api/library/documents/{new}").json()
    assert any(c["relation"] == "supersedes" and c["id"] == old for c in d["chain"])
    d_old = client.get(f"/api/library/documents/{old}").json()
    assert any(c["relation"] == "superseded_by" and c["id"] == new for c in d_old["chain"])


def test_repealed_by_link_excludes_even_if_status_not_updated(client):
    a = _approved_doc("نظام اصطناعي للنجوم", "المادة (1): تُسجل النجوم الاصطناعية في سجل النجوم.")
    b = _approved_doc("نظام اصطناعي ملغٍ للنجوم", "المادة (1): يُلغى سجل النجوم السابق.")
    with tx() as c:
        c.execute("UPDATE documents SET repealed_by_document_id=? WHERE id=?", (b, a))
    assert a not in {x["document_id"] for x in library.search_articles("سجل النجوم الاصطناعية")}


# ------------------------------------------------------------------ الترقية والنسخ الاحتياطي
def test_upgrade_from_v6_database_keeps_data(tmp_path, monkeypatch):
    v6 = tmp_path / "v6-migrations"
    v6.mkdir()
    for f in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if f.name[:3] <= "004":
            (v6 / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    assert sorted(p.name[:3] for p in v6.glob("*.sql")) == ["001", "002", "003", "004"]
    conn = db.connect(str(tmp_path / "old.db"))
    monkeypatch.setattr(db, "MIGRATIONS_DIR", v6)
    db.migrate(conn)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO plans(code, name_ar) VALUES ('free','مجانية')")
    conn.execute("INSERT INTO users(email, display_name, password_hash, role) VALUES ('u@x.y','u','x','individual')")
    conn.execute("INSERT INTO documents(uid, title, doc_type, issuer) VALUES ('DOC-OLD','وثيقة قديمة','law','جهة')")
    conn.execute("INSERT INTO document_versions(document_id, version_no, full_text, sha256) VALUES (1,1,'المادة (1): نص.','h')")
    conn.execute("INSERT INTO audit_log(actor_id, action, target) VALUES (1,'x','y')")
    conn.commit()
    monkeypatch.setattr(db, "MIGRATIONS_DIR", ROOT / "app" / "migrations")
    applied = db.migrate(conn)
    assert applied == ["005_legal_collection.sql", "006_release_hardening.sql", "007_auto_approval.sql", "008_publisher_name.sql", "009_amended_articles.sql", "010_adopted_articles.sql", "011_accounts_sharing.sql", "012_pilot_feedback.sql", "013_services_guide.sql", "015_named_service_topics.sql"]
    for t, n in (("users", 1), ("documents", 1), ("document_versions", 1), ("audit_log", 1)):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == n, f"فُقدت بيانات {t} عند الترقية"
    assert conn.execute("SELECT doc_class FROM documents").fetchone()[0] == "unclassified"
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_backup_and_restore_roundtrip(tmp_path):
    src_db, storage = tmp_path / "live.db", tmp_path / "files"
    storage.mkdir()
    (storage / "blob.bin").write_bytes(b"encrypted-synthetic")
    conn = db.connect(str(src_db))
    db.migrate(conn)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO users(email, display_name, password_hash, role) VALUES ('b@x.y','b','x','individual')")
    conn.commit()
    env = dict(os.environ, DATABASE_PATH=str(src_db), STORAGE_DIR=str(storage))
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "backup.py"), str(tmp_path / "bk")], env=env, capture_output=True, text=True, check=True)
    archive = Path(out.stdout.strip().splitlines()[-1])
    assert archive.exists()
    conn.execute("DELETE FROM users")  # محاكاة فقد بيانات
    conn.commit()
    conn.close()
    restore = tmp_path / "restore"
    with tarfile.open(archive) as tar:
        tar.extractall(restore, filter="data")
    r = sqlite3.connect(restore / "app.db")
    assert r.execute("SELECT email FROM users").fetchall() == [("b@x.y",)]
    assert r.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert (restore / "files" / "blob.bin").read_bytes() == b"encrypted-synthetic"
    assert {x[0] for x in r.execute("SELECT name FROM schema_migrations")} >= {"006_release_hardening.sql"}


# ------------------------------------------------------------------ بوابة الصلة الموضوعية
def test_topic_gate_rejects_single_generic_or_ambiguous_overlap():
    from app import analysis
    lease = {"text": "يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره كتابة.", "domain_code": "real_estate"}
    employer = {"text": "يلتزم صاحب العمل بدفع أجر العامل في موعده المتفق عليه.", "domain_code": "labor"}
    # سؤال عن عمولة وسيط: «يستحق» كلمة عامة لا تجعل مادة الإيجار ذات صلة
    assert not analysis.topically_relevant("وسيط عقاري يطالبني بعمولة هل يستحقها", lease)
    # «شركة» ملتبسة بين صاحب العمل والشركة التجارية: لا تكفي وحدها
    assert not analysis.topically_relevant("شريكي في الشركة أخذ أموالاً، هل أنا مسؤول عن ديونها", employer)
    # كلمة مميِّزة لمجال المادة تكفي
    assert analysis.topically_relevant("وصلني إنذار إخلاء", lease)
    assert analysis.topically_relevant("الشركة فصلتني وما صرفوا راتبي", employer)


def test_government_only_laws_are_not_cited_for_private_disputes():
    from app import analysis
    rent = "نظام استئجار الدولة للعقار"
    assert not analysis.in_scope("المستأجر لم يدفع إيجار الشقة منذ أربعة أشهر وأريد إخلاءه", rent)
    assert analysis.in_scope("استأجرت وزارة الصحة مبناي ولم تدفع الأجرة", rent)
    assert not analysis.in_scope("فصلتني الشركة بدون إشعار", "نظام الانضباط الوظيفي")
    assert analysis.in_scope("أنا موظف حكومي وصدر علي جزاء", "نظام الانضباط الوظيفي")
    assert analysis.in_scope("فصلتني الشركة بدون إشعار", "نظام العمل")
