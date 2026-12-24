"""ترتيب مواد اللوائح المستخرجة من ملفات PDF قبل إدخالها المكتبة.

ملف PDF لا يعرف «المادة» عنواناً؛ يعرف أسطراً. فتظهر عناوين زائفة: مدخلات الفهرس، وسطر التفّ فبدأ بكلمة «المادة السادسة»،
وجداول ملحقة تعيد أرقام المواد بنصها القديم. هنا تُتبع سلسلة الأرقام 1، 2، 3 … من بدايتها الحقيقية، ويعود كل عنوان خارجها
إلى الفقرة التي قبله. لا يُضاف رقم ولا يُخمَّن: إن انقطعت السلسلة بقي النقص ظاهراً، فيمنعه فحص تسلسل المواد من الاعتماد.
"""
import re

from . import arabic

ANNEX_NOTE = "[للنص ملاحق أو جداول في الملف الأصلي لم تُدرج هنا.]"
# ما بعد هذه الأسطر ليس من مواد اللائحة: ملاحق، أو جدول يقارن النص القديم بالمعدل
_END = re.compile(r"^(?:والله (?:ولي التوفيق|الموفق|أعلم).{0,3}|ما طرأ على .{3,60} من تعديلات|النص قبل التعديل.*|جدول التعديلات.*)$", re.M)
_CONTENTS = re.compile(r"^(?:جدول |قائمة |فهرس )?(?:المحتويات|الفهرس|المحتوى)\s*:?$", re.M)
# خلية جانبية فيها «المادة» فوق رقمها، قد يفصل بينهما سطر من النص المجاور
_SIDE_CELL = re.compile(rf"^المادة(?: +([^\n]*)|\n([^\n]{{2,90}}))?\n({arabic._ORDINAL})(?!\s*من\s)(?: *:)? *([^\n]*)$", re.M)


# والرقم نفسه قد يقع على سطر النص المجاور: «المادة» ثم «… خلال عشرين يوم عمل التاسعة»
_SIDE_CELL_END = re.compile(rf"^المادة\n([^\n]{{10,140}}?) ({arabic._ORDINAL})$", re.M)
_UNITS = ["", "الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة", "السادسة", "السابعة", "الثامنة", "التاسعة"]
_TENS = ["", "العاشرة", "العشرون", "الثلاثون", "الأربعون", "الخمسون", "الستون", "السبعون", "الثمانون", "التسعون"]
_NAMES = [n for n in _UNITS[1:]] + [t for t in _TENS[1:]] + ["الحادية عشرة"] + [f"{u} عشرة" for u in _UNITS[2:]] + [
    f"{u} و{t}" for u in ["الحادية"] + _UNITS[2:] for t in _TENS[2:]]
_COMPACT = {n.replace(" ", ""): n for n in _NAMES}
_COMPACT |= {k.replace("الثالثةو", "الثلاثةو"): n for k, n in _COMPACT.items() if k.startswith("الثالثةو")}  # خطأ طباعي متكرر
_SPACED = re.compile(r"^المادة +([\u0621-\u064a ]{5,40}?)(?= *(?:[:(\-–]|$))", re.M)
_BIS_INSIDE = re.compile(r"^المادة *\( *(\d+) *مكرر *\)", re.M)


# عنوان بالأرقام لصق بآخر الفقرة التي قبله: «… الوظيفة المحددة. مادة (29):»
_GLUED = re.compile(r"(?<=[.:)(])[ \t]*((?:ال)?ماد[ةه] *:? *\( *\d+ *[()] *:?)[ \t]*$", re.M)
_BARE = re.compile(rf"^(?=(?:{arabic._U})\s+و{arabic._T}[ \t]*:)", re.M)  # «الثامنة والثمانون: …» سقطت منه كلمة «المادة»
_ANNEX = re.compile(r"^(?:ال)?(?:ملحق|ملاحق)(?: *(?:رقم)? *\(?[0-9٠-٩]|[ \t]*$| +(?:ال)?لائحة)[^\n]{0,90}$", re.M)


def _repair_headings(text: str) -> str:
    """«المادة التاسعة والع شرون:» عنوان انقسمت فيه كلمة؛ يُصحح فقط إن طابق اسم رقم كاملاً بعد حذف المسافات."""
    text = re.sub(r"^[•▪\-–][ \t]*(?=المادة )", "", text, flags=re.M)
    text = re.sub(r"^لمادة ", "المادة ", text, flags=re.M)
    text = _BARE.sub("المادة ", _GLUED.sub(r"\n\1", text))
    text = re.sub(r"^((?:ال)?ماد[ةه]) *:? *\( *(\d+) *[()] *(?=:|$)", r"\1 (\2)", text, flags=re.M)
    text = _SPACED.sub(lambda m: f"المادة {_COMPACT.get(m.group(1).replace(' ', ''), m.group(1))}", text)
    return _BIS_INSIDE.sub(r"المادة (\1) مكرر:", text)


def _side_cells(text: str) -> str:
    def fix(m):
        if m.group(1) and re.match(arabic._ORDINAL, m.group(1)):
            return m.group(0)
        return f"المادة {m.group(3)}:\n" + "\n".join(p for p in (m.group(1) or m.group(2), m.group(4)) if p)
    return _SIDE_CELL.sub(fix, _SIDE_CELL_END.sub(r"المادة \2:\n\1", text))


def _headings(text: str) -> list[tuple[int, bool, bool, int, int]]:
    """(الرقم، مكرر، مكتوب بالأرقام، البداية، النهاية) لكل ما يشبه عنوان مادة."""
    out = []
    for m in arabic._ARTICLE_RE.finditer(text):
        digits = m.group(1) or m.group(2)
        n = int(digits.translate(arabic.ARABIC_DIGITS)) if digits else arabic._ordinal_to_int(m.group(3) or m.group(4) or "")
        if n:
            out.append((n, bool(re.match(r"\s*\(?مكرر", text[m.end():])), bool(digits), m.start(), m.end()))
    return out


def _chain(heads: list, start: int) -> list[int]:
    """مواضع العناوين المتتالية من العنوان start: التالي رقمه يزيد واحداً، أو هو «مكرر» للرقم نفسه."""
    out, n = [start], heads[start][0]
    i = start + 1
    while i < len(heads):
        num, bis = heads[i][0], heads[i][1]
        if (num == n + 1 and not bis) or (num == n and bis):
            out.append(i)
            n = num
        i += 1
    return out


def in_order(text: str, *, quotes_parent_law: bool = False) -> str:
    """يعيد النص وفيه عناوين المواد الحقيقية وحدها في أول أسطرها. يعيده كما هو إن لم يجد سلسلة تبدأ من 1.

    quotes_parent_law للائحة تنقل قبل كل مادة منها نص مادة النظام: موادها بالأرقام «المادة (7)» وما تنقله بالحروف، فيُحذف المنقول."""
    text = _side_cells(_repair_headings(text))
    cut = None
    for m in _END.finditer(text):
        if len(_headings(text[:m.start()])) >= 3:
            cut = m.start()
            break
    body = text[:cut] if cut else text
    heads = _headings(body)
    pool = [h for h in heads if h[2]] if quotes_parent_law else heads
    chains = [_chain(pool, i) for i, h in enumerate(pool) if h[0] == 1 and not h[1]]
    if not chains:
        return text
    best = [pool[i] for i in max(reversed(chains), key=len)]  # عند التساوي الأخيرة: الأولى سلسلة الفهرس
    if len(best) < 3:
        return text
    last = best[-1]
    if any(h[3] > last[3] and last[0] < h[0] <= last[0] + 5 for h in pool):
        return text  # بعد آخر السلسلة عنوان تالٍ لها بفجوة: مادة لم يُقرأ عنوانها، فلا يُنسب نصها إلى التي قبلها
    preamble = body[:best[0][3]]
    if (m := _CONTENTS.search(preamble)) or (heads[0][3] < best[0][3]):
        preamble = preamble[:min(m.start() if m else len(preamble), heads[0][3])]
    keep, parts = {h[3] for h in best}, [preamble.strip()]
    if cut:
        parts.append(ANNEX_NOTE)
    for h, nxt in zip(best, best[1:] + [None]):
        chunk = body[h[3]:nxt[3] if nxt else len(body)].strip()
        inner = [x for x in heads if h[3] < x[3] < (nxt[3] if nxt else len(body)) and x[3] not in keep]
        if quotes_parent_law and inner:
            chunk = body[h[3]:inner[0][3]].strip()
        else:
            base = body[h[3]:].index(chunk) + h[3]
            for x in reversed(inner):
                at = x[3] - base
                chunk = chunk[:at].rstrip() + " " + chunk[at:].lstrip()
        if nxt is None and len(chunk) > 4000 and (m := _ANNEX.search(chunk)):
            chunk = chunk[:m.start()].rstrip()  # ملاحق بعد المادة الأخيرة ليست من متنها
            if ANNEX_NOTE not in parts:
                parts.append(ANNEX_NOTE)
        rest = re.sub(r"^[\s:：]*(?:\(?مكرر\)?)?[\s:：]*", "", chunk[h[4] - h[3]:])
        parts.append(f"المادة ({h[0]}){' مكرر' if h[1] else ''}:\n{rest}")
    out = "\n".join(p for p in parts if p)
    got = [(a["article_no"], a["label"].endswith("مكرر")) for a in arabic.split_articles(out) if a["article_no"]]
    # تحقق أخير بالمقسِّم الذي تستخدمه المكتبة نفسها: إن رأى غير هذه السلسلة يُترك النص كما استُخرج
    return out if got == [(h[0], h[1]) for h in best] else text
