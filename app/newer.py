"""تعديلات رسمية صدرت ولم يدخل نصها المكتبة بعد. السجل في app/adoptions/newer.json، مأخوذ من صفحات أم القرى.

تنبيه فقط: لا يغير نص مادة ولا حالة نفاذ وثيقة، فذلك لا يكون إلا بموافقة المالك (app/adoption.py). يختفي التنبيه من نفسه
متى حمل نص المكتبة النص الجديد.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import arabic, boe, library

# نوع التغيير: (عبارته بعد بدء العمل به، وقبله)
CHANGES = {"text": ("عُدلت هذه المادة", "ستُعدل هذه المادة"), "paragraph": ("عُدل جزء من هذه المادة", "سيُعدل جزء من هذه المادة"),
           "removed": ("أُلغيت هذه المادة", "ستُلغى هذه المادة"), "added": ("أُضيفت مادة جديدة", "ستُضاف مادة جديدة"),
           "grace": ("صدر قرار يمدد مهلة تخص هذه المادة", "صدر قرار يمدد مهلة تخص هذه المادة"),
           "replaced": ("حل نص جديد محل هذه الوثيقة", "سيحل نص جديد محل هذه الوثيقة")}

# تاريخ محسوب من مدة يذكرها النص، ولم يوجد مصدر رسمي يثبته (start_source فارغ): لا يُقال إن العمل به بدأ أو لم يبدأ
UNVERIFIED = {"replaced": "صدر نص جديد يحل محل هذه الوثيقة", "removed": "صدر نص يلغي هذه المادة"}


def load() -> list[dict]:
    return json.loads((Path(__file__).parent / "adoptions" / "newer.json").read_text(encoding="utf-8"))["entries"]


ENTRIES = load()


def _merged(entry: dict, text: str) -> bool:
    if entry["change"] == "removed":
        return text.strip() == boe.DELETED
    if entry.get("gone"):  # تعديل بحذف عبارة: يُعرف دمجه بغيابها
        return boe.UNMERGED not in text and arabic.normalize(entry["gone"]) not in arabic.normalize(text)
    return arabic.normalize(entry["new_text"]) in arabic.normalize(text)


def _view(entry: dict) -> dict:
    if entry.get("start_source", "") is None:
        started, what = None, UNVERIFIED[entry["change"]]
    else:
        started = not entry["effective_on"] or entry["effective_on"] <= library.now_iso()[:10]
        what = CHANGES[entry["change"]][not started]
    return {**{k: entry[k] for k in ("change", "label", "new_text", "instrument", "published", "effective_on", "source")},
            "what": what, "started": started, "also": []}


def of(url: str | None, label: str, text: str) -> dict | None:
    """ما صدر على مادة ولا يحمله نصها، أحدثه أولاً، أو النص الذي حل أو سيحل محل وثيقتها كلها."""
    mine = [e for e in ENTRIES if url and e["url"] == url and e["label"] in (label, None) and not (e["label"] and _merged(e, text))]
    mine = [_view(e) for e in sorted(mine, key=lambda e: (e["label"] is None, e["published"]), reverse=True)]
    return {**mine[0], "also": mine[1:]} if mine else None


def of_document(url: str | None, articles: list[dict]) -> dict:
    """للوثيقة كلها: ما يخص كل مادة، والمواد المضافة التي لا وجود لها في نص المكتبة، والوثيقة التي حلت محلها."""
    whole = next((_view(e) for e in ENTRIES if url and e["url"] == url and e["label"] is None), None)
    have = {a["label"] for a in articles}
    return {"newer": {} if whole else {a["label"]: n for a in articles if (n := of(url, a["label"], a["text"]))},
            "newer_added": [_view(e) for e in ENTRIES if url and e["url"] == url and e["change"] == "added" and e["label"] not in have],
            "newer_document": whole}


def notice(cited: list[dict]) -> str | None:
    now, later, unsure = set(), set(), set()
    for c in cited:
        n = c.get("newer")
        if n and n["started"] is None:
            unsure.add(f"{c['document_title']}{'' if n['change'] == 'replaced' else ' (' + c['article_label'] + ')'} (قرابة {n['effective_on']})")
        elif n and n["change"] == "replaced" and not n["started"]:
            later.add(f"{c['document_title']} (قرابة {n['effective_on']})")
        elif n:
            now.add(c["document_title"] if n["change"] == "replaced" else f"{c['document_title']} ({c['article_label']})")
    out = []
    if now:
        out.append("صدر على بعض النصوص المستشهد بها تعديل أو نص رسمي جديد لم يدخل نصها هنا بعد: " + "، ".join(sorted(now))
                   + ". التفصيل والرابط الرسمي بجانب كل مادة، فاقرأه قبل أن تبني على النص المعروض.")
    if later:
        out.append("سيحل نص جديد منشور محل: " + "، ".join(sorted(later)) + ". النص المعروض هو المعمول به حتى ذلك الموعد.")
    if unsure:
        out.append("صدر نص رسمي جديد يحل محل أو يلغي: " + "، ".join(sorted(unsure)) + ". التاريخ محسوب من المدة التي يذكرها، ولم نتحقق منه في "
                   "مصدر رسمي، فتأكد من بدء العمل بالجديد قبل أن تبني على النص المعروض.")
    return " ".join(out) or None
