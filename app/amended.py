"""المواد المعدلة التي لم يُدمج تعديلها: نصها القديم وبجانبه نص التعديل، كما وردا في الصفحة الرسمية.

للاطلاع فقط. لا تدخل في بحث الإجابات ولا في الاستشهاد، لأن النص القديم وحده ليس النص النافذ.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from . import arabic, boe, library
from .db import q, rows, tx

NEAR = 0.4   # نصيب كلمات السؤال (موزونة بندرتها) الذي يكفي لعرض مادة
MOST = 3


def store(version_id: int, html: bytes) -> int:
    found = boe.amended(html)
    with tx() as c:
        for a in found:
            c.execute("INSERT OR REPLACE INTO amended_articles(version_id, label, old_text, notes) VALUES (?,?,?,?)",
                      (version_id, a["label"], a["old_text"], json.dumps(a["notes"], ensure_ascii=False)))
    return len(found)


def fill(bundle_dirs: list[Path], read: Callable[[int], tuple[dict, bytes]] = library.read_original) -> dict:
    """يملأ ما جُمع قبل وجود هذا الجدول، من الأصل المحفوظ أو من ملفات الحزمة. الملف يُعرف ببصمته فلا يحل غيره محله."""
    out = {"documents": 0, "articles": 0, "no_original": []}
    todo = q("""SELECT DISTINCT v.id, v.original_sha256 sha, d.title FROM articles a JOIN document_versions v ON v.id=a.version_id
                JOIN documents d ON d.id=v.document_id
                WHERE a.text LIKE ? AND v.extraction_method='boe-html' AND v.id NOT IN (SELECT version_id FROM amended_articles)""", (f"%{boe.UNMERGED}%",))
    for v in todo:
        data = next((p.read_bytes() for d in bundle_dirs if (p := Path(d) / "files" / str(v["sha"])).is_file()), None)
        if data is None or hashlib.sha256(data).hexdigest() != v["sha"]:
            try:
                data = read(v["id"])[1]
            except Exception:  # الأصل مفقود أو مشفر بمفتاح آخر: تبقى المادة محجوبة كما كانت
                out["no_original"].append(v["title"])
                continue
        n = store(v["id"], data)
        out["documents"] += n > 0
        out["articles"] += n
    return out


def _row(r: dict) -> dict:
    return {**r, "notes": json.loads(r["notes"])}


def of_version(version_id: int) -> dict[str, dict]:
    return {r["label"]: _row(r) for r in rows(q("SELECT label, old_text, notes FROM amended_articles WHERE version_id=?", (version_id,)))}


def titles() -> set[str]:
    return {r["title"] for r in q("SELECT DISTINCT d.title FROM amended_articles m JOIN documents d ON d.current_version_id=m.version_id")}


def related(question: str, laws: set[str], org_id: int | None = None) -> list[dict]:
    """مواد معدلة في الأنظمة التي يخصها السؤال، يشترك نصها أو تعديلها مع كلماته. تُعرض منفصلة عن النتائج."""
    if not laws:
        return []
    found = [_row(r) for r in rows(q(f"""SELECT m.label, m.old_text, m.notes, d.id document_id, d.title, d.official_url, a.id article_id
        FROM amended_articles m JOIN documents d ON d.current_version_id=m.version_id
        JOIN articles a ON a.version_id=m.version_id AND a.label=m.label
        WHERE d.is_enabled=1 AND (d.org_id IS NULL OR d.org_id=?) AND d.title IN ({",".join("?" * len(laws))})""", (org_id or -1, *laws)))]
    asked = set(arabic.tokens(question)) - arabic.QUERY_FILLER
    words = [set(arabic.tokens(" ".join([r["old_text"], *r["notes"]]))) for r in found]
    df = Counter(w for ws in words for w in ws)
    weight = {w: math.log(1 + (len(found) + 1) / (df[w] + 1)) for w in asked}
    total = sum(weight.values()) or 1.0
    scored = sorted(((sum(weight[w] for w in asked & ws) / total, len(asked & ws), i) for i, ws in enumerate(words)), reverse=True)
    return [found[i] for score, shared, i in scored if score >= NEAR and shared > 1][:MOST]
