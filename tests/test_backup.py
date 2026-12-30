"""النسخة الاحتياطية: كاملة وقابلة للاستعادة، ولا تُعد ناجحة إن كانت القاعدة تالفة."""
import os
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(tmp_path, *args):
    env = {**os.environ, "DATABASE_PATH": str(tmp_path / "app.db"), "STORAGE_DIR": str(tmp_path / "files")}
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "backup.py"), *args], capture_output=True, text=True, env=env, encoding="utf-8")


def _database(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE t(x)")
    c.executemany("INSERT INTO t VALUES (?)", [("نص" * 500,)] * 200)
    c.commit()
    c.close()


def test_backup_restores_to_the_same_data(tmp_path):
    _database(tmp_path / "app.db")
    (tmp_path / "files" / "1").mkdir(parents=True)
    (tmp_path / "files" / "1" / "k").write_bytes(b"cipher")
    r = _run(tmp_path, str(tmp_path / "out"))
    assert r.returncode == 0, r.stderr
    archive = next((tmp_path / "out").glob("backup-*.tar.gz"))
    with tarfile.open(archive) as t:
        t.extractall(tmp_path / "back", filter="data")
    assert sqlite3.connect(tmp_path / "back" / "app.db").execute("SELECT COUNT(*) FROM t").fetchone()[0] == 200
    assert (tmp_path / "back" / "files" / "1" / "k").read_bytes() == b"cipher"
    assert [p.name for p in (tmp_path / "out").iterdir()] == [archive.name]


def test_damaged_database_is_not_a_successful_backup(tmp_path):
    _database(tmp_path / "app.db")
    raw = bytearray((tmp_path / "app.db").read_bytes())
    raw[4096 * 3:4096 * 6] = b"\xff" * (4096 * 3)
    (tmp_path / "app.db").write_bytes(raw)
    r = _run(tmp_path, str(tmp_path / "out"))
    assert r.returncode != 0 and not list((tmp_path / "out").glob("backup-*"))


def test_missing_database_is_an_error_not_an_empty_backup(tmp_path):
    r = _run(tmp_path, str(tmp_path / "out"))
    assert r.returncode != 0 and not (tmp_path / "app.db").exists()
