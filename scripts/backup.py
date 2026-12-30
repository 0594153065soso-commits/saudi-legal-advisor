"""نسخ احتياطي متسق لقاعدة البيانات والملفات المشفرة، يُفحص قبل اعتماده.
الاستخدام: python scripts/backup.py ./backups
الاستعادة: انظر docs/guides/deployment-backup.md"""
import os
import sqlite3
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
ROOT = Path(__file__).resolve().parent.parent
try:
    from app import config  # noqa: E402, F401  يقرأ ملف .env نفسه الذي يقرؤه الخادم
except Exception:  # noqa: BLE001  حزم التطبيق غير مثبتة أو إعداد خاطئ: لا حاجة للنسخة بها، وملف .env قُرئ قبلها
    pass


def main() -> None:
    db = Path(os.environ.get("DATABASE_PATH", ROOT / "data" / "app.db"))
    storage = Path(os.environ.get("STORAGE_DIR", ROOT / "data" / "files"))
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "./backups")
    if not db.is_file():
        raise SystemExit(f"لا توجد قاعدة بيانات في {db}")
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    copy, part, final = out / f"app-{stamp}.db", out / f"{stamp}.part", out / f"backup-{stamp}.tar.gz"
    try:
        src, dst = sqlite3.connect(db), sqlite3.connect(copy)
        try:
            src.backup(dst)  # نسخة متسقة أثناء التشغيل
            dst.execute("PRAGMA journal_mode=DELETE")
            state = dst.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            dst.close()
            src.close()
        if state != "ok":
            raise SystemExit(f"قاعدة البيانات تالفة، ولم تُعتمد النسخة: {state[:200]}")
        with tarfile.open(part, "w:gz") as tar:
            tar.add(copy, arcname="app.db")
            if storage.exists():
                tar.add(storage, arcname="files")
        with tarfile.open(part) as tar:  # يقرأ الحزمة كلها، فيظهر أي نقص فيها
            size = sum(1 for _ in tar)
        part.rename(final)
    except sqlite3.DatabaseError as exc:
        raise SystemExit(f"تعذر نسخ قاعدة البيانات، ولم تُعتمد النسخة: {exc}")
    finally:
        copy.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    try:  # يعرف منه المدير عمر آخر نسخة. النسخة صحيحة وإن تعذر التسجيل
        live = sqlite3.connect(db, timeout=10)
        with live:
            live.execute("INSERT INTO audit_log(action, target, details) VALUES ('backup.done', 'database', ?)", (final.name,))
        live.close()
    except sqlite3.DatabaseError as exc:
        print(f"تنبيه: لم يُسجل موعد النسخة في لوحة الإدارة: {exc}", file=sys.stderr)
    print(f"{size} عنصراً، {final.stat().st_size // 1024} ك.ب")
    print(final)  # آخر سطر هو المسار وحده


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    main()
