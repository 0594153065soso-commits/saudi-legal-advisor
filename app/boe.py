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
_OPEN, _CLOSE = "\"“”«»(", "\"“”«»)"
# ما يدل على أن التعديل يمس جزءاً من المادة أو أكثر من مادة
_PARTIAL = re.compile(r"الفقر|فقرة|البند|بند |عجز|صدر المادة|صدر هذه|مطلع|إضافة|اضافة|أضيف|تضاف|يضاف|كلمة|كلمتي|عبارة|عبارتي|المواد|المادتين|جدول|تعريف|حذف|إلغاء عبارة")
_REPLACE = re.compile(r"(?:بالنص|النص|على النحو|نصت على|نصها كما|كما|نصها ك) ?(?:الآتي|الاتي|الآتى|الاتى|التالي|التالى|يلي|يلى)(?: محله)?\s*[:：]\s*")
_DELETE = re.compile(r"^[\s\-–•*]*(?:المادة [^:]{3,40} )?(?:ألغيت|أ?لغيت|تم إلغاء|حذفت) (?:هذه المادة|المادة \(\d+\)\.?$)")
_PARAGRAPH = re.compile(r"(?:عدلت|تم تعديل|تعديل) الفقرة \(?([0-9٠-٩]{1,2}|[أ-ي]|هـ)\)? ?،?\s*(?:من (?:هذه )?المادة(?: \([^)]{1,40}\))?|وذلك|بموجب|لتكون|لتصبح)")
_PHRASE = re.compile(rf"إحلال (?:عبارة|كلمة) [{_OPEN}]([^{_CLOSE}]+)[{_CLOSE}] محل (?:عبارة|كلمة) [{_OPEN}]([^{_CLOSE}]+)[{_CLOSE}]")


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


def _fold(text: str) -> tuple[str, list[int]]:
    """النص بلا تشكيل، وموضع كل حرف فيه من الأصل، كي يُقتطع النص المستبدل بتشكيله كما هو."""
    keep = [i for i, ch in enumerate(text) if not _HARAKAT.match(ch)]
    return "".join(text[i] for i in keep), keep + [len(text)]


def _quoted(note: str) -> tuple[str, str] | None:
    """(ما قبل النص المستبدل، النص المستبدل) من تعديل فيه استبدال واحد، وإلا None."""
    plain, pos = _fold(note)
    m = _REPLACE.search(plain)
    if not m:
        return None
    head, rest = plain[: m.start()], note[pos[m.end()]:].strip()
    if rest and rest[0] in _QUOTES:
        q = re.fullmatch(rf"[{_QUOTES}]\s*(.+?)\s*[{_QUOTES}]\s*[.،]?", rest, re.S)
        new = q[1] if q else None
    else:
        new = rest if rest and not any(ch in rest for ch in _QUOTES) else None
    # تعديل آخر داخل النص المقتطع يعني أن التنصيص يحيط بأكثر من تعديل واحد
    if not new or re.search(r"تعديل ال|عدلت|بالنص الآتي|بالنص التالي|بموجب المرسوم الملكي رقم", _HARAKAT.sub("", new)):
        return None
    return head, new


def _replace_paragraph(text: str, label: str, new: str) -> str | None:
    """يستبدل فقرة مرقمة إذا كان حداها واضحين: عنوانها يرد في أول سطر مرة واحدة، وتليها الفقرة التالية أو نهاية النص في سطرها."""
    label = label.translate(arabic.ARABIC_DIGITS)
    if label.isdigit():
        following = str(int(label) + 1)
    else:
        order = ["أ", "ب", "ج", "د", "هـ", "و", "ز", "ح", "ط", "ي", "ك", "ل", "م", "ن"]
        if label not in order[:-1]:
            return None
        following = order[order.index(label) + 1]

    def starts(lab: str) -> list[int]:
        return [m.start() for m in re.finditer(rf"^{lab}\s*[-–.]", text, re.M)]

    here, after = starts(label), starts(following)
    if len(here) != 1 or len(after) > 1 or (after and after[0] < here[0]):
        return None
    end = after[0] if after else len(text)
    if not after and "\n" in text[here[0]:].strip():
        return None
    if re.match(r"(?:[0-9٠-٩]{1,2}|[أ-ي]|هـ)\s*[-–.]", new):
        if not re.match(rf"{label}\s*[-–.]", new.translate(arabic.ARABIC_DIGITS)):
            return None
    else:
        new = f"{label}- {new}"
    return (text[: here[0]] + new + "\n" + text[end:]).strip()


def _apply(text: str | None, note: str) -> tuple[str | None, str]:
    """يطبق تعديلاً واحداً على نص معروف. None يعني أن النص بعد هذا التعديل غير معروف."""
    plain = _HARAKAT.sub("", note)
    # «حُذفت هذه المادة … الذي نص على حذف الفصل»: صريح في المادة كلها، ما لم يذكر التعليق نصاً أو إضافة بعده
    if _DELETE.match(plain) and not re.search(r"أضيف|إضافة|إحلال|عدلت|بالنص|الفقرة", plain) and not any(q in plain for q in _QUOTES):
        return DELETED, "deleted"
    found = _quoted(note)
    if found:
        head, new = found
        if "المادة" in head and not _PARTIAL.search(head):
            # بعض الاستبدالات تعيد عنوان المادة داخل النص: «المادة (الثالثة عشرة): …»
            return re.sub(r"^المادة\s*\([^)]{1,40}\)\s*[:：]\s*", "", new), "merged"
        m = _PARAGRAPH.search(head)
        if text and m and len(re.findall(r"الفقر|فقر", head)) == 1:
            return _replace_paragraph(text, m[1], new), "merged"
        return None, "unmerged"
    m = _PHRASE.search(plain)
    if text and m and len(re.findall("إحلال", plain)) == 1 and not re.search("إضافة|الفقرة|تعديل", plain):
        new, old = m[1].strip(), m[2].strip()
        folded, pos = _fold(text)
        if folded.count(old) == 1:
            i = folded.index(old)
            return text[: pos[i]] + new + text[pos[i + len(old)]:], "merged"
    return None, "unmerged"


def merge(body: str, amendments: list[str], changed: bool) -> tuple[str, str]:
    """(نص المادة، نتيجته): original لم تعدل، merged دُمجت كل تعديلاتها، deleted ألغيت، unmerged تعذر الدمج.

    تُطبق التعديلات بترتيبها على النص الأصلي. تعديل لا يُفهم يجعل النص مجهولاً حتى يأتي بعده استبدال كامل للمادة."""
    text = _clean(body)
    if not changed and not amendments:
        return text, "original"
    how, last_year = "unmerged", 0
    for note in map(_clean, amendments):
        year = _year(note)
        if year < last_year:  # الترتيب الزمني غير مؤكد
            return UNMERGED, "unmerged"
        last_year = year
        text, how = _apply(text, note)
    return (text, how) if text else (UNMERGED, "unmerged")


def _number(phrase: str) -> int | None:
    """رقم المادة من ترتيب مكتوب بالحروف، ولو بأخطاء الصفحات: «الثانية عشر» و«الخامسة الثلاثون» و«الحادية و الستون»."""
    phrase = re.sub(r"\s+و\s+(?=ال)", " و", re.sub(r"[()]", " ", _HARAKAT.sub("", phrase))).strip()
    phrase = phrase.replace("الأربعة وال", "الرابعة وال")  # عنوان المادة 44 من نظام البلديات والقرى كما في صفحته
    return arabic._ordinal_to_int(re.sub(r"(?<=[ةهى]) عشر(?!\S)", " عشرة", phrase))


def _heading(heads: list[str]) -> str | None:
    """عنوان المادة بصيغة واحدة. تكتبه الصفحات أيضاً «مادة (1) تعريفات» و«مادة12» و«المادة رقم (3)» و«التاسعة عشرة»
    و«مادة (15 مكرر)»، وقد يسبقه في السطر نفسه عنوان الفصل: «التعريفات المادة الأولى»."""
    clean = [re.sub(rf"^[{_QUOTES}\s]+|[{_QUOTES}\s:]+$", "", h) for h in heads]
    clean = [h[1:-1].strip() if h.startswith("(") and h.endswith(")") else h for h in clean if h]
    for h in reversed(clean):
        m = re.match(r"(?:ال)?مادة\s*(?:رقم\s*)?\(?\s*([0-9٠-٩]+)\s*(مكرر[ةاً]*)?\s*\)?", h)
        if m:
            return f"المادة ({m[1]})" + (" مكرر" if m[2] or "مكرر" in h else "")
        name, _, title = re.sub(r"^المادة\s+", "", h).partition(":")
        n = _number(re.sub(r"\(?\s*[-–]?\s*مكرر[ةاً]*\s*\)?", " ", name))
        if n:
            return f"المادة ({n})" + (" مكرر" if "مكرر" in name else "") + (f": {title.strip()}" if title.strip() else "")
        if h.startswith("المادة"):
            return h
        if arabic.split_articles(f"المادة {h}:\nنص")[0]["article_no"]:
            return f"المادة {h}"
    for h in reversed(clean):
        m = re.search(r"\sالمادة\s+([^:()]+?)\s*\)?$", h)
        if m and _number(m[1]):
            return f"المادة ({_number(m[1])})"
    return None


def _own_heading(article: str, text: str) -> str | None:
    """يحذف عنوان المادة إذا أعاده النص المستبدل («المادة الخامسة: …»). None إن كان العنوان لمادة أخرى."""
    m = re.match(r"المادة\s+([^:：\n]{3,60}?)\s*[:：]\s*", text)
    n = _number(m[1]) if m else None
    if not n:
        return text
    return text[m.end():] if article.startswith(f"المادة ({n})") else None


def _in_order(parts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """بعض الصفحات تعرض مادتين بترتيب معكوس. يُعاد الترتيب فقط إذا كانت الأرقام كاملة من 1 بلا تكرار."""
    nums = [int(m[1].translate(arabic.ARABIC_DIGITS)) if (m := re.match(r"المادة \(([0-9٠-٩]+)\)", a)) else 0 for a, _ in parts]
    main = [n for n, (a, _) in zip(nums, parts) if "مكرر" not in a]
    if sorted(main) != list(range(1, len(main) + 1)):
        return parts
    order = sorted(range(len(parts)), key=lambda i: (nums[i], "مكرر" in parts[i][0]))
    return [parts[i] for i in order]


def amended(html_bytes: bytes) -> list[dict]:
    """المواد التي حُجب نصها: متنها كما في الصفحة (وهو النص قبل التعديل) ونصوص تعديلاتها بترتيبها، للاطلاع لا للاستشهاد."""
    hidden: list[dict] = []
    extract(html_bytes, hidden)
    return hidden


def extract(html_bytes: bytes, hidden: list[dict] | None = None) -> tuple[str, dict] | None:
    """نص النظام من صفحة هيئة الخبراء مع إحصاء ما دُمج وما حُجب. None إن لم تكن الصفحة بهذا التركيب."""
    page = _Page()
    page.feed(re.sub(r"<!\[(?!CDATA\[)[^>]*>", "", html_bytes.decode("utf-8", "replace")))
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
        if how == "merged":
            text = _own_heading(article, text)
            if text is None:
                text, how = UNMERGED, "unmerged"
        if out and out[-1] == (article, text):  # الصفحة تكرر المادة نفسها بنصها حرفياً
            continue
        stats[how] += 1
        if how == "unmerged" and hidden is not None:
            hidden.append({"label": re.match(r"[^:]*", article)[0].strip(), "old_text": _clean(item["body"]),
                           "notes": [n for n in map(_clean, item["amendments"]) if n]})
        out.append((article, text))
    # صفحة تلصق المادة التالية بنصها في ذيل ما قبلها ثم تعرضها مستقلة: يُحذف الملصق إن طابقها حرفياً
    for i, (following, text) in enumerate(out[1:]):
        article, previous = out[i]
        head, sep, tail = previous.rpartition("\nالمادة ")
        if sep and (m := re.match(r"([^:：\n]{3,60}?)\s*[:：]\s*", tail)) and following == f"المادة ({_number(m[1])})" \
                and tail[m.end():].split() == text.split():
            out[i] = (article, head.rstrip())
    return ("\n".join(f"{a}:\n{t}" for a, t in _in_order(out)), stats) if out else None


# «أولاً:» و«ثانياً: ضوابط عامة» و«البند الحادي عشر :» عنوان بند في وثيقة لا مواد فيها
_CLAUSE_UNITS = ["أول", "ثاني", "ثالث", "رابع", "خامس", "سادس", "سابع", "ثامن", "تاسع", "عاشر"]
_CLAUSE_RE = re.compile(r"^\s*(?:البند\s+(?:ال)?(\S+?)(\s+عشر)?|(\S+?)(\s+عشر)?)[ \t]*[:：][ \t]*(.*?)[ \t]*$", re.MULTILINE)


def _clause_number(word: str, teen: bool) -> int | None:
    w = re.sub(r"[\u064B-\u0652\u0640]", "", word).replace("إ", "أ").rstrip("اً")
    w = re.sub("^[او]ل$", "أول", w).replace("حاد", "حادي") if w in ("اول", "حاد") else w
    if teen and w == "حادي":
        return 11
    n = next((i for i, u in enumerate(_CLAUSE_UNITS, 1) if w in (u, u.rstrip("ي"))), None)
    return n + 10 if n and teen and n < 10 else None if teen else n


def clauses(page_text: str) -> tuple[str, dict] | None:
    """نص ضوابط أو قواعد مقسمة إلى بنود متسلسلة لا مواد، من نص صفحتها. None إن لم يوجد تسلسل كامل من بندين فأكثر.

    يُقرأ ما بعد آخر عنوان للوثيقة، فلا تختلط بنود قرار إصدارها ببنودها. البند الذي تحته تعديل يُحجب نصه كالمادة المعدلة."""
    body = page_text.split("\n تم إضافة البلاغ بنجاح")[0]
    title = next((ln.strip() for ln in body.split("\n") if ln.strip()), "")
    start = body.rfind(f"\n{title}\n")
    if not title or start < 0:
        return None
    body = body[start + len(title) + 2:]
    if re.search(r"^\s*المادة [^:：\n]{3,40}[:：]", body, re.MULTILINE):
        return None
    heads, expected = [], 1
    for m in _CLAUSE_RE.finditer(body):
        if _clause_number(m[1] or m[3], bool(m[2] or m[4])) == expected:
            heads.append(m)
            expected += 1
    if len(heads) < 2 or body[: heads[0].start()].strip():
        return None
    stats = {"original": 0, "merged": 0, "deleted": 0, "unmerged": 0, "unnamed": 0, "clauses": len(heads)}
    out = []
    for i, m in enumerate(heads):
        text = body[m.end(): heads[i + 1].start() if i + 1 < len(heads) else len(body)]
        changed = "تعديلات المادة" in text
        stats["unmerged" if changed else "original"] += 1
        out.append(f"البند ({i + 1}):" + (f" {m[5]}" if m[5] and not changed else "") + "\n" + (UNMERGED if changed else _clean(text)))
    return "\n".join(out), stats
