"""التشغيل على جهاز المستخدم: لا اتصال خارجي من الواجهة، ولا حدود باقات، ولا فقد لمفاتيح الملفات، ولا توقف استيراد بصفحة معطوبة."""
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

import run_local
from app import collector
from app.config import load_env_file, settings
from tests.conftest import make_user
from tests.test_collection import SYNTH_HTML, add_target, fake

ROOT = Path(__file__).resolve().parent.parent


def test_pages_contact_no_other_host(client):
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "http" not in csp and "microphone=()" in r.headers["Permissions-Policy"]
    for f in [*(ROOT / "static").glob("*.html"), *(ROOT / "static").glob("*.css")]:
        assert not re.search(r"(?:href|src|url|@import)\W{1,3}(?:https?:)?//", f.read_text(encoding="utf-8")), f.name
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "SpeechRecognition" not in js and "getUserMedia" not in js and not re.search(r"fetch\(\W*https?:", js)
    for font in re.findall(r"url\((fonts/[^)]+)\)", (ROOT / "static" / "styles.css").read_text(encoding="utf-8")):
        assert client.get(f"/static/{font}").status_code == 200


def test_personal_use_lifts_plan_limits(client, monkeypatch):
    h, _ = make_user(client)
    body = {"description": "فصلني صاحب العمل بدون سبب وبدون إشعار ولم يدفع لي مستحقاتي"}
    cid = client.post("/api/cases", json=body, headers=h).json()["case"]["id"]
    client.post(f"/api/cases/{cid}/skip-questions", headers=h)
    file = {"file": ("a.txt", "عقد".encode(), "text/plain")}
    assert client.post(f"/api/cases/{cid}/files", files=file, headers=h).status_code == 402
    monkeypatch.setattr(settings, "personal_use", True)
    assert client.post(f"/api/cases/{cid}/files", files=file, headers=h).status_code != 402
    assert all(client.post(f"/api/cases/{cid}/analyze", json={}, headers=h).status_code != 402 for _ in range(5))


def test_env_file_never_overrides_and_ignores_comments(tmp_path, monkeypatch):
    for n in ("SLA_A", "SLA_B", "SLA_C", "SLA_D"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("SLA_A", "from-shell")
    f = tmp_path / ".env"
    f.write_text("# تعليق\nSLA_A=from-file\nSLA_B=dev   # شرح\nSLA_C=     # فارغ\nSLA_D='a # b'\n", encoding="utf-8")
    before = dict(os.environ)
    try:
        load_env_file(f)
        assert (os.environ["SLA_A"], os.environ["SLA_B"], os.environ.get("SLA_C"), os.environ["SLA_D"]) == ("from-shell", "dev", None, "a # b")
    finally:
        os.environ.clear()
        os.environ.update(before)


def test_local_keys_are_created_once_and_never_replaced(tmp_path):
    path = tmp_path / "data" / "local-secrets.json"
    first = run_local.load_keys(path)
    assert run_local.load_keys(path) == first
    path.write_text(json.dumps({"jwt_secret": "x"}), encoding="utf-8")
    with pytest.raises(SystemExit):
        run_local.load_keys(path)
    assert json.loads(path.read_text(encoding="utf-8")) == {"jwt_secret": "x"}
    path.unlink()
    (path.parent / "files").mkdir()
    (path.parent / "files" / "a.enc").write_bytes(b"1")
    with pytest.raises(SystemExit):
        run_local.load_keys(path)


def test_run_local_uses_personal_settings(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("JWT_SECRET", "FILE_ENCRYPTION_KEY", "SEED_DEMO_DATA", "STRICT_SOURCES")}
    env |= {"DATABASE_PATH": str(tmp_path / "d" / "app.db"), "STORAGE_DIR": str(tmp_path / "d" / "files"), "PYTHONPATH": str(ROOT)}
    code = ("import sys, uvicorn, run_local; sys.argv=['x','--no-browser']; seen={}\n"
            "uvicorn.run=lambda app, **k: seen.update(k)\nrun_local.main()\nfrom app.config import settings as s\n"
            "print(seen['host'], s.personal_use, s.strict_sources, s.seed_demo_data, s.api_docs, s.warm_up, len(s.jwt_secret) > 30)")
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    assert out.stdout.strip().splitlines()[-1] == "127.0.0.1 True True False False True True", out.stderr


def test_broken_markup_and_a_failing_page_do_not_stop_the_import(client, monkeypatch):
    assert "النص الأول" in collector.html_to_text("<p>النص الأول</p><![pn x]><p>النص الثاني</p><![endif]>".encode())
    assert "<![" not in collector.html_source(b"a<![if IE]>b<![pn 1]>c")
    urls = [f"https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/00000000-0000-0000-0000-00000000000{i}/1" for i in (7, 8)]
    ids = [add_target(f"نظام اصطناعي للاستيراد {i}", u) for i, u in enumerate(urls)]
    routes = {"*": collector.Resp(404, b"", "text/plain")} | {u: collector.Resp(200, SYNTH_HTML + str(i).encode(), "text/html") for i, u in enumerate(urls)}
    real = collector.authority.read
    monkeypatch.setattr(collector.authority, "read", lambda url, content: 1 / 0 if url == urls[0] else real(url, content))
    collector.fetch_pending(fake(routes), limit=5000, delay=0)
    from app.db import q1
    rows = [q1("SELECT status, last_error, document_id FROM collection_targets WHERE id=?", (i,)) for i in ids]
    assert rows[0]["status"] == "failed" and "ZeroDivisionError" in rows[0]["last_error"]
    assert rows[1]["document_id"]
    issuer = q1("SELECT issuer FROM documents WHERE id=?", (rows[1]["document_id"],))["issuer"]
    assert issuer.endswith("(جهة النشر)") and "المراجع" not in issuer


def test_collect_commands_use_this_computers_keys_and_add_no_demo_data(tmp_path):
    """أمر جمع يُشغّل وحده كان يشفر الأصول بمفتاح مؤقت ويضيف وثائق تجريبية."""
    names = ("JWT_SECRET", "FILE_ENCRYPTION_KEY", "SEED_DEMO_DATA", "STRICT_SOURCES", "ADMIN_EMAIL", "ADMIN_PASSWORD")
    env = {k: v for k, v in os.environ.items() if k not in names}
    env |= {"DATABASE_PATH": str(tmp_path / "d" / "app.db"), "STORAGE_DIR": str(tmp_path / "d" / "files"), "PYTHONUTF8": "1"}
    bundle = tmp_path / "b"
    (bundle / "files").mkdir(parents=True)
    page = "<p>نص الصفحة الرسمية</p>".encode()
    sha = hashlib.sha256(page).hexdigest()
    (bundle / "files" / sha).write_bytes(page)

    def run(*args):
        out = subprocess.run([sys.executable, *args], env=env, capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout.strip().splitlines()[-1])

    assert run("scripts/collect.py", "restore-originals", str(bundle)) == {"readable": 0, "restored": 0, "missing": []}
    con = sqlite3.connect(tmp_path / "d" / "app.db")
    assert con.execute("SELECT (SELECT COUNT(*) FROM documents), (SELECT COUNT(*) FROM users WHERE email LIKE 'demo%')").fetchone() == (0, 0)
    keys = json.loads((tmp_path / "d" / "local-secrets.json").read_text(encoding="utf-8"))

    # أصل محفوظ بمفتاح ضاع، وآخر لا يوجد في الحزمة
    con.execute("PRAGMA foreign_keys=OFF")
    folder = tmp_path / "d" / "files" / "library"
    folder.mkdir(parents=True, exist_ok=True)
    source = con.execute("SELECT id FROM sources LIMIT 1").fetchone()[0]
    for i, digest in ((1, sha), (2, "0" * 64)):
        con.execute("INSERT INTO documents(id, uid, source_id, doc_type, issuer, title) VALUES (?,?,?,'law','جهة',?)", (i, f"u{i}", source, f"وثيقة {i}"))
        con.execute("INSERT INTO document_versions(id, document_id, version_no, full_text, sha256, original_sha256, original_storage) VALUES (?,?,1,'','',?,?)",
                    (i, i, digest, f"library/{digest}.bin"))
        (folder / f"{digest}.bin").write_bytes(Fernet(Fernet.generate_key()).encrypt(page))
    con.commit()
    assert run("scripts/collect.py", "restore-originals", str(bundle)) == {"readable": 0, "restored": 1, "missing": ["وثيقة 2"]}
    assert Fernet(keys["FILE_ENCRYPTION_KEY"].encode()).decrypt((folder / f"{sha}.bin").read_bytes()) == page
    assert run("scripts/collect.py", "restore-originals", str(bundle)) == {"readable": 1, "restored": 0, "missing": ["وثيقة 2"]}


def test_both_requirement_files_install_together():
    def pins(name):
        lines = [line.split("#")[0].split(";")[0].strip() for line in (ROOT / name).read_text(encoding="utf-8").splitlines()]
        return dict(line.split("==") for line in lines if line)
    lock, collect = pins("requirements.lock"), pins("requirements-collect.txt")
    assert all(lock.get(n, v) == v for n, v in collect.items())
