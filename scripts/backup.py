"""نسخ احتياطي متسق لقاعدة البيانات والملفات المشفرة.
الاستخدام: python scripts/backup.py ./backups
الاستعادة: انظر docs/guides/deployment-backup.md"""
import os
import sqlite3
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

db = os.environ.get("DATABASE_PATH", "./data/app.db")
storage = os.environ.get("STORAGE_DIR", "./data/files")
out = Path(sys.argv[1] if len(sys.argv) > 1 else "./backups")
out.mkdir(parents=True, exist_ok=True)
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
db_copy = out / f"app-{stamp}.db"
src = sqlite3.connect(db)
dst = sqlite3.connect(db_copy)
src.backup(dst)  # نسخة متسقة أثناء التشغيل
dst.execute("PRAGMA integrity_check")
dst.close(); src.close()
with tarfile.open(out / f"backup-{stamp}.tar.gz", "w:gz") as tar:
    tar.add(db_copy, arcname="app.db")
    if Path(storage).exists():
        tar.add(storage, arcname="files")
db_copy.unlink()
print(out / f"backup-{stamp}.tar.gz")
