"""أدوات معالجة النص العربي: تطبيع، تجزئة، مرادفات (بما فيها العامية)، تقسيم المواد، إخفاء البيانات الشخصية."""
import re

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

ORDINALS = {
    "الاولي": 1, "الثانيه": 2, "الثالثه": 3, "الرابعه": 4, "الخامسه": 5, "السادسه": 6, "السابعه": 7,
    "الثامنه": 8, "التاسعه": 9, "العاشره": 10, "الحاديه عشره": 11, "الثانيه عشره": 12, "الثالثه عشره": 13,
    "الرابعه عشره": 14, "الخامسه عشره": 15, "السادسه عشره": 16, "السابعه عشره": 17, "الثامنه عشره": 18,
    "التاسعه عشره": 19, "العشرون": 20,
}


def normalize(text: str) -> str:
    t = (text or "").translate(ARABIC_DIGITS)
    t = _DIACRITICS.sub("", t).replace(_TATWEEL, "")
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = _NON_WORD.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip().lower()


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
        if w in STOPWORDS or len(w) < 2:
            continue
        if expand and w in SYNONYMS:
            out.extend(SYNONYMS[w])
        out.append(light_stem(w))
    if expand:
        out = [light_stem(normalize(x)) for x in out]
    return [t for t in out if t and t not in STOPWORDS]


_ARTICLE_RE = re.compile(
    r"^\s*(?:ال)?مادة\s*(?:\(\s*([0-9٠-٩]+)\s*\)|([0-9٠-٩]+)|(ال[\u0600-\u06FF]+(?:\s+عشرة)?|العشرون))\s*[:：\-–]?\s*",
    re.MULTILINE,
)


def _ordinal_to_int(word: str) -> int | None:
    return ORDINALS.get(normalize(word))


_REF_RE = re.compile(
    r"(?:ال)?ماد[ةه]\s*(?:رقم\s*)?(?:\(\s*([0-9٠-٩]+)\s*\)|([0-9٠-٩]+)|(ال[\u0600-\u06FF]+(?:\s+عشر[ةه])?|العشرون))"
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


def split_articles(full_text: str) -> list[dict]:
    """يقسم النص إلى مواد. يعيد [{article_no, label, text}] بحسب ترتيبها. نص بلا مواد يُعامل كفقرة واحدة رقمها 0."""
    matches = list(_ARTICLE_RE.finditer(full_text))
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
            n = _ordinal_to_int(m.group(3) or "")
            if n is None:
                continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(full_text)
        body = full_text[m.end():end].strip()
        out.append({"article_no": n, "label": f"المادة ({n})", "text": body})
    return out


# إخفاء البيانات الشخصية الشائعة قبل التخزين أو الإرسال لأي مزود
_PII_PATTERNS = [
    (re.compile(r"(رقم\s+(?:القضيه|القضية|الدعوى|الدعوي|العقد|الصك|السجل التجاري|السجل|الطلب|المعامله|المعاملة|الحكم|الإقامة|الاقامة|الإقامه|الجواز)\s*[:：]?\s*)[\w/-]*\d[\w/-]*"), r"\1[رقم مخفي]"),
    (re.compile(r"\b[A-Z]\d{6,9}\b"), "[رقم مخفي]"),  # جوازات ومعرفات تبدأ بحرف
    (re.compile(r"\b[12]\d{9}\b"), "[رقم هوية مخفي]"),
    (re.compile(r"\bSA\d{2}[0-9A-Z]{20}\b", re.I), "[آيبان مخفي]"),
    (re.compile(r"(?:\+?966|0)5\d{8}\b"), "[جوال مخفي]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[بريد مخفي]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[رقم بطاقة/حساب مخفي]"),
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
