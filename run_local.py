"""تشغيل المنصة على جهازك وحدك: http://localhost:8000 — لا يصل إليها جهاز آخر، ولا حدود باقات، ولا اتصال بخدمة خارجية.

    python run_local.py [--port 8000] [--no-browser]

المفاتيح تُحفظ في data/local-secrets.json على جهازك. احتفظ به مع مجلد data: بدونه لا تُفتح الملفات التي رفعتها.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAMES = ("JWT_SECRET", "FILE_ENCRYPTION_KEY")


def load_keys(path: Path) -> dict[str, str]:
    """مفاتيح الجهاز، تُنشأ في أول تشغيل. ملف موجود لا يُستبدل أبداً، ولو تعذرت قراءته: استبداله يُفقد الملفات المرفوعة."""
    if path.exists():
        saved = {str(k).upper(): v for k, v in json.loads(path.read_text(encoding="utf-8-sig")).items()}
        missing = [n for n in NAMES if not saved.get(n)]
        if missing:
            raise SystemExit(f"{path}: لا يحتوي {'، '.join(missing)}. لم يتغير الملف، ولن يُنشأ مفتاح جديد كي لا تفقد ملفاتك المرفوعة.")
        return {n: saved[n] for n in NAMES}
    if (path.parent / "files").is_dir() and any((path.parent / "files").iterdir()):
        raise SystemExit(f"توجد ملفات في {path.parent / 'files'} بلا ملف مفاتيحها {path.name}. أعده إلى مكانه، أو انقل تلك الملفات.")
    from cryptography.fernet import Fernet
    keys = {"JWT_SECRET": secrets.token_urlsafe(48), "FILE_ENCRYPTION_KEY": Fernet.generate_key().decode()}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(keys, indent=1), encoding="utf-8")
    return keys


def apply_local_settings() -> None:
    """إعدادات هذا الجهاز ومفاتيحه. تستعملها أوامر الجمع أيضاً، وإلا شُفّرت الملفات بمفتاح مؤقت لا يُفتح بعدها."""
    from app import config  # يقرأ .env أولاً، فما فيه مقدم على ما يلي
    data = Path(os.environ.get("DATABASE_PATH", ROOT / "data" / "app.db")).resolve().parent
    defaults = {"PERSONAL_USE": "true", "API_DOCS": "false", "WARM_UP": "true", "STRICT_SOURCES": "true", "SEED_DEMO_DATA": "false"}
    if not all(os.environ.get(n) for n in NAMES):
        defaults |= load_keys(data / "local-secrets.json")
    for name, value in defaults.items():
        os.environ.setdefault(name, value)
    config.settings.__init__()  # الإعدادات نفسها بعد اكتمال المتغيرات


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = argparse.ArgumentParser()
    args.add_argument("--port", type=int, default=8000)
    args.add_argument("--no-browser", action="store_true")
    opts = args.parse_args()
    os.chdir(ROOT)
    apply_local_settings()
    from app.main import app
    import uvicorn
    url = f"http://localhost:{opts.port}"
    print(f"المنصة تعمل على {url} — أغلق هذه النافذة لإيقافها.")
    if not opts.no_browser:
        threading.Timer(3, webbrowser.open, (url,)).start()
    uvicorn.run(app, host="127.0.0.1", port=opts.port, log_level="warning")


if __name__ == "__main__":
    main()
