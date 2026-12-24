"""دمج قرار تعديل نشرته جريدة أم القرى في نص اللائحة التي يعدلها.

يُقرأ القرار بنداً بنداً («4- تعديل المادة (السادسة) لتكون بالنص الآتي: …»). تعديل المادة كلها أو فقرة مرقمة منها يُدمج،
وما عداه (إضافة تعريف، تعديل صدر فقرة، حذف فقرة) يُحجب به نص المادة كما في app/boe.py. القرار الذي فيه بند لا يُعرف
أي مادة يمس لا يُدمج منه شيء، وتبقى اللائحة قيد المراجعة."""
from __future__ import annotations

import re

from . import arabic, boe

_VERB = r"(?:تعديل|حذف|إضافة|إلغاء|استبدال)"
_ITEM = re.compile(rf"^\s*([0-9]{{1,3}})\s*-\s*(?={_VERB}\s)", re.MULTILINE)
_ARTICLE = re.compile(r"المادة\s*(?:\(([^)]{3,40})\)|((?:ال\S+)(?:\s+(?:عشرة?|وال\S+))?))")


def _items(decree: str) -> list[str] | None:
    """بنود التعديل من «أولاً» إلى «ثانياً» في القرار، متسلسلة من 1 بلا نقص."""
    text = re.sub(r"[\u200e\u200f]", "", decree).translate(arabic.ARABIC_DIGITS)
    m = re.search(r"^\s*أول[\u064b]?ا[\u064b]?\s*[:：]\s*(.*?)(?=^\s*ثاني[\u064b]?ا[\u064b]?\s*[:：])", text, re.M | re.S)
    if not m:
        return None
    body, heads = m[1].strip(), []
    for h in _ITEM.finditer(body):
        if int(h[1]) == len(heads) + 1:
            heads.append(h)
    if not heads:
        return [body] if re.match(rf"{_VERB}\s", body) else None
    ends = [h.start() for h in heads[1:]] + [len(body)]
    return [body[h.end():end].strip() for h, end in zip(heads, ends)]


def apply(text: str, decree: str) -> tuple[str, dict] | None:
    """(اللائحة بعد التعديل، إحصاء) أو None إن لم تُعرف كل المواد التي يمسها القرار."""
    items = _items(decree)
    arts = arabic.split_articles(text)
    if not items or not any(a["article_no"] for a in arts):
        return None
    known = {a["label"] for a in arts}
    notes: dict[str, list[str]] = {}
    added: dict[str, str] = {}
    for item in items:
        head = re.split(r"[:：]", item, maxsplit=1)[0]
        named = _ARTICLE.findall(head)
        if re.match(r"إضافة مادة ", item):
            m = re.search(r"ترتيبها \(([^)]+?)\s+مكرر[ةاً]*\)", head)
            n, new = boe._number(m[1]) if m else None, boe._quoted(item)
            if not n or not new or f"المادة ({n})" not in known or f"المادة ({n}) مكرر" in known:
                return None
            added[f"المادة ({n})"] = new[1]
            continue
        n = boe._number(named[0][0] or named[0][1]) if named else None
        if not n or f"المادة ({n})" not in known:
            return None
        notes.setdefault(f"المادة ({n})", []).append("حذفت هذه المادة" if re.fullmatch(r"حذف المادة \([^)]+\)\s*\.?", item) else item)
    stats = {"original": 0, "merged": 0, "deleted": 0, "unmerged": 0, "added": len(added)}
    out = []
    for a in arts:
        if not a["article_no"]:
            out.append(a["text"])
            continue
        mine = notes.get(a["label"], [])
        body, how = boe.merge(a["text"], mine, bool(mine)) if mine else (a["text"], "original")
        stats[how] += 1
        out.append(f"{a['label']}:\n{body}")
        if a["label"] in added:
            out.append(f"{a['label']} مكرر:\n{added[a['label']]}")
    return "\n".join(out), stats
