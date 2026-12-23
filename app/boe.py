"""صفحات هيئة الخبراء: متن المادة المعدلة فيها هو نصها الأصلي، والنص المعدل في نافذة «تعديلات المادة».

فلا يؤخذ متن مادة معدلة على أنه نصها الحالي. يُدمج التعديل فقط إذا كان آخر تعديل فيها استبدالاً صريحاً للمادة كلها
(أو إلغاء لها)، وإلا يُحجب نصها ويُكتب مكانه UNMERGED. الملف الأصلي المحفوظ يبقى فيه كل شيء.
"""
import re
from html.parser import HTMLParser

from . import arabic

UNMERGED = "(عُدلت هذه المادة ولم يُدمج تعديلها آلياً؛ راجع نصها في الصفحة الرسمية)"
DELETED = "(ملغاة)"

_VOID = {"br", "img", "input", "meta", "link", "hr", "source"}
_HARAKAT = re.compile(r"[\u064b-\u0652\u0640]")
_QUOTES = "\"“”«»"
# ما يدل على أن التعديل يمس جزءاً من المادة أو أكثر من مادة
_PARTIAL = re.compile(r"الفقر|فقرة|البند|بند |عجز|صدر هذه|مطلع|إضافة|اضافة|كلمة|كلمتي|عبارة|عبارتي|المواد \(|المادتين|المواد:|جدول")
_REPLACE = re.compile(r"(?:بالنص|النص) (?:الآتي|التالي)(?: محله)?\s*[:：]?\s*")
_DELETE = re.compile(r"^[\s\-–•]*(?:ألغيت هذه المادة|تم إلغاء هذه المادة|حذفت هذه المادة)")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack: list[tuple[str, str | None]] = []
        self.items: list[dict] = []
        self.counters: list[int] = []  # ترقيم القوائم المرقمة، فهو من المتصفح لا من النص

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            if tag == "br":
                self.handle_data("\n")
            return
        cls = dict(attrs).get("class") or ""
        kind = None
        if cls.startswith("article_item_popup"):
            kind = "popup"
            if self.items:
                self.items[-1]["amendments"].append("")
        elif cls.startswith("article_item"):
            kind = "item"
            self.items.append({"title": "", "body": "", "amendments": [], "changed": "changed-article" in cls})
        elif tag == "h3":
            kind = "h3"
        elif "HTMLContainer" in cls:
            kind = "html"
        elif tag == "ol":
            self.counters.append(int(dict(attrs).get("start") or 1))
        elif tag == "li" and self.stack and self.stack[-1][0] == "ol" and self.counters:
            self.handle_data(f"\n{self.counters[-1]}- ")
            self.counters[-1] += 1
        elif tag in ("p", "div", "li"):
            self.handle_data("\n")
        self.stack.append((tag, kind))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                if tag == "ol" and self.counters:
                    self.counters.pop()
                del self.stack[i:]
                return

    def handle_data(self, data):
        kinds = [k for _, k in self.stack if k]
        if not self.items or "item" not in kinds:
            return
        item = self.items[-1]
        if "popup" in kinds:
            if "html" in kinds and item["amendments"]:
                item["amendments"][-1] += data
        elif "h3" in kinds:
            item["title"] += data + "\n"
        elif "html" in kinds:
            item["body"] += data


def _clean(text: str) -> str:
    text = re.sub(r"[ \t\xa0\u200f\u200e]+", " ", text)
    return re.sub(r" ?\n[\n ]*", "\n", text).strip()


def _year(amendment: str) -> int:
    years = [int(y) for y in re.findall(r"(1[34]\d\d) ?هـ?", amendment) + re.findall(r"(1[34]\d\d)/\d", amendment)]
    return max(years, default=0)


def merge(body: str, amendments: list[str], changed: bool) -> tuple[str, str]:
    """(نص المادة، نتيجته): original لم تعدل، merged دُمج آخر استبدال كامل، deleted ألغيت، unmerged تعذر الدمج."""
    if not changed and not amendments:
        return _clean(body), "original"
    if not amendments:
        return UNMERGED, "unmerged"
    last = _clean(amendments[-1])
    if _year(last) < max(_year(a) for a in amendments):
        return UNMERGED, "unmerged"
    plain = _HARAKAT.sub("", last)
    m = _REPLACE.search(plain)
    if not m:
        if _DELETE.match(plain) and not _PARTIAL.search(plain) and not any(q in plain for q in _QUOTES):
            return DELETED, "deleted"
        return UNMERGED, "unmerged"
    head = plain[: m.start()]
    if "المادة" not in head or _PARTIAL.search(head):
        return UNMERGED, "unmerged"
    # النص المستبدل محصور بين علامتي تنصيص، ولا يتبعه كلام آخر
    tail = re.search(r"(?:بالنص|النص)\s+\S+(?:\s+محله)?\s*[:：]?\s*", last[m.start() - 5 if m.start() > 5 else 0:])
    rest = last[(m.start() - 5 if m.start() > 5 else 0) + tail.end():].strip() if tail else ""
    q = re.fullmatch(rf"[{_QUOTES}]\s*(.+?)\s*[{_QUOTES}]\s*[.،]?", rest, re.S)
    # علامتا تنصيص تحيطان بأكثر من تعديل («...» ثم «ب- تعديل الفقرة ...») ليست استبدالاً واحداً
    if not q or re.search(r"تعديل|بالنص الآتي|بالنص التالي", _HARAKAT.sub("", q[1])):
        return UNMERGED, "unmerged"
    # بعض الاستبدالات تعيد عنوان المادة داخل النص: «المادة (الثالثة عشرة): …»
    return re.sub(r"^المادة\s*\([^)]{1,40}\)\s*[:：]\s*", "", q[1]), "merged"


def _heading(heads: list[str]) -> str | None:
    """عنوان المادة بصيغة واحدة. تكتبه الصفحات أيضاً «مادة (1) تعريفات» و«مادة12» و«التاسعة عشرة» و«مادة (15 مكرر)»."""
    for h in reversed(heads):
        if h.startswith("(") and h.endswith(")"):
            h = h[1:-1].strip()
        m = re.match(r"(?:ال)?مادة\s*\(?\s*([0-9٠-٩]+)\s*(مكرر[ةاً]*)?\s*\)?", h)
        if m:
            return f"المادة ({m[1]})" + (" مكرر" if m[2] or "مكرر" in h else "")
        if h.startswith("المادة"):
            return h
        if arabic.split_articles(f"المادة {h}:\nنص")[0]["article_no"]:
            return f"المادة {h}"
    return None


def extract(html_bytes: bytes) -> tuple[str, dict] | None:
    """نص النظام من صفحة هيئة الخبراء مع إحصاء ما دُمج وما حُجب. None إن لم تكن الصفحة بهذا التركيب."""
    page = _Page()
    page.feed(html_bytes.decode("utf-8", "replace"))
    if not page.items:
        return None
    stats = {"original": 0, "merged": 0, "deleted": 0, "unmerged": 0, "unnamed": 0}
    out = []
    for item in page.items:
        heads = [h.strip().rstrip(": ").strip() for h in item["title"].split("\n") if h.strip()]
        article = _heading(heads)
        if not article:
            stats["unnamed"] += 1
            continue
        text, how = merge(item["body"], item["amendments"], item["changed"])
        stats[how] += 1
        out.append(f"{article}:\n{text}")
    return ("\n".join(out), stats) if out else None
