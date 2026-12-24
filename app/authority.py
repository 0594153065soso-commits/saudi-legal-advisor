"""قراءة صفحات الجهات التي تنشر نص اللائحة في موقعها بتركيب خاص، وتحويله إلى «المادة (N):» الموحدة.

- وزارة العدل (laws-gateway.moj.gov.sa): بيانات JSON فيها شجرة المواد وحالة الوثيقة، ومتن كل مادة هو نصها الحالي بعد التعديل.
- وزارة التجارة (mc.gov.sa): النص داخل بيانات مضمنة في الصفحة (lawData)، ولا يظهر في الصفحة نفسها.
- الهيئة العامة للعقار وهيئة النقل وديوان المظالم ووزارة الموارد البشرية: صفحة عادية يحيط بنصها فهرس وقوائم وتذييل.

كل دالة تعيد None إذا لم تعرف التركيب، فتبقى الصفحة على المسار العام ولا يُخمَّن نصها.
"""
import html as htmllib
import json
import re
from typing import Callable, NamedTuple
from urllib.parse import urlparse

from . import arabic, boe

MOJ_HOST = "laws-gateway.moj.gov.sa"


class Read(NamedTuple):
    text: str
    page_text: str  # ما تُقرأ منه حالة النفاذ
    method: str


_WORDS = {"أولاً": 1, "ثانياً": 2, "ثالثاً": 3, "رابعاً": 4, "خامساً": 5, "سادساً": 6, "سابعاً": 7, "ثامناً": 8, "تاسعاً": 9, "عاشراً": 10}
_PLAIN = {re.sub(r"[\u064b-\u0652]", "", w): n for w, n in _WORDS.items()}
_BIS = re.compile(r"مكرر")
_SLASH = re.compile(r"^\(?\s*([0-9]+)\s*/\s*([0-9]+)")


def _ordinal(heading: str, kind: str) -> int | None:
    """رقم «المادة الخامسة» أو «القاعدة الخامسة». التطبيق على صيغة المادة لأن قراءة أعدادها موجودة في arabic."""
    h = re.sub(rf"^\s*{kind}", "المادة", heading.strip())
    if not h.startswith("ال" + "ماد"):
        h = "المادة " + h  # «الخامسة والسبعون» كما ترد أحياناً في بيانات الوزارة
    arts = [a for a in arabic.split_articles(h + "\nنص") if a["article_no"]]
    return arts[0]["article_no"] if arts else None


def _clause(heading: str) -> int | None:
    h = re.split(r"[:：]", re.sub(r"[\u064b-\u0652]", "", heading), maxsplit=1)[0].strip()
    if h in _PLAIN:
        return _PLAIN[h]
    m = re.fullmatch(r"(\S+)\s+عشر", h)
    unit = {"حادي": 1, "ثاني": 2, "ثالث": 3, "رابع": 4, "خامس": 5, "سادس": 6, "سابع": 7, "ثامن": 8, "تاسع": 9}
    return 10 + unit[m[1]] if m and m[1] in unit else None


def _numbered(items: list[tuple[str, str]]) -> str | None:
    """يحول [(العنوان، المتن)] إلى نص موحد. عنوان لا يُقرأ رقمه يأخذ رقمه من موضعه بين رقمين معروفين، وإلا فهو ملحق بما قبله."""
    heads = [h.translate(arabic.ARABIC_DIGITS) for h, _ in items]
    if sum(bool(_SLASH.match(h)) for h in heads) > len(items) / 2:
        # لائحة ترقم فقراتها على مواد نظامها: «٣/١٥» هي الفقرة 3 من المادة 15
        groups: dict[int, list[str]] = {}
        for h, (_, body) in zip(heads, items):
            if not (m := _SLASH.match(h)):
                return None
            groups.setdefault(int(m[2]), []).append(f"{m[1]}/{m[2]}: {body}")
        return "\n\n".join(f"المادة ({n}):\n" + "\n".join(p) for n, p in sorted(groups.items()))
    kind, read = "المادة", lambda h: _ordinal(h, "المادة")
    if sum(h.startswith("القاعدة") for h in heads) > len(items) / 2:
        kind, read = "القاعدة", lambda h: _ordinal(h, "القاعدة")
    elif sum(_clause(h) is not None for h in heads) > len(items) / 2:
        kind, read = "البند", _clause
    nums = [read(h) for h in heads]
    out, last = [], 0
    for i, (h, (heading, body)) in enumerate(zip(heads, items)):
        n = nums[i]
        if kind == "المادة" and h.startswith("الماد") and last and i + 1 < len(items) and nums[i + 1] == last + 2:
            n = last + 1  # «المادية الحادية والستون» أو «الثانية والثلاثون» بين 131 و133: خطأ كتابة في العنوان
        if n is None:
            title = heading.strip().rstrip(":")
            if out:
                out[-1] += f"\n\n{title}:\n{body}"
            elif body:
                out.append(f"{title}:\n{body}")
            continue
        last = n
        title = re.split(r"[:：]", heading, maxsplit=1)[1].strip() if kind == "البند" and re.search(r"[:：]\s*\S", heading) else ""
        body = f"{title}\n{body}" if title else body
        out.append(f"{kind} ({n}){' مكرر' if _BIS.search(h) else ''}:\n{body}")
    return "\n\n".join(out) if last else None


def _plain(fragment: str) -> str:
    from .collector import html_to_text
    text = html_to_text((fragment or "").encode())
    return re.sub(r"[\u200b-\u200f\ufeff]", "", re.sub(r"\n\s*\n+", "\n", text)).strip()


def _moj(content: bytes) -> Read | None:
    try:
        model = json.loads(content)["model"]
        tree = model["statuteStructure"]
    except (ValueError, KeyError, TypeError):
        return None
    items: list[tuple[str, str]] = []

    def walk(nodes, cancelled=False):
        for n in nodes or []:
            off = cancelled or bool(n.get("isCancelled"))
            if n.get("type") == 1:
                body = _plain(n.get("text"))
                if off:
                    by = f" بموجب {n['decree']}" if n.get("decree") else ""
                    body = boe.DELETED[:-1] + by + ")"
                items.append((n.get("sequence") or "", body))
            walk(n.get("items"), off)

    walk(tree)
    text = _numbered(items)
    if not text:
        return None
    title, status = (model.get("name") or "").strip(), (model.get("legalStatueName") or "").strip()
    return Read(text, f"{title}\nالحالة: {status}", "moj-json")


def _mc(content: bytes) -> Read | None:
    raw = content.decode("utf-8", "replace")
    m = re.search(r"lawData\s*:\s*(?=\{)", raw)
    if not m:
        return None
    try:
        law = json.JSONDecoder().raw_decode(raw, m.end())[0]["value"]
        arts = sorted((a for a in law["articles"] if a.get("isLastVersion", True)), key=lambda a: a.get("itemOrder") or 0)
        items = [(a.get("nameAr") or "", _plain((a.get("articleContent") or {}).get("arabicText"))) for a in arts]
    except (ValueError, KeyError, TypeError):
        return None
    items = [i for i in items if i[1]]
    text = _numbered(items) if len(items) >= 3 else None
    return Read(text, "", "mc-json") if text else None


_FORM = re.compile(rb"</?form[^>]*>", re.I)
_FIRST = re.compile(r"^[ \t]*الماد[ةه]\s*(?:الأولى|الاولى|\(?\s*[1١]\s*\)?)\s*[:：]?", re.MULTILINE)
_CLAUSE_1 = re.compile(r"^[ \t]*[أا]ول[\u064b-\u0652ا]*\s*[:：]", re.MULTILINE)
_HEADING = re.compile(r"^[ \t]*الماد[ةه][^\n]{3,45}$", re.MULTILINE)
_DATE_TAIL = re.compile(r"\n\s*[0-9]{1,2}-[^\n]{3,40}-[0-9]{4}\s*$")
# أول ما يلي نص اللائحة في كل موقع
_ENDS = {
    "tga.gov.sa": ("\nالمقترحات والتعليقات",),
    "rega.gov.sa": ("ملفات تعريف الارتباط", "هل كانت هذه الصفحة"),
    "bog.gov.sa": ("ملفات تعريف الارتباط", "هل كانت هذه الصفحة", "\nتاريخ آخر", "\nآخر تحديث"),
    "hrsd.gov.sa": ("\nالقطاعات\n", "\nالإجراءات المرتبطة\n", "هل كانت هذه الصفحة"),
}


def _numbers(headings: str) -> list[int]:
    return [a["article_no"] for a in arabic.split_articles(headings) if a["article_no"]]


def _page(host: str, content: bytes) -> Read | None:
    from .collector import html_to_text
    page = html_to_text(_FORM.sub(b"", content)) if host == "bog.gov.sa" else html_to_text(content)
    page = re.sub(r"[\u200b-\u200f\ufeff\r]", "", page).replace("المادة لثالثة", "المادة الثالثة")
    ends = [i for e in _ENDS[host] if (i := page.find(e)) > 0]
    body = page[: min(ends, default=len(page))]
    # الفهرس يسبق النص بالعناوين نفسها، فالبداية «مادة أولى» يليها متن: الأخيرة حيث الفهرس كامل، والأولى في غيره
    starts = [m for m in _FIRST.finditer(body) if len(body[m.end():m.end() + 400].split("\n الماد")[0].strip()) > 25]
    if starts:
        start = starts[-1 if host == "tga.gov.sa" else 0].start()
        text = _DATE_TAIL.sub("", body[start:].rstrip()).strip()
        index = _HEADING.findall(body[:start])
        listed = _numbers("\n".join(h + "\nنص" for h in index))
        # فهرس الموقع يطابق المتن عنواناً بعنوان، فالرقم الغائب أسقطه الموقع نفسه ولم يفُتنا عنوان
        whole = len(index) > 2 and len(listed) == len(index) and listed == _numbers(text)
        return Read(text, page, "html-indexed" if whole else "html-body")
    if heads := list(_CLAUSE_1.finditer(body)):
        parsed = boe.clauses("النص\nالنص\n" + body[heads[-1].start():])
        if parsed:
            return Read(parsed[0], page, "html-body")
    if host == "rega.gov.sa" and (m := re.search(r"وثيقة التشريع\s*\n\s*[^\n]+\n", body)):
        return Read(body[m.end():].strip(), page, "html-body")  # جداول المخالفات والقرارات القصيرة
    return None


def page_url(url: str) -> str:
    """الرابط الذي يفتحه القارئ: بيانات وزارة العدل لها صفحة تعرضها في الموقع نفسه."""
    m = re.search(r"[?&]Serial=([\w-]+)", url) if urlparse(url).hostname == MOJ_HOST else None
    return f"https://laws.moj.gov.sa/ar/legislation/{m[1]}" if m else url


def moj_data_url(serial: str) -> str:
    return f"https://{MOJ_HOST}/apis/legislations/v1/statute/get-Statute-gateway-Detail?Serial={serial}&identityNumber="


def read(url: str, content: bytes) -> Read | None:
    host = (urlparse(url).hostname or "").removeprefix("www.")
    if host == MOJ_HOST:
        return _moj(content)
    if host == "mc.gov.sa":
        return _mc(content)
    return _page(host, content) if host in _ENDS else None
