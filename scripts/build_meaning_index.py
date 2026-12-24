"""يحسب أرقام معنى المواد المعتمدة على الجهاز نفسه (نحو 4 دقائق لـ 18 ألف مادة أول مرة، ثم الجديد وحده). شغّله بعد استيراد المكتبة.

DATABASE_PATH=... STORAGE_DIR=... python scripts/build_meaning_index.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import library, meaning  # noqa: E402


def main() -> None:
    articles = [(title, text) for _, title, text in library.current_articles()]
    done = meaning.build(articles, lambda n, total: print(f"{n} من {total}", flush=True))
    print(f"المواد {len(articles)}، حُسب منها الآن {done}. الملف: {meaning.vectors_path()}")


if __name__ == "__main__":
    main()
