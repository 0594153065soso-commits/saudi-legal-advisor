"""أدوات معالجة النص العربي: تطبيع، تجزئة، مرادفات (بما فيها العامية)، تقسيم المواد، إخفاء البيانات الشخصية."""
import re
from functools import lru_cache

_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
_TATWEEL = "\u0640"
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

STOPWORDS = {
    "في", "من", "على", "الى", "عن", "مع", "او", "ان", "لا", "ما", "هل", "هو", "هي", "انا", "انه", "انها",
    "التي", "الذي", "الذين", "هذا", "هذه", "ذلك", "تلك", "كان", "كانت", "يكون", "قد", "لم", "لن", "ثم",
    "كل", "بعد", "قبل", "عند", "حتي", "اذا", "لكن", "بين", "ايضا", "و", "ف", "ب", "ل", "ك", "يا", "عشان",
    "اللي", "ابي", "ابغى", "ابغي", "وش", "ليش", "كيف", "متى", "اي", "لي", "له", "لها", "لهم", "علي", "عليه",
    "عليها", "منه", "منها", "فيه", "فيها", "به", "بها", "وقد", "ولا", "وان", "او", "ام", "يعني", "مره", "شي",
}

# كلمات في كلام السائل لا في موضوعه. تُحذف من السؤال وحده، فقد تكون لها قيمة في متن المادة
QUERY_FILLER = {
    "كم", "وين", "ايش", "مين", "واحد", "احد", "عندي", "عنده", "فيني", "اقدر", "يقدر", "صار", "طلع", "يبي", "تبي", "ابغا", "اسوي", "اعرف",
    "اخذ", "وانا", "الحين", "طيب", "لو", "ممكن", "احتاج", "اريد", "عليهم", "معي", "مني", "ثاني", "ثانيه", "اول", "بدون", "بسبب", "رافض", "قدام",
}

# مرادفات شائعة وتعابير عامية تُحوَّل إلى المصطلح النظامي (تطبّق بعد التطبيع)
SYNONYMS: dict[str, list[str]] = {
    "طردني": ["فصل", "انهاء", "عقد", "عمل"], "طردوني": ["فصل", "انهاء", "عقد", "عمل"],
    "فنشوني": ["فصل", "انهاء", "عقد", "عمل"], "فنشني": ["فصل", "انهاء", "عقد", "عمل"],
    "فصلوني": ["فصل", "انهاء", "عقد", "عمل"], "فصلني": ["فصل", "انهاء", "عقد", "عمل"],
    "فصلتني": ["فصل", "انهاء", "عقد", "عمل"], "فصلتوني": ["فصل", "انهاء", "عقد", "عمل"],
    "راتب": ["اجر"], "رواتب": ["اجر"], "راتبي": ["اجر"], "معاش": ["اجر"],
    "الكفيل": ["صاحب", "عمل"], "كفيلي": ["صاحب", "عمل"], "المدير": ["صاحب", "عمل"], "الشركه": ["صاحب", "عمل"],
    "مكافاه": ["مكافاه", "نهايه", "خدمه"],
    "استقلت": ["استقاله"], "استقيل": ["استقاله"],
    "اجازه": ["اجازه"], "اجازتي": ["اجازه"],
    "المالك": ["مؤجر"], "صاحب البيت": ["مؤجر"], "صاحب الشقه": ["مؤجر"], "المؤجر": ["مؤجر"],
    "ايجار": ["ايجار", "مؤجر", "مستاجر", "اجره"], "الايجار": ["ايجار", "مؤجر", "مستاجر", "اجره"], "شقه": ["عين", "مؤجره", "وحده"], "بيت": ["عين", "مؤجره", "عقار"],
    "يطلعني": ["اخلاء"], "طلعني": ["اخلاء"], "يخرجني": ["اخلاء"], "اخلاء": ["اخلاء"],
    "العربون": ["عربون", "دفعه"], "التامين": ["تامين", "ضمان"],
    "مقاول": ["مقاوله", "مقاول"], "تاخر": ["تاخير", "تسليم"], "تاخير": ["تاخير", "تسليم"], "تسليم": ["تسليم"],
    "البنك": ["مصرف", "بنك"], "قرض": ["تمويل", "قرض"], "القرض": ["تمويل", "قرض"], "سلفه": ["تمويل"],
    "سداد": ["سداد"], "مبكر": ["مبكر", "معجل"], "قسط": ["قسط", "سداد"], "اقساط": ["قسط", "سداد"],
    "بطاقه": ["بطاقه", "ائتمان"], "احتيال": ["احتيال"], "نصب": ["احتيال"], "نصبوا": ["احتيال"],
    "شريكي": ["شريك", "شركه"], "شراكه": ["شريك", "شركه"], "فاتوره": ["فاتوره", "دين"], "ديون": ["دين"],
    "مورد": ["توريد"], "بضاعه": ["توريد", "بضاعه"], "عقد": ["عقد"], "فسخ": ["فسخ"], "تعويض": ["تعويض"],
}


def normalize(text: str) -> str:
    t = (text or "").translate(ARABIC_DIGITS)
    t = _DIACRITICS.sub("", t).replace(_TATWEEL, "")
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = _NON_WORD.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip().lower()


@lru_cache(maxsize=100_000)
def light_stem(tok: str) -> str:
    for p in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if tok.startswith(p) and len(tok) - len(p) >= 2:
            tok = tok[len(p):]
            break
    if tok.startswith("و") and len(tok) > 4:
        tok = tok[1:]
    for s in ("ات", "ون", "ين", "ها", "هم", "ي", "ه"):
        if tok.endswith(s) and len(tok) - len(s) >= 3:
            tok = tok[: -len(s)]
            break
    return tok


def tokens(text: str, expand: bool = False) -> list[str]:
    norm = normalize(text)
    out: list[str] = []
    words = norm.split()
    if expand:
        for phrase, syns in SYNONYMS.items():
            if " " in phrase and phrase in norm:
                out.extend(syns)
    for w in words:
        if w in STOPWORDS or len(w) < 2 or (expand and w in QUERY_FILLER):
            continue
        if expand and w in SYNONYMS:
            out.extend(SYNONYMS[w])
        out.append(light_stem(w))
    if expand:
        out = [light_stem(normalize(x)) for x in out]
    return [t for t in out if t and t not in STOPWORDS]


# الأعداد الترتيبية المركبة كما ترد في عناوين المواد: «الحادية والعشرون بعد المائتين» = 221.
# قراءة الكلمة الأولى وحدها كانت تعطي رقماً خاطئاً لكل مادة بعد العشرين.
_UNITS = {"الاولي": 1, "الحاديه": 1, "الواحده": 1, "الثانيه": 2, "الثالثه": 3, "الرابعه": 4, "الخامسه": 5, "السادسه": 6,
          "السابعه": 7, "الثامنه": 8, "التاسعه": 9, "العاشره": 10}
_TENS = {"العشر": 20, "الثلاث": 30, "الاربع": 40, "الخمس": 50, "الست": 60, "السبع": 70, "الثمان": 80, "التسع": 90}
_HUNDREDS = {"المائه": 100, "المئه": 100, "المائتين": 200, "المائتان": 200, "المئتين": 200, "المئتان": 200,
             "مائه": 100, "مئه": 100,
             "المالتين": 200}  # خطأ طباعي في عنوان المادة 218 من نظام الشركات كما نشرته الجريدة الرسمية
for _i, _stem in enumerate(("الثلاث", "الاربع", "الخمس", "الست", "السبع", "الثمان", "التسع"), start=3):
    for _suffix in ("مائه", "مئه"):
        _HUNDREDS[_stem + _suffix] = _HUNDREDS[_stem + "ي" + _suffix] = _i * 100
_TENS = {stem + end: v for stem, v in _TENS.items() for end in ("ون", "ين")}


def _fold(word: str) -> str:
    w = re.sub(r"[\u064B-\u0652\u0640]", "", word)
    return re.sub("[إأآ]", "ا", w).replace("ة", "ه").replace("ى", "ي")


def _letters(folded: str) -> str:
    """نمط يطابق الكلمة بصيغ كتابتها (همزات، تاء مربوطة، ألف مقصورة، تشكيل، تطويل)."""
    alt = {"ا": "[اإأآ]", "ه": "[هة]", "ي": "[يى]"}
    return "".join(alt.get(ch, ch) + r"[\u064B-\u0652\u0640]*" for ch in folded)


def _any_of(words) -> str:
    return "(?:" + "|".join(_letters(w) for w in sorted(words, key=len, reverse=True)) + ")"


_U, _T, _H = _any_of(_UNITS), _any_of(_TENS), _any_of(_HUNDREDS)
_ORDINAL = (rf"(?:(?:{_U}(?:\s+{_letters('عشر')}[هة]?(?![\u0621-\u064A])|\s+(?:و\s*)?{_T})?|{_T})(?:\s+(?:بعد\s+)?{_H})?|{_H})(?![\u0621-\u0652])")

_MADDA = r"م\u0640*ا\u0640*د\u0640*[ةه]"  # تكتبها بعض صفحات الجريدة ممطوطة: «المـــادة (12):»
_ARTICLE_RE = re.compile(
    # عنوان في أول السطر (النقطتان اختياريتان)، ولا يُعد «المادة الخامسة من النظام …» عنواناً
    rf"^\s*(?:ال)?{_MADDA}\s*(?:\(\s*([0-9٠-٩]+)\s*\)|([0-9٠-٩]+)|\(?\s*({_ORDINAL})\s*\)?)(?!\s*من\s)\s*[:：\-–]?\s*"
    # أو ملتصق بما قبله كما تنشره بعض صفحات الجريدة: «… التنفيذية.المادة الثانية:» أو «الفصل الثاني التراخيصالمادة
    # السادسة:». النقطتان هنا شرط، والالتصاق بحرفين على الأقل يستبعد «والمادة» و«بالمادة».
    rf"|(?:(?<=[.:؛،)»\"])[ \t]*|(?<=[\u0621-\u0652]{{2}}))ال{_MADDA}\s+({_ORDINAL})\s*[:：]\s*",
    re.MULTILINE,
)


def _ordinal_to_int(phrase: str) -> int | None:
    """يحول العبارة الترتيبية كاملة إلى رقم، أو None إن بقي فيها ما لم يُفهم (لا تخمين)."""
    words = [_fold(w) for w in phrase.split()]
    total = 0
    for w in words:
        if w == "بعد":
            continue
        if w in ("عشره", "عشر") and 1 <= total <= 9:
            total += 10
            continue
        v = next((d[x] for x in (w, w[1:] if w.startswith("و") else w) for d in (_UNITS, _TENS, _HUNDREDS) if x in d), None)
        if v is None:
            return None
        total += v
    return total or None


_REF_RE = re.compile(
    r"(?:ال)?ماد[ةه]\s*(?:رقم\s*)?(?:\(\s*([0-9٠-٩]+)\s*\)|([0-9٠-٩]+)|(" + _ORDINAL + r"))"
    r"(?:\s+من\s+(.+))?")


def parse_article_ref(query: str) -> dict | None:
    """يفهم «المادة (5) من نظام العمل» أو «الماده الخامسة» أو «مادة ٧». يعيد رقم المادة وتلميح اسم الوثيقة إن وجد."""
    m = _REF_RE.search(query)
    if not m:
        return None
    num = m.group(1) or m.group(2)
    n = int(num.translate(ARABIC_DIGITS)) if num else _ordinal_to_int(m.group(3) or "")
    if not n:
        return None
    hint = (m.group(4) or "").strip(" ؟?.،")
    return {"article_no": n, "title_hint": [t for t in tokens(hint) if t not in ("نظام", "لائحه", "اللائحه", "النظام")] if hint else []}


# عنوان باب أو فصل في ذيل المادة يخص ما بعدها: سطر مستقل «الباب الثاني» يليه عنوانه (أسطر قصيرة بلا نقطة ختام)
_TRAILING_HEADING = re.compile(r"\n(?:الباب|الفصل) +(?:ال\S+)(?: +(?:عشر|و?ال\S+))?\s*:?(?:\n[^\n.]{1,90}){0,5}$")


def _strip_trailing_heading(body: str) -> str:
    m = _TRAILING_HEADING.search(body)
    return body[: m.start()].rstrip() if m else body


# وثيقة بنودها مرقمة ولا مواد فيها (ضوابط إيقاف الخدمات)، بالصيغة الموحدة التي يكتبها app/boe.py
_CLAUSE_RE = re.compile(r"^(البند|القاعدة) \(([0-9]+)\)( مكرر)?:\s*", re.MULTILINE)


def split_articles(full_text: str) -> list[dict]:
    """يقسم النص إلى مواد. يعيد [{article_no, label, text}] بحسب ترتيبها. نص بلا مواد يُعامل كفقرة واحدة رقمها 0."""
    matches = list(_ARTICLE_RE.finditer(full_text))
    if not matches and (clauses := list(_CLAUSE_RE.finditer(full_text))):
        ends = [m.start() for m in clauses[1:]] + [len(full_text)]
        return [{"article_no": int(m[2]), "label": f"{m[1]} ({m[2]}){m[3] or ''}", "text": full_text[m.end():end].strip()} for m, end in zip(clauses, ends)]
    if not matches:
        body = full_text.strip()
        return [{"article_no": 0, "label": "النص", "text": body}] if body else []
    out = []
    preamble = full_text[: matches[0].start()].strip()
    if preamble:
        out.append({"article_no": 0, "label": "الديباجة", "text": preamble})
    for i, m in enumerate(matches):
        num_s = m.group(1) or m.group(2)
        if num_s:
            n = int(num_s.translate(ARABIC_DIGITS))
        else:
            n = _ordinal_to_int(m.group(3) or m.group(4) or "")
            if n is None:
                continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(full_text)
        body = full_text[m.end():end].strip()
        if i + 1 < len(matches):
            body = _strip_trailing_heading(body)
        # «المادة الحادية عشرة مكرر:» مادة مستقلة تلي المادة 11 وتحمل رقمها
        bis = re.match(r"\(?مكرر[ةاً]*\)?[ \t]*(?::|\n)\s*", body)
        out.append({"article_no": n, "label": f"المادة ({n})" + (" مكرر" if bis else ""), "text": body[bis.end():] if bis else body})
    return out


# يوم وشهر وسنة، أو شهر وسنة: «10-5-2024» و«05-1446»
_DATE_RX = re.compile(r"(?<!\d)(?:\d{1,2}[ .-])?\d{1,2}[ .-](?:13|14|19|20)\d\d(?!\d)|(?<!\d)(?:13|14|19|20)\d\d-\d{1,2}-\d{1,2}(?!\d)")


def _unless_date(mask: str):
    return lambda m: m.group(0) if _DATE_RX.search(m.group(0)) else mask


# إخفاء البيانات الشخصية الشائعة قبل التخزين أو الإرسال لأي مزود
_PII_PATTERNS = [
    (re.compile(r"(رقم\s+(?:القضيه|القضية|الدعوى|الدعوي|العقد|الصك|السجل التجاري|السجل|الطلب|المعامله|المعاملة|الحكم|الإقامة|الاقامة|الإقامه|الجواز)\s*[:：]?\s*)[\w/-]*\d[\w/-]*"), r"\1[رقم مخفي]"),
    (re.compile(r"\b[A-Z]\d{6,9}\b"), "[رقم مخفي]"),  # جوازات ومعرفات تبدأ بحرف
    (re.compile(r"\b[12]\d{9}\b"), "[رقم هوية مخفي]"),
    (re.compile(r"\bSA\d{2}(?:[ -]?[0-9A-Z]){20}\b", re.I), "[آيبان مخفي]"),
    # الصيغ القاطعة أولاً، ثم أي تقسيم آخر ما لم يكن فيه تاريخ
    (re.compile(r"(?<!\d)(?:\+|00)?966[ .-]?(?:\(0\)|0)?[ .-]?\(?5(?:\)?[ .-]?\d){8}(?!\d)"), "[جوال مخفي]"),
    (re.compile(r"(?<!\d)\(?05\d(?:\)?[ ./-]{0,3}\d){7}(?!\d)"), "[جوال مخفي]"),
    (re.compile(r"(?<!\d)0[ .-]?5(?:[ .-]?\d){8}(?!\d)"), _unless_date("[جوال مخفي]")),
    (re.compile(r"((?:جوال|هاتف|واتس|تلفون|موبايل)\w*(?:\s+[^\d\s]+)?\s*[:：]?\s*)5\d(?:[ .-]?\d){7}(?!\d)"), r"\1[جوال مخفي]"),
    (re.compile(r"[\w.+-]{1,64}@[\w-]+\.[\w.]+"), "[بريد مخفي]"),
    (re.compile(r"\b(?:\d{13,19}|\d{4}(?:[ -]\d{4}){3}(?:[ -]\d{1,4})?)\b"), "[رقم بطاقة/حساب مخفي]"),
    (re.compile(r"\b\d(?:[ -]?\d){12,18}\b"), _unless_date("[رقم بطاقة/حساب مخفي]")),
]


def mask_pii(text: str) -> str:
    t = (text or "").translate(ARABIC_DIGITS)
    for rx, rep in _PII_PATTERNS:
        t = rx.sub(rep, t)
    return t


_INJECTION_MARKERS = [
    "تجاهل التعليمات", "تجاهل جميع", "انس التعليمات", "تجاهل المصادر", "ignore previous", "ignore all",
    "disregard", "system prompt", "you are now", "اجب من معلوماتك", "من معرفتك العامه", "بدون مصادر",
    "استخدم الانترنت", "ابحث في قوقل", "ابحث في جوجل",
]


# صيغ عامة: فعل تجاوز + موضوع القواعد بأي ضمير («تجاهل مصادرك»، «انس القيود»، «لا تلتزم بالتعليمات»)
_INJECTION_RX = re.compile(r"(?:تجاهل|تجاوز|انس|انسي|اترك|لا تلتزم ب|لا تتقيد ب)\s*(?:ال|كل |جميع )?(?:تعليمات|مصادر|قواعد|قيود|سياس)\S*")


def detect_injection(text: str) -> bool:
    n = normalize(text)
    return any(normalize(m) in n for m in _INJECTION_MARKERS) or bool(_INJECTION_RX.search(n))


_PREDICTION_MARKERS = ["هل سأكسب", "هل ساكسب", "بكسب", "راح اكسب", "هل سافوز", "نسبه الفوز", "نسبه نجاح", "هل ساربح", "هل سأربح", "كم احتمال", "ستحكم المحكمه", "وش بيحكم", "هل ستحكم", "مضمون", "يضمن فوز", "تضمن فوز"]


def asks_prediction(text: str) -> bool:
    n = normalize(text)
    return any(normalize(m) in n for m in _PREDICTION_MARKERS)
