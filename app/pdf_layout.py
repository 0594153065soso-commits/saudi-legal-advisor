"""استخراج نص ملفات PDF العربية الرسمية بحسب موضع السطور وحجم الخط.

المستخرج العام (pypdf) يعكس حروف بعض الملفات الرسمية ويخلط الحواشي بنص المادة. هنا:
- تُرتب أجزاء السطر الواحد من اليمين إلى اليسار بحسب موضعها، فلا يضيع رقم مثل «(50%)» ولا ينتقل من مكانه.
- تُحذف الحواشي وأرقامها (خط أصغر بوضوح من خط المتن) وأرقام الصفحات في الهامش السفلي.
- تُحذف حروف التطويل، وتُصحح الأقواس المعكوسة إن كان الملف كله يعكسها.
- يوصل السطر الملتف بما بعده، كي لا يُقتبس نصف جملة من المادة.

المكتبة pypdfium2 اختيارية (رخصة Apache-2.0/BSD-3، راجع requirements-collect.txt) ويُقرأ منها موضع كل حرف فقط، أما الترتيب فهنا.
من دونها يعيد extract القيمة None فيُستخدم المستخرج العام. الحركات (التشكيل) لا تُحفظ لأن مواضعها في هذه الملفات غير موثوقة.
"""
import math
import re
import unicodedata
from collections import Counter
from typing import Iterable, NamedTuple

from . import arabic

FOOTNOTE_RATIO = 0.75   # أصغر من 75% من خط المتن = حاشية
FOOTER_FROM = 0.92      # رقم منفرد تحت 92% من ارتفاع الصفحة = رقم الصفحة
# المسافة بين كلمتين تُعرف من الفراغ نفسه نسبةً إلى مقاس الخط، لأن محرف المسافة يوضع في غير مكانه في بعض الملفات
SPACE_GAP = .09
KASHIDA_GAP = .25       # بجوار التطويل أو حرف مرسوم متصلاً بما بعده لا تكون مسافة إلا إن اتسع الفراغ
WRAP_TOLERANCE = 12     # نقطة: مدى اقتراب نهاية السطر من الهامش الأيسر ليُعد ملتفاً
_NEW_PARAGRAPH = re.compile(r"\(?\d{1,3}\)? ?[.\-–)]|[\u0621-\u064a] ?[.\-–)]|المادة(?: |$)|الباب |الفصل ")
_ORDINAL_CELL = re.compile(arabic._ORDINAL)
_CONTENTS = re.compile(r"\.{6,}|…{3,}|(?: \.){6,}")  # سطر فهرس تصله النقاط برقم الصفحة، وليس من نص المواد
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
    full = max(30, min(60, .6 * max(len(line) for _, line in lines)))  # الصفحة ذات العمودين أسطرها أقصر
    out, wrapped = [], False
    for left, line in lines:
        side_cell = _ORDINAL_CELL.match(line) and out and out[-1].startswith("المادة")  # رقم المادة في خلية تحت كلمة «المادة»
        if wrapped and not side_cell and not _NEW_PARAGRAPH.match(line):
            out[-1] += " " + line
        else:
            out.append(line)
        wrapped = left <= margin and len(line) > full
    return out


def fix_brackets(text: str) -> str:
    inner = r"[^\s()](?:[^()\n]{0,38}[^\s()])?"  # ما بين القوسين يلاصقهما، بخلاف النص الواقع بين قوسين متتاليين
    mirrored, normal = len(re.findall(rf"\){inner}\(", text)), len(re.findall(rf"\({inner}\)", text))
    return text.translate(_SWAP) if mirrored > 2 * normal else text


_LATIN = re.compile(r"[A-Za-z]")
_ARABIC = re.compile(r"[\u0621-\u064a]")
_MARKS = re.compile(r"[\u064b-\u065f\u0670\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_ALEFS = "اأإآ"
# تُرسم من اليسار إلى اليمين داخل السطر العربي: أرقام بفواصلها، وكلمات لاتينية بمسافاتها
# الشرطة والخط المائل بين رقمين لا يُضمان: «3-1» و«23/8/1426» تُقرأ أجزاؤها من اليمين
_D, _L = "[0-9\u0660-\u0669]", "[A-Za-z]"
_LTR_RUN = re.compile(rf"(?:{_D}+(?:[.,:]{_D}+)*|{_L}(?:[A-Za-z0-9]|[./:&'’@_\-–](?=[A-Za-z0-9])| (?={_L}))*)+")


class Glyph(NamedTuple):
    """شكل مرسوم على الصفحة. chars أكثر من حرف حين يرسم الخط الحروف مدموجة (لا، لم، في)."""
    chars: str
    left: float
    right: float
    y: float        # موضع خط الكتابة من أسفل الصفحة
    height: float   # مقاس الخط كما رُسم
    font: str = ""


def reversed_fonts(glyphs: Iterable[Glyph]) -> set[str]:
    """بعض الخطوط تسجل حروف الشكل المدموج معكوسة («املادة» بدل «المادة»). تُعرف من اللام: الأشكال المدموجة الشائعة تبدأ بها
    (لا، لم، لى، له)، فإن غلب في خط ما مجيئها ثانية («ال»، «مل») فهو يعكس كل أشكاله المدموجة."""
    n: Counter = Counter()
    for g in glyphs:
        if len(g.chars) == 2 and "ل" in g.chars and g.chars != "لل":
            n[g.font] += 1 if g.chars[1] == "ل" else -1
    return {font for font, score in n.items() if score > 0}


def _column_start(glyphs: list[Glyph], width: float) -> float:
    """في الملفات ثنائية اللغة عمود إنجليزي يسار الصفحة يقابل العمود العربي؛ يعيد بداية العمود العربي، أو صفراً إن لم يوجد عمودان."""
    left = [g for g in glyphs if g.right < width * .5]
    latin, arabic = (sum(1 for g in left if rx.search(g.chars)) for rx in (_LATIN, _ARABIC))
    if latin < 100 or latin < 5 * arabic:
        return 0.0
    # الفاصل أوسع فراغ عمودي قرب منتصف الصفحة
    marks = sorted((g.left, g.right) for g in glyphs if g.chars.strip() and g.right > width * .35 and g.left < width * .65)
    best, start, reach = 0.0, 0.0, width * .35
    for lo, hi in marks:
        if lo - reach > best:
            best, start = lo - reach, lo
        reach = max(reach, hi)
    return start - best / 2 if best > 1 else width * .5


def line_text(glyphs: list[Glyph], reverse: set[str] = frozenset()) -> str:
    """نص سطر واحد من مواضع أشكاله: من اليمين إلى اليسار، والأرقام واللاتينية من اليسار إلى اليمين."""
    out, prev = [], None
    for g in sorted(glyphs, key=lambda g: -(g.left + g.right)):  # بمنتصف الحرف لأن ذيول الحروف تتداخل
        chars = _MARKS.sub("", unicodedata.normalize("NFKC", g.chars) if len(g.chars) == 1 else "".join(
            unicodedata.normalize("NFKC", c) for c in (g.chars[::-1] if g.font in reverse else g.chars)))
        if not chars.strip():
            continue
        if not chars.strip("ـ"):  # التطويل يُحذف، لكنه يصل ما حوله فلا تُحسب مكانه مسافة
            prev = g
            continue
        if (len(chars) == 2 == len(g.chars) and chars[0] in _ALEFS and chars[1] == "ل") or chars in ("هللا", "هلل"):
            chars = chars[::-1]
        joined = prev and (prev.chars == "ـ" or unicodedata.name(prev.chars[-1], "").endswith(("INITIAL FORM", "MEDIAL FORM")))
        if prev and prev.left - g.right > (KASHIDA_GAP if joined else SPACE_GAP) * g.height:
            out.append(" ")
        # الشكل الواحد من عدة أرقام أو حروف لاتينية يُقلب هنا لأن السلسلة كلها تُقلب بعد قليل
        out.append(chars if _ARABIC.search(chars) else chars[::-1])
        prev = g
    text = re.sub(r"(?<=[\u0621-\u064a]) ى(?![\u0621-\u064a])", "ى", re.sub(r"\s+", " ", "".join(out)).strip())  # لا كلمة من ألف مقصورة وحدها
    return _ltr(text)


def _ltr(text: str) -> str:
    # السلسلة مقروءة من اليمين، فتُطابق على السطر المقلوب ثم يعود ترتيبها الصحيح
    flipped = text[::-1]
    parts, last = [], 0
    for m in _LTR_RUN.finditer(flipped):
        parts += [flipped[last:m.start()][::-1], m.group(0)]
        last = m.end()
    parts.append(flipped[last:][::-1])
    return "".join(reversed(parts))


def _glyphs(page) -> list[Glyph]:
    import ctypes

    import pypdfium2.raw as c
    tp = page.get_textpage()
    x, y, box = ctypes.c_double(), ctypes.c_double(), c.FS_RECTF()
    m = c.FS_MATRIX()
    name, flags = ctypes.create_string_buffer(128), ctypes.c_int()
    out, prev = [], None
    for i in range(c.FPDFText_CountChars(tp)):
        code = c.FPDFText_GetUnicode(tp, i)
        if code < 32 or c.FPDFText_IsGenerated(tp, i) == 1:
            prev = None
            continue
        c.FPDFText_GetCharOrigin(tp, i, x, y)
        c.FPDFText_GetLooseCharBox(tp, i, box)
        at = (round(x.value, 2), round(y.value, 2))
        if at == prev and chr(code).strip():
            out[-1] = out[-1]._replace(chars=out[-1].chars + chr(code))
        else:
            # ارتفاع الصندوق يختلف بين خط وآخر، فيُقاس الحجم من مقاس الخط ومصفوفة رسمه
            obj = c.FPDFText_GetTextObject(tp, i)
            scale = math.hypot(m.c, m.d) if obj and c.FPDFPageObj_GetMatrix(obj, m) else 1.0
            size = c.FPDFText_GetFontSize(tp, i) * scale
            c.FPDFText_GetFontInfo(tp, i, name, 128, flags)
            out.append(Glyph(chr(code), box.left, box.right, y.value, size, name.value.decode("utf-8", "replace")))
        prev = at
    return out


def lines_from_glyphs(glyphs: list[Glyph], width: float, height: float, body: float, reverse: set[str]) -> list[str]:
    """أسطر صفحة واحدة: بلا حواش ولا رقم الباب الزخرفي في صفحة غلافه ولا عمود إنجليزي مقابل."""
    start = _column_start(glyphs, width)
    kept = [g for g in glyphs if g.chars.strip() and g.height >= body * FOOTNOTE_RATIO and (g.left + g.right) / 2 >= start
            and not (g.chars.isdigit() and g.height > 2 * body)]
    rows: list[list[Glyph]] = []
    for g in sorted(kept, key=lambda g: -g.y):
        if rows and abs(rows[-1][0].y - g.y) <= .3 * body:
            rows[-1].append(g)
        else:
            rows.append([g])
    frags = [(min(g.left for g in row), max(g.right for g in row), height - row[0].y, line_text(row, reverse)) for row in rows]
    return lines_from_fragments([f for f in frags if not _CONTENTS.search(f[3])], height)


# خط في لائحة الضمان الاجتماعي يخرج الحرفين المركبين «تر» في صورة «بخ»: «الإلكبخونية»، «الاعبخاض». الكلمات محصورة فلا تمس «بخصوص»
_BAD_TR = re.compile(r"(لك|اع|يش|\bف|\bت)بخ(?=ون|اض|ط|ة|او)")


def extract(data: bytes) -> str | None:
    try:
        import pypdfium2
    except ImportError:
        return None
    doc = pypdfium2.PdfDocument(data)
    try:
        pages = [(*p.get_size(), _glyphs(p)) for p in doc]
    finally:
        doc.close()
    sizes = Counter(round(g.height, 1) for *_, gs in pages for g in gs if g.chars.strip() and not _LATIN.search(g.chars))
    if not sizes:
        return ""
    body, rev = sizes.most_common(1)[0][0], reversed_fonts(g for *_, gs in pages for g in gs)
    lines = [ln for w, h, gs in pages for ln in lines_from_glyphs(gs, w, h, body, rev)]
    if any(_column_start(gs, w) for w, _, gs in pages):  # الغلاف والمقدمة بالإنجليزية يتبعان العمود المقابل
        lines = [ln for ln in lines if _ARABIC.search(ln) or not _LATIN.search(ln)]
    text = _BAD_TR.sub(r"\1تر", "\n".join(lines).replace("\u025c", ""))
    # خط يعيد نصف رمز (surrogate) لا يُخزن في UTF-8: يُستبدل بعلامة الرمز التالف فيحسبه فحص الجودة
    return fix_brackets(text.encode("utf-16", "surrogatepass").decode("utf-16", "replace"))
