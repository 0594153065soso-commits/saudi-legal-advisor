"""استخراج نص ملفات PDF العربية الرسمية بحسب موضع السطور وحجم الخط.

المستخرج العام (pypdf) يعكس حروف بعض الملفات الرسمية ويخلط الحواشي بنص المادة. هنا:
- تُرتب أجزاء السطر الواحد من اليمين إلى اليسار بحسب موضعها، فلا يضيع رقم مثل «(50%)» ولا ينتقل من مكانه.
- تُحذف الحواشي وأرقامها (خط أصغر بوضوح من خط المتن) وأرقام الصفحات في الهامش السفلي.
- تُحذف حروف التطويل، وتُصحح الأقواس المعكوسة إن كان الملف كله يعكسها.
- يوصل السطر الملتف بما بعده، كي لا يُقتبس نصف جملة من المادة.

PyMuPDF اختياري (رخصته AGPL، راجع requirements-collect.txt). من دونه يعيد extract القيمة None فيُستخدم المستخرج العام.
"""
import re
from collections import Counter

FOOTNOTE_RATIO = 0.75   # أصغر من 75% من خط المتن = حاشية
FOOTER_FROM = 0.92      # رقم منفرد تحت 92% من ارتفاع الصفحة = رقم الصفحة
WRAP_TOLERANCE = 12     # نقطة: مدى اقتراب نهاية السطر من الهامش الأيسر ليُعد ملتفاً
_NEW_PARAGRAPH = re.compile(r"\(?\d{1,3}\)? ?[.\-–)]|[\u0621-\u064a] ?[.\-–)]|المادة |الباب |الفصل ")
_SWAP = str.maketrans("()", ")(")


def lines_from_fragments(frags: list[tuple[float, float, float, str]], height: float) -> list[str]:
    """frags = (يسار الجزء، يمينه، أسفل السطر، النص). يجمع الأجزاء ذات الارتفاع نفسه ويرتبها من اليمين،
    ثم يصل السطر الممتد حتى الهامش الأيسر بما بعده لأنه التفاف داخل الفقرة لا نهايتها."""
    rows: list[list] = []
    for left, right, bottom, text in sorted(frags, key=lambda f: f[2]):
        if rows and abs(rows[-1][0] - bottom) <= 3:
            rows[-1][1].append((left, right, text))
        else:
            rows.append([bottom, [(left, right, text)]])
    lines = []
    for bottom, parts in rows:
        line = re.sub(r"\s+", " ", "".join(p[2] for p in sorted(parts, key=lambda p: -p[1])).replace("ـ", "")).strip()
        if line and not (bottom > height * FOOTER_FROM and re.fullmatch(r"\d{1,4}", line)):
            lines.append((min(p[0] for p in parts), line))
    if not lines:
        return []
    margin = min(left for left, _ in lines) + WRAP_TOLERANCE
    out, wrapped = [], False
    for left, line in lines:
        if wrapped and not _NEW_PARAGRAPH.match(line):
            out[-1] += " " + line
        else:
            out.append(line)
        wrapped = left <= margin and len(line) > 60
    return out


def fix_brackets(text: str) -> str:
    inner = r"[^\s()](?:[^()\n]{0,38}[^\s()])?"  # ما بين القوسين يلاصقهما، بخلاف النص الواقع بين قوسين متتاليين
    mirrored, normal = len(re.findall(rf"\){inner}\(", text)), len(re.findall(rf"\({inner}\)", text))
    return text.translate(_SWAP) if mirrored > 2 * normal else text


def extract(data: bytes) -> str | None:
    try:
        import pymupdf
    except ImportError:
        return None
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        pages, sizes = [], Counter()
        for page in doc:
            blocks = page.get_text("dict")["blocks"]
            for s in (s for b in blocks for ln in b.get("lines", []) for s in ln["spans"]):
                sizes[round(s["size"], 1)] += len(s["text"].strip())
            pages.append((page.rect.height, blocks))
        if not sizes:
            return ""
        body = sizes.most_common(1)[0][0]
        out = []
        for height, blocks in pages:
            frags = []
            for b in blocks:
                for ln in b.get("lines", []):
                    t = "".join(s["text"] for s in ln["spans"] if s["size"] >= body * FOOTNOTE_RATIO)
                    ornament = t.strip().isdigit() and ln["spans"][0]["size"] > 2 * body  # رقم الباب الزخرفي في صفحة الغلاف
                    if t.strip() and not ornament:
                        frags.append((ln["bbox"][0], ln["bbox"][2], ln["bbox"][3], t))
            out += lines_from_fragments(frags, height)
    return fix_brackets("\n".join(out))
