"""يكشف ملفات PDF التي قُرئت حروفها خطأً: يرتبها بنسبة الكلمات التي لا ترد في أي نص أُخذ من صفحة (لا من PDF) في المكتبة.

نسبة فوق 2% تستحق قراءة الكلمات نفسها: قد تكون مصطلحات فنية سليمة، وقد تكون كلمات مبدلة الحروف يجب ألا تُستخدم.
التشغيل: DATABASE_PATH=... python scripts/audit_pdf_words.py
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import q  # noqa: E402

PREFIXES = ("وال", "بال", "فال", "كال", "ال", "لل", "و", "ف", "ب", "ل", "ك")


def unknown_words(words: list[str], known: set[str]) -> list[str]:
    return [w for w in words if w not in known and not any(w.startswith(p) and w[len(p):] in known for p in PREFIXES)]


def main() -> None:
    known: set[str] = set()
    pdfs: dict[str, list[str]] = collections.defaultdict(list)
    for r in q("""SELECT d.title, v.original_mime, a.norm_text FROM documents d JOIN articles a ON a.version_id=d.current_version_id
                  JOIN document_versions v ON v.id=d.current_version_id WHERE d.is_demo=0"""):
        words = re.findall("[ء-ي]{2,}", r["norm_text"] or "")
        if r["original_mime"] == "application/pdf":
            pdfs[r["title"]] += words
        else:
            known.update(words)
    rows = []
    for title, words in pdfs.items():
        bad = unknown_words(words, known)
        rows.append((len(bad) / max(1, len(words)), title, [w for w, _ in collections.Counter(bad).most_common(8)]))
    for share, title, sample in sorted(rows, reverse=True):
        print(f"{share:6.1%}  {title[:80]}  {' '.join(sample)}")


if __name__ == "__main__":
    main()
