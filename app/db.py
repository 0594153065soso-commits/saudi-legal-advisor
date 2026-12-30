"""اتصال قاعدة البيانات وتشغيل الترحيلات."""
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from .config import settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_lock = threading.RLock()
_whole = False  # داخل whole(): لا يثبت tx الداخلي شيئاً وحده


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
        if _whole:
            yield conn
            return
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


@contextmanager
def whole():
    """كل ما يُكتب داخله، ولو عبر tx متعددة، يثبت معاً أو لا يثبت منه شيء."""
    global _whole
    conn = get_conn()
    with _lock:
        conn.execute("BEGIN IMMEDIATE")
        _whole = True
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            _whole = False


def migrate(conn: sqlite3.Connection | None = None) -> list[str]:
    conn = conn or get_conn()
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))")
    applied = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    done = []
    for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if f.name in applied:
            continue
        # الترحيل وسجله معاملة واحدة: انقطاع في منتصفه لا يترك قاعدة لا تفتح
        # والسجل أولاً: خادمان بدآ معاً يفوز أحدهما، ويجد الآخر الترحيل مطبقاً
        try:
            conn.executescript(f"BEGIN IMMEDIATE;\nINSERT INTO schema_migrations(name) VALUES ('{f.name}');\n{f.read_text(encoding='utf-8')}\n;COMMIT;")
        except sqlite3.Error as exc:
            conn.rollback()
            if isinstance(exc, sqlite3.IntegrityError) and conn.execute("SELECT 1 FROM schema_migrations WHERE name=?", (f.name,)).fetchone():
                continue
            raise
        done.append(f.name)
    conn.commit()
    return done


def rollback(name: str, conn: sqlite3.Connection | None = None) -> None:
    """يتراجع عن ترحيل واحد (الأخير فقط) بملف down المقابل. الترحيلات 001 و002 لا تراجع لها: الاستعادة من نسخة احتياطية."""
    conn = conn or get_conn()
    applied = [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
    if not applied or applied[-1] != name:
        raise ValueError("يمكن التراجع عن آخر ترحيل مطبق فقط")
    down = MIGRATIONS_DIR / "down" / name
    if not down.exists():
        raise ValueError("لا يوجد ملف تراجع لهذا الترحيل؛ استعد من نسخة احتياطية")
    try:
        conn.executescript(f"BEGIN IMMEDIATE;\n{down.read_text(encoding='utf-8')}\n;DELETE FROM schema_migrations WHERE name='{name}';\nCOMMIT;")
    except sqlite3.Error:
        conn.rollback()
        raise


def q(sql: str, params=()) -> list[sqlite3.Row]:
    with _lock:
        return get_conn().execute(sql, params).fetchall()


def q1(sql: str, params=()):
    with _lock:
        return get_conn().execute(sql, params).fetchone()


def rows(rs) -> list[dict]:
    return [dict(r) for r in rs]
