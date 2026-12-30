"""إدارة ترحيلات قاعدة البيانات.
  python scripts/migrate.py status
  python scripts/migrate.py up
  python scripts/migrate.py down <name> --i-have-a-backup     (آخر ترحيل فقط؛ خذ نسخة: python scripts/backup.py)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import db  # noqa: E402


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    conn = db.get_conn()
    if cmd == "up":
        print("طُبق:", db.migrate(conn) or "لا جديد")
    elif cmd == "down":
        if len(argv) < 3 or "--i-have-a-backup" not in argv:
            print("الاستخدام: down <name> --i-have-a-backup")
            return 2
        db.rollback(argv[2], conn)
        print("تم التراجع عن", argv[2])
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))")
    applied = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    for f in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        down = "له تراجع" if (db.MIGRATIONS_DIR / "down" / f.name).exists() else "استعادة من نسخة فقط"
        print(("✓ " if f.name in applied else "○ ") + f.name + " — " + down)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv))
