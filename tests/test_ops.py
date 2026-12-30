"""المرحلة 1: فحص الأسرار، حجب الرموز في السجلات، التراجع عن الترحيلات، والاعتماديات المثبتة."""
import logging
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import db
from app.main import RedactSecretsFilter

ROOT = Path(__file__).resolve().parent.parent


def _run_scanner(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "check_secrets.py"), str(path)], capture_output=True, text=True)


def test_repository_has_no_secrets():
    r = _run_scanner(ROOT)
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("content", [
    "ANTHROPIC_API_KEY=sk-ant-api03-" + "x" * 40,
    "JWT_SECRET=" + "z" * 40,
    "-----BEGIN RSA PRIVATE KEY-----",
    "ADMIN_PASSWORD=SuperSecret123",
])
def test_scanner_detects_planted_secret_without_printing_it(tmp_path, content):
    (tmp_path / "config.py").write_text(content + "\n", encoding="utf-8")
    r = _run_scanner(tmp_path)
    assert r.returncode == 1
    assert "config.py:1" in r.stdout
    secret_part = content.split("=")[-1]
    assert secret_part not in r.stdout, "يجب ألا يطبع الفاحص قيمة السر"


def test_scanner_flags_tracked_env_file(tmp_path):
    (tmp_path / ".env").write_text("X=1\n", encoding="utf-8")
    assert _run_scanner(tmp_path).returncode == 1


def test_access_log_redacts_share_tokens():
    f = RedactSecretsFilter()
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4", "GET", "/api/shared/eyJhbGciOi.secret.sig", "1.1", 200), None)
    f.filter(rec)
    msg = rec.getMessage()
    assert "eyJhbGciOi" not in msg and "[محجوب]" in msg
    rec2 = logging.LogRecord("sla", logging.INFO, "", 0, "GET /x?token=abc123&y=1", None, None)
    f.filter(rec2)
    assert "abc123" not in rec2.getMessage()


def test_migrations_apply_rollback_and_reapply(tmp_path):
    conn = db.connect(str(tmp_path / "m.db"))
    db.migrate(conn)
    cols = lambda t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
    assert "mfa_enabled" in cols("users") and "original_sha256" in cols("document_versions")
    conn.execute("PRAGMA foreign_keys = OFF")  # قاعدة فارغة بلا باقات مزروعة؛ يكفي صف مستخدم لاختبار بقاء البيانات
    conn.execute("INSERT INTO users(email, display_name, password_hash, role) VALUES ('a@b.c','a','x','individual')")
    conn.commit()
    with pytest.raises(ValueError):
        db.rollback("003_party_roles.sql", conn)  # ليس الأخير
    db.rollback("015_named_service_topics.sql", conn)
    db.rollback("013_services_guide.sql", conn)
    db.rollback("012_pilot_feedback.sql", conn)
    db.rollback("011_accounts_sharing.sql", conn)
    assert "token_version" not in cols("users") and "share_version" not in cols("analyses")
    db.rollback("010_adopted_articles.sql", conn)
    db.rollback("009_amended_articles.sql", conn)
    db.rollback("008_publisher_name.sql", conn)
    db.rollback("007_auto_approval.sql", conn)
    assert "approval_mode" not in cols("documents")
    db.rollback("006_release_hardening.sql", conn)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='mfa_recovery_codes'").fetchone()[0] == 0
    db.rollback("005_legal_collection.sql", conn)
    assert "doc_class" not in cols("documents") and "terms_url" not in cols("sources")
    db.rollback("004_library_governance.sql", conn)
    assert "mfa_enabled" not in cols("users")
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1, "التراجع لا يحذف بيانات المستخدمين"
    db.rollback("003_party_roles.sql", conn)
    assert "user_role" not in cols("cases")
    with pytest.raises(ValueError):
        db.rollback("002_review_fixes.sql", conn)  # لا ملف تراجع: الاستعادة من نسخة
    assert db.migrate(conn) == ["003_party_roles.sql", "004_library_governance.sql", "005_legal_collection.sql", "006_release_hardening.sql", "007_auto_approval.sql", "008_publisher_name.sql", "009_amended_articles.sql", "010_adopted_articles.sql", "011_accounts_sharing.sql", "012_pilot_feedback.sql", "013_services_guide.sql", "015_named_service_topics.sql"]
    assert "mfa_enabled" in cols("users") and "doc_class" in cols("documents")


def test_direct_dependencies_are_pinned():
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            assert "==" in line, f"اعتمادية غير مثبتة: {line}"
    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    assert "fastapi==" in lock and "starlette==" in lock


@pytest.mark.parametrize("flag", ["--help", "-h", "help"])
def test_collect_help_exits_cleanly_and_touches_no_database(flag, tmp_path):
    import os
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "collect.py"), flag], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "DATABASE_PATH": str(tmp_path / "x.db"), "STORAGE_DIR": str(tmp_path / "f"), "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0 and "import-bundle" in r.stdout
    assert not (tmp_path / "x.db").exists()


def test_home_page_answers_head_for_uptime_monitors(client):
    r = client.head("/")
    assert r.status_code == 200 and not r.content
