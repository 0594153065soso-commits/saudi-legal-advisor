"""يحذف ملفات المستخدمين التي انتهت مدة الاحتفاظ بها. شغّله يومياً عبر cron أو مجدول المهام."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, files

db.migrate()
expired = db.q("SELECT id, storage_key FROM user_files WHERE retention_until < ?", (date.today().isoformat(),))
for f in expired:
    files.delete_blob(f["storage_key"])
with db.tx() as c:
    c.executemany("DELETE FROM user_files WHERE id=?", [(f["id"],) for f in expired])
print(f"حُذف {len(expired)} ملفاً منتهي الاحتفاظ")
