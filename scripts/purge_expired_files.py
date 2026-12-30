"""يحذف ملفات المستخدمين التي انتهت مدة الاحتفاظ بها. الخادم يشغّله يومياً في الإنتاج؛ هذا الأمر للتشغيل اليدوي."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, files

db.migrate()
print(f"حُذف {files.purge_expired()} ملفاً منتهي الاحتفاظ")
