"""اتصال قاعدة البيانات وتشغيل الترحيلات."""
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from .config import settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_lock = threading.RLock()


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or settings.db_path
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL") if path != ":memory:" else None
    return conn


_conn: sqlite3.Connection | None = None


def get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = connect()
    return _conn


def reset_conn(path: str | None = None) -> sqlite3.Connection:
    """للاختبارات: يفتح اتصالاً جديداً."""
    global _conn
    if _conn is not None:
        _conn.close()
    _conn = connect(path)
    return _conn


@contextmanager
def tx():
    conn = get_conn()
    with _lock:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def migrate(conn: sqlite3.Connection | None = None) -> list[str]:
    conn = conn or get_conn()
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))")
    applied = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    done = []
    for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if f.name in applied:
            continue
        conn.executescript(f.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_migrations(name) VALUES (?)", (f.name,))
        done.append(f.name)
    conn.commit()
    return done


def q(sql: str, params=()) -> list[sqlite3.Row]:
    with _lock:
        return get_conn().execute(sql, params).fetchall()


def q1(sql: str, params=()):
    with _lock:
        return get_conn().execute(sql, params).fetchone()


def rows(rs) -> list[dict]:
    return [dict(r) for r in rs]
