"""تحديد المسار لمن يطالب بمبلغ: أسئلة قليلة ثم مسار مسنود، أو تصريح بأننا لا نعرف.

كل قول نظامي هنا مربوط بمادة في المكتبة (اسم النظام ورقم المادة وعبارة من نصها) أو ببند من مصدر رسمي محفوظ مع الخدمة.
إن لم توجد المادة أو تغيّر نصها أو أُلغي نظامها سقط القول، وإن كان المسار قائماً عليه لم نحدد مساراً.
"""
from __future__ import annotations

import re
from datetime import date

from . import arabic, library, services_guide
from .db import q1

UNKNOWN = {"code": "unknown", "label": "لا أعرف"}
MAX_QUESTIONS = 5
# بند المرسوم م/237 لسنة واحدة بعد النفاذ. لم يحدد النص نوع السنة، فنقف عند الأقصر (الهجرية) ولا نجزم بعدها
OLD_NOTES_SAFE_UNTIL = date(2027, 10, 16)

QUESTIONS = {
    "instrument": {
        "question": "ما الذي يثبت المبلغ لديك؟", "why": "نوع المستند هو ما يحدد: طلب تنفيذ مباشر، أو دعوى أمام المحكمة أولاً.",
        "options": [("judgment", "حكم أو أمر قضائي نهائي"), ("settlement", "وثيقة صلح أو اتفاق تسوية موثق"), ("cheque", "شيك"),
                    ("note_registered", "سند لأمر أو كمبيالة مسجلة في منصة إلكترونية وطنية"),
                    ("note_old", "سند لأمر أو كمبيالة غير مسجلة، صدرت قبل 28 أكتوبر 2026"),
                    ("note_new", "سند لأمر أو كمبيالة غير مسجلة، صدرت في 28 أكتوبر 2026 أو بعده"),
                    ("notarized", "عقد أو إقرار موثق رسمياً (كتابة العدل أو موثق)"),
                    ("ordinary", "عقد عادي أو فاتورة أو تحويل بنكي أو رسائل"), ("none", "لا يوجد شيء مكتوب")]},
    "due": {
        "question": "هل حلّ موعد السداد؟", "why": "لا تنفيذ قبل حلول الموعد، ومرور سنوات طويلة عليه قد يمنع الطلب.",
        "options": [("yes", "نعم، ولم تمض عليه 10 سنوات"), ("old", "نعم، ومضت عليه أكثر من 10 سنوات"), ("no", "لا، لم يحل بعد")]},
    "debtor": {
        "question": "من الذي عليه المبلغ؟", "why": "صفة المدين تغيّر الجهة المختصة، وقد توجب إخطاره قبل التقديم.",
        "options": [("person", "فرد"), ("company", "شركة خاصة"), ("deceased", "شخص متوفى"), ("government", "جهة حكومية")]},
    "origin": {
        "question": "ما أصل المبلغ؟", "why": "المحكمة المختصة تختلف بحسب طبيعة المطالبة.",
        "options": [("personal", "سلفة أو تعامل شخصي"), ("traders", "تعامل تجاري بين تاجرين"), ("vs_trader", "عقد تجاري: المدين تاجر وأنا لست تاجراً"),
                    ("trader_vs_person", "أنا تاجر والمدين ليس تاجراً"), ("wage", "راتب أو حقوق عمل"), ("rent", "إيجار عقار"), ("bank", "تمويل أو تعامل مع بنك أو تأمين")]},
    "amount": {
        "question": "هل أصل المبلغ أكثر من 500 ألف ريال؟", "why": "هذا الحد يفصل بين المحكمة التجارية والمحكمة العامة حين يكون المدين وحده تاجراً.",
        "options": [("yes", "نعم، أكثر من 500 ألف"), ("no", "لا، 500 ألف أو أقل")]},
}
EXECUTIVE = {"judgment": "enf7_judgment", "settlement": "enf7_settlement", "cheque": "enf7_cheque", "note_registered": "enf7_note",
             "note_old": "decree_old_notes", "notarized": "enf7_notarized"}

ENF, ENF_REG = "نظام التنفيذ", "اللائحة التنفيذية لنظام التنفيذ"
SHARIA, COMM, COMM_REG = "نظام المرافعات الشرعية", "نظام المحاكم التجارية", "اللائحة التنفيذية لنظام المحاكم التجارية"
CIVIL, COST, COST_REG = "نظام المعاملات المدنية", "نظام التكاليف القضائية", "اللائحة التنفيذية لنظام التكاليف القضائية"
REFS = {
    "enf4": (ENF, 4, "تختص المحكمة بالإشراف على التنفيذ وإجراءاته، وبالتنفيذ الجبري"),
    "enf7": (ENF, 7, "لا يجوز التنفيذ الجبري إلا بسند تنفيذي، اقتضاءً لحقٍّ معيّنٍ حالّ الأداء"),
    "enf7_judgment": (ENF, 7, "الأحكام والأوامر والقرارات النهائية"),
    "enf7_settlement": (ENF, 7, "اتفاقات التسوية ووثائق الصلح الموثّقة"),
    "enf7_cheque": (ENF, 7, "هـ- الشيكات"),
    "enf7_note": (ENF, 7, "الكمبيالات والسندات لأمر متى كانت مسجلة في المنصات الإلكترونية الوطنية"),
    "enf7_notarized": (ENF, 7, "العقود والإقرارات الموثقة وفقًا لنظام التوثيق"),
    "enf11": (ENF, 11, "لا يُقبل طلب التنفيذ بموجب سند تنفيذي مضى على تاريخ استحقاقه أكثر من (عشر) سنوات"),
    "enf13": (ENF, 13, "فعلى طالب القيد استيفاء ما نقص خلال (عشرة) أيام عمل"),
    "enf18": (ENF, 18, "إذا مضت (خمسة) أيام عمل من تاريخ إبلاغ المنفذ ضده بأمر التنفيذ"),
    "reg13": (ENF_REG, 13, "على الدائن أن يخطر المدين"),
    "reg13_company": (ENF_REG, 13, "إذا كان المدين من الشخصيات الاعتبارية الخاصة"),
    "reg13_deceased": (ENF_REG, 13, "إذا توفّي المدين أو انعدمت أهليته"),
    "reg13_deferred": (ENF_REG, 13, "إذا كان الحق محل السند التنفيذي مؤجلًا عند إنشائه"),
    "sh31": (SHARIA, 31, "تختص المحاكم العامة بنظر جميع الدعاوى"),
    "sh31_rent": (SHARIA, 31, "دفع الأجرة"),
    "sh34": (SHARIA, 34, "المنازعات المتعلقة بعقود العمل والأجور والحقوق"),
    "sh36": (SHARIA, 36, "يكون الاختصاص للمحكمة التي يقع في نطاق اختصاصها مكان إقامة المدعى عليه"),
    "com16_1": (COMM, 16, "المنازعات التي تنشأ بين التجار بسبب أعمالهم التجارية"),
    "com16_2": (COMM, 16, "الدعاوى المقامة على التاجر في منازعات العقود التجارية"),
    "com19": (COMM, 19, "أن يخطر المدعي المدعى عليه كتابة بأداء الحق المدعى به قبل (خمسة عشر) يوماً"),
    "com24": (COMM, 24, "لا تسمع الدعاوى التي تختص بنظرها المحكمة بعد مضي (خمس) سنوات"),
    "comreg31": (COMM_REG, 31, "تزيد على خمسمائة ألف ريال"),
    "comreg51": (COMM_REG, 51, "يجب أن يكون رفع جميع الدعاوى التي تختص بنظرها المحكمة"),
    "comreg69": (COMM_REG, 69, "يجب أن يخطر المدعي المدعى عليه"),
    "comreg240": (COMM_REG, 240, "يجب أن يسبق نظر الدعاوى اليسيرة"),
    "civ204": (CIVIL, 204, "الالتزام المضاف إلى أجل لا يكون نافذاً إلا عند حلول الأجل"),
    "civ295": (CIVIL, 295, "لا تُسمع الدعوى به على المنكر بانقضاء (عشر) سنوات"),
    "civ297": (CIVIL, 297, "حقوق التّجار عن السلع والخدمات المقدمة لأشخاصٍ لا يتّجرونَ فيها"),
    "cost13": (COST, 13, "يتحمل المحكوم عليه قيمة التكاليف القضائية"),
    "costreg2": (COST_REG, 2, "تُقدّر التكاليف القضائية للدعوى المحددة القيمة"),
    "costreg5": (COST_REG, 5, "فتقدر التكاليف القضائية بنسبة اثنين في المائة"),
    "bog13": ("نظام ديوان المظالم", 13, "الدعاوى المتعلقة بالعقود التي تكون جهة الإدارة طرفا فيها"),
}


def resolve(key: str) -> dict | None:
    """النص من المكتبة نفسها أو من مصدر الخدمة، ولا شيء إن لم يعد موجوداً أو نافذاً."""
    if key == "decree_old_notes":
        s = services_guide.detail("enforcement")
        b = s["items"]["basis"][0] if s and s["items"]["basis"] else None
        return b and {"title": b["source_title"], "label": "البند خامساً", "quote": b["text"], "url": b["source_url"], "warning": None}
    title, no, phrase = REFS[key]
    want = arabic.normalize(phrase)
    a = q1("""SELECT a.id, a.document_id, a.label, a.text, d.title, d.legal_status, d.official_url FROM documents d JOIN articles a ON a.version_id=d.current_version_id
              WHERE d.title=? AND a.article_no=? AND d.is_enabled=1 AND d.org_id IS NULL AND d.is_demo=0
                AND d.legal_status IN ('in_force','amended','unverified') ORDER BY d.id DESC""", (title, no))
    if not a or want not in arabic.normalize(a["text"]):
        return None
    quote = next((ln.strip() for ln in a["text"].splitlines() if want in arabic.normalize(ln)), a["text"])
    return {"title": a["title"], "label": a["label"], "quote": quote, "document_id": a["document_id"], "article_id": a["id"], "url": a["official_url"],
            "warning": None if a["legal_status"] == "in_force" else f"حالة النفاذ في مكتبتنا: {library.LEGAL_STATUS[a['legal_status']]}"}


# ------------------------------------------------------------------ فهم الطلب
_CRIME = re.compile(r"\b(?:و|ب)?(?:ال)?(?:احتيال|نصب|نصبوا|سرق\w*|ابتزاز|ابتزني|تزوير|تهديد|هددني)\b")
_FAMILY = re.compile(r"\b(?:و|ب)?(?:ال)?(?:طلاق|خلع|نفقه|نفقات|حضانه|ميراث|ارث|تركه|مهر)\b")
_MONEY = re.compile(r"\b(?:و|ب|لي)?(?:ال)?(?:دين|ديون|ديني|سلف\w*|تسلف\w*|استلف\w*|اقرضت\w*|قرض|فلوس\w*|مبلغ\w*|ماليه|سند لامر|سندات لامر|كمبياله|كمبيالات|شيك\w*|فاتوره|فواتير|مستحقات\w*)\b"
                    r"|ما سدد|لم يسدد|رفض السداد|ما رجع\w* (?:لي )?حق|رواتب\w*|راتبي")
_ENFORCE = re.compile(r"\b(?:طلب|طلبات|انفذ|ينفذ|تقديم|اقدم)\b.*\bتنفيذ\b|\bتنفيذ (?:ال)?(?:حكم|سند|صك)|\bمحكمه التنفيذ\b")
_LAWSUIT = re.compile(r"\b(?:ال)?(?:دعوي|دعاوي|دعوه|قضيه)\b|\b(?:اشتكي|ارفع عليه|اقاضي|مقاضاه)\b")


def topic(text: str) -> str | None:
    t = arabic.normalize(text)
    if _CRIME.search(t) and not _LAWSUIT.search(t):
        return None
    if _MONEY.search(t) and not _FAMILY.search(t) and not _CRIME.search(t):
        return "money_claim"
    if _ENFORCE.search(t):
        return "enforcement"
    return "lawsuit" if _LAWSUIT.search(t) else None


# ------------------------------------------------------------------ الأسئلة
def path(answers: dict) -> list[str]:
    """الأسئلة اللازمة لهذه الإجابات بترتيبها. ينقص السؤال الذي لا يغير النتيجة."""
    seq = ["instrument"]
    ins = answers.get("instrument")
    if ins in (None, "unknown"):
        return seq
    seq.append("due")
    due = answers.get("due")
    if due is None or due == "no" or (due == "old" and ins in EXECUTIVE):
        return seq
    seq.append("debtor")
    if ins in EXECUTIVE or answers.get("debtor") in (None, "government"):
        return seq
    seq.append("origin")
    if answers.get("origin") == "vs_trader":
        seq.append("amount")
    return seq


def options(key: str) -> list[dict]:
    return [{"code": c, "label": lb} for c, lb in QUESTIONS[key]["options"]] + [UNKNOWN]


def next_question(answers: dict) -> dict | None:
    for n, key in enumerate(path(answers), 1):
        if key not in answers:
            return {"key": key, "number": n, "max": MAX_QUESTIONS, "question": QUESTIONS[key]["question"], "why": QUESTIONS[key]["why"], "options": options(key)}
    return None


def clean(answers: dict) -> dict:
    """يبقي الإجابات الصحيحة المتصلة من أول سؤال، ويسقط ما بعد أول نقص."""
    out: dict = {}
    while (nq := next_question(out)) and answers.get(nq["key"]) in {o["code"] for o in nq["options"]}:
        out[nq["key"]] = answers[nq["key"]]
    return out


# ------------------------------------------------------------------ النتيجة
def _result(outcome: str, title: str, service: str | None = None, court: str | None = None, points=(), gaps=(), needs=()) -> dict:
    """points: (قول، مراجع)، و(قول، None) لما لا يدّعي حكماً. القول الذي سقط أحد مراجعه لا يُعرض."""
    if any(resolve(k) is None for k in needs):
        return _result("unverified_basis", "لم نستطع التحقق من الأساس النظامي للمسار، فلا نحدد لك مساراً الآن.",
                       gaps=["النصوص التي يقوم عليها هذا المسار غير موجودة في مكتبة المنصة أو تغيّرت. يمكنك الاطلاع على خطوات الخدمتين كلاً على حدة من دليل الخدمات."])
    shown, gaps = [], list(gaps)
    for text, keys in points:
        refs = [resolve(k) for k in keys]
        if all(refs):
            shown.append({"text": text, "refs": refs})
        elif "سقطت معلومة" not in " ".join(gaps):
            gaps.append("سقطت معلومة أو أكثر من هذا المسار لأننا لم نجد نصها النافذ في المكتبة.")
    return {"outcome": outcome, "title": title, "court": court, "points": shown, "gaps": gaps, "service": services_guide.detail(service) if service else None}


COST_SUIT = ("رسوم الخدمة الإلكترونية شيء والتكاليف القضائية شيء آخر. تُقدَّر تكاليف الدعوى بنسبة من المبلغ المطالب به، ويتحملها المحكوم عليه.", ["costreg2", "cost13"])
COST_ENF = ("رسوم الخدمة الإلكترونية شيء والتكاليف القضائية شيء آخر. تكاليف طلب التنفيذ المالي 2% من المبلغ، لا تقل عن 500 ريال ولا تزيد على 10,000 ريال، ويتحملها المنفذ ضده ما لم يثبت أن الطالب غير مستحق.", ["costreg5"])
VENUE = ("الدعوى في الأصل أمام محكمة مكان إقامة المدعى عليه.", ["sh36"])


def _enforcement(a: dict) -> dict:
    basis = EXECUTIVE[a["instrument"]]
    if a["due"] == "no":
        return _result("not_due", "لا يُقدَّم طلب التنفيذ قبل حلول موعد السداد.", points=[("التنفيذ الجبري يكون لحق حلّ موعد أدائه.", ["enf7"])], needs=["enf7"])
    if a["due"] == "old":
        return _result("blocked", "طلب التنفيذ لا يُقبل بعد مضي أكثر من 10 سنوات على الاستحقاق.", points=[("مضي المدة يمنع قبول طلب التنفيذ.", ["enf11"])],
                       gaps=["لا نحدد هنا ما إذا كانت الدعوى العادية ما زالت متاحة لك، فذلك يتوقف على تفاصيل لم نسأل عنها."], needs=["enf11"])
    if a["debtor"] == "government":
        return _government()
    if a["instrument"] == "note_old" and services_guide.today() > OLD_NOTES_SAFE_UNTIL:
        return _result("undetermined", "لا نستطيع الجزم بأن السند غير المسجل ما زال سنداً تنفيذياً.",
                       points=[("كان السند الصادر قبل نفاذ النظام سنداً تنفيذياً لمدة سنة بعد نفاذه.", [basis])], gaps=["انقضت هذه السنة أو قاربت الانقضاء، فتحقق منها لدى محكمة التنفيذ."], needs=[basis])
    points = [("مستندك من السندات التي تُنفَّذ مباشرة، فلا تحتاج إلى دعوى لإثبات المبلغ أولاً.", [basis])]
    gaps = []
    if a["instrument"] == "note_old":
        points.append(("هذا الاستثناء لسنة واحدة بعد نفاذ النظام (نحو 28 أكتوبر 2026)، ويشترط أن يستوفي السند بقية شروطه النظامية. لا تؤخر الطلب.", [basis]))
        gaps.append("لا نفحص هنا صحة السند نفسه ولا اكتمال بياناته.")
    if a["due"] == "unknown":
        gaps.append("لم تؤكد حلول موعد السداد. لا يُقبل الطلب قبل حلوله.")
        points.append(("يشترط أن يكون موعد السداد قد حلّ.", ["enf7"]))
    if a["debtor"] == "company":
        points.append(("المدين شركة خاصة: أخطرها بطلب السداد قبل 5 أيام عمل على الأقل من تقديم الطلب.", ["reg13", "reg13_company"]))
    elif a["debtor"] == "deceased":
        points.append(("المدين متوفى: يوجَّه الإخطار إلى ورثته قبل 5 أيام عمل على الأقل من تقديم الطلب.", ["reg13", "reg13_deceased"]))
        gaps.append("لم نوثق بعد كيف تُدخل بيانات الورثة في شاشة المنفذ ضده.")
    else:
        points.append(("قد يلزمك إخطار المدين قبل 5 أيام عمل على الأقل من تقديم الطلب، ومن ذلك أن يكون المبلغ مؤجلاً عند إنشاء السند ثم حلّ موعده.", ["reg13", "reg13_deferred"]))
    if a["debtor"] == "unknown":
        points.append(("إن كان المدين شركة خاصة وجب الإخطار.", ["reg13", "reg13_company"]))
    points += [("إن نقص شيء في الطلب فلديك 10 أيام عمل من إبلاغك لإكماله، وإلا عُدّ مرفوضاً.", ["enf13"]),
               ("إذا لم ينفذ المدين خلال 5 أيام عمل من إبلاغه بأمر التنفيذ بدأت إجراءات التنفيذ الجبري.", ["enf18"]), COST_ENF]
    return _result("enforcement", "قدّم طلب تنفيذ مباشرة.", "enforcement", "محكمة التنفيذ", points, gaps, needs=[basis, "enf4", "enf7"])


def _government() -> dict:
    return _result("outside", "المطالبة على جهة حكومية لها جهة أخرى لم نوثق خطواتها بعد.", court="المحكمة الإدارية (ديوان المظالم) إن كان المبلغ عن عقد مع الجهة",
                   points=[("المحاكم الإدارية تنظر الدعاوى المتعلقة بالعقود التي تكون الجهة الحكومية طرفاً فيها.", ["bog13"])],
                   gaps=["خطوات التقديم لدى ديوان المظالم ليست في الدليل بعد، فلا نعرض لك خطوات غير موثقة."], needs=["bog13"])


def _lawsuit(a: dict) -> dict:
    if a["due"] == "no":
        return _result("not_due", "لم يحل موعد السداد، فلا نوجهك إلى دعوى بالمبلغ الآن.", points=[("الدين المؤجل لا ينفذ إلا عند حلول أجله.", ["civ204"])],
                       gaps=["للنظام حالات يسقط فيها الأجل قبل موعده لا نفحصها هنا."], needs=["civ204"])
    if a["debtor"] == "government":
        return _government()
    origin = a["origin"]
    if origin == "wage":
        return _result("outside", "المطالبة بالأجور لها مسار عمالي لم نوثق خطواته بعد.", court="المحكمة العمالية",
                       points=[("المحاكم العمالية هي المختصة بمنازعات عقود العمل والأجور.", ["sh34"])], gaps=["قد تسبق الدعوى العمالية إجراءات لم نوثقها في الدليل بعد."], needs=["sh34"])
    if origin == "rent":
        return _result("outside", "المطالبة بالإيجار لها تفاصيل لم نوثق خطواتها بعد.", court="المحكمة العامة عند رفع دعوى",
                       points=[("المحاكم العامة تنظر دعاوى دفع أجرة العقار.", ["sh31", "sh31_rent"])],
                       gaps=["قد يكون لعقد الإيجار الموثق إلكترونياً مسار تنفيذ مباشر، ولم نوثقه في الدليل بعد."], needs=["sh31", "sh31_rent"])
    if origin == "bank":
        return _result("outside", "منازعات البنوك والتمويل والتأمين لم نوثق مسارها بعد.", gaps=["قد تختص بها جهة غير المحاكم المعتادة، فلا نوجهك إلى مسار غير موثق."])
    points = [("مستندك الحالي ليس من السندات التي تُنفَّذ مباشرة، فالبداية دعوى تطلب فيها الحكم بالمبلغ. إذا صدر لك حكم نهائي قدّمت به طلب تنفيذ.", ["enf7", "enf7_judgment"])]
    if a["instrument"] == "note_new":
        points = [("السند لأمر أو الكمبيالة لا تُنفَّذ مباشرة إلا إذا كانت مسجلة في منصة إلكترونية وطنية، وسندك غير مسجل. فالبداية دعوى تطلب فيها الحكم بالمبلغ.", ["enf7_note"])]
    gaps, need = [], ["enf7"]
    general = [("المبلغ ليس مما تختص به محكمة أخرى، فتنظره المحكمة العامة.", ["sh31"]), VENUE]
    commercial = [("أخطر المدعى عليه كتابة بطلب السداد قبل 15 يوماً على الأقل من رفع الدعوى، إلا في حالات مستثناة منها الدعاوى اليسيرة.", ["com19", "comreg69"]),
                  ("الدعوى التجارية لا تُسمع بعد 5 سنوات من نشوء الحق، ما لم يقر المدعى عليه أو تقبل المحكمة العذر.", ["com24"]),
                  ("الدعاوى التجارية اليسيرة تسبقها إجراءات مصالحة ووساطة لا تزيد على 15 يوماً.", ["comreg240"])]
    court = "المحكمة العامة"
    if origin in ("personal", "trader_vs_person"):
        points += general
        need.append("sh31")
        if origin == "trader_vs_person":
            points.append(("انتبه للمدة: حقوق التاجر عن السلع والخدمات لغير التاجر لا تُسمع الدعوى بها على المنكر بعد سنة.", ["civ297"]))
    elif origin == "traders":
        court = "المحكمة التجارية"
        points += [("النزاع بين تاجرين بسبب أعمالهما التجارية تنظره المحكمة التجارية.", ["com16_1"]),
                   ("هذه الدعوى يرفعها محامٍ، ويُستثنى من ذلك الدعاوى اليسيرة.", ["comreg51"]), *commercial]
        need.append("com16_1")
    elif origin == "vs_trader" and a["amount"] == "yes":
        court = "المحكمة التجارية"
        points += [("الدعوى على تاجر في عقد تجاري تنظرها المحكمة التجارية متى زاد أصل المطالبة على 500 ألف ريال.", ["com16_2", "comreg31"]), *commercial]
        need += ["com16_2", "comreg31"]
    elif origin == "vs_trader" and a["amount"] == "no":
        points += [("المحكمة التجارية تنظر الدعوى على التاجر متى زاد أصل المطالبة على 500 ألف ريال، ومطالبتك دون ذلك.", ["comreg31"]), *general]
        need += ["comreg31", "sh31"]
    else:
        court = None
        gaps.append("لم تتحدد المحكمة المختصة من إجاباتك. لا تختر تصنيف الدعوى قبل أن تتأكد: بين تاجرين فهي تجارية، وفي التعامل الشخصي فهي عامة.")
        points += [("بين تاجرين بسبب أعمالهما: المحكمة التجارية.", ["com16_1"]), ("فيما لا تختص به محكمة أخرى: المحكمة العامة.", ["sh31"])]
        need += ["com16_1", "sh31"]
    if a["due"] == "old":
        gaps.append("مضت أكثر من 10 سنوات على الاستحقاق، فقد لا تُسمع الدعوى إن أنكر المدين ودفع بمرور المدة.")
        points.append(("الحق لا ينقضي بمرور الزمن، لكن الدعوى به لا تُسمع على المنكر بعد 10 سنوات إلا باستثناء.", ["civ295"]))
    if a["due"] == "unknown":
        gaps.append("لم تؤكد حلول موعد السداد، وهو ما يبنى عليه طلبك.")
    if a["debtor"] == "deceased":
        gaps.append("المدين متوفى، ولم نوثق بعد كيف تُرفع الدعوى على ورثته في ناجز.")
    if a["instrument"] == "none":
        gaps.append("لا يوجد لديك مستند مكتوب. لا نقدّر هنا كفاية ما لديك للإثبات.")
    points.append(COST_SUIT)
    return _result("lawsuit", "ارفع دعوى بصحيفة دعوى عبر ناجز.", "lawsuit", court, points, gaps, need)


def decide(answers: dict) -> dict:
    if answers["instrument"] == "unknown":
        return _result("undetermined", "نوع المستند هو ما يحدد طريقك، فاعرفه أولاً.",
                       points=[("طلب التنفيذ المباشر يحتاج سنداً تنفيذياً. من ذلك: الأحكام النهائية، ووثائق الصلح الموثقة، والشيكات، والعقود والإقرارات الموثقة، والسندات لأمر المسجلة إلكترونياً.",
                                ["enf7", "enf7_judgment", "enf7_settlement", "enf7_cheque", "enf7_notarized", "enf7_note"])],
                       gaps=["لا نفترض أن مستندك سند تنفيذي ولا أنه ليس كذلك. راجع نوعه ثم أعد الإجابة."])
    return _enforcement(answers) if answers["instrument"] in EXECUTIVE else _lawsuit(answers)


NO_GUIDE = "لا يوجد في الدليل حتى الآن شرح موثق لهذا الطلب، فلا نخمّن لك خطوات. الموثق حالياً: المطالبة بمبلغ مالي، وصحيفة الدعوى، وطلب التنفيذ."


def ask(text: str, answers: dict | None = None, forced: str | None = None) -> dict:
    kind = forced or topic(text)
    if kind == "money_claim":
        ans = clean(answers or {})
        nq = next_question(ans)
        given = [{"key": k, "question": QUESTIONS[k]["question"], "answer": next(o["label"] for o in options(k) if o["code"] == v)} for k, v in ans.items()]
        return {"topic": kind, "answers": ans, "given": given, "question": nq, "result": None if nq else decide(ans), "message": None}
    out = {"topic": kind, "answers": {}, "given": [], "question": None, "result": None, "message": None}
    if kind is None:
        return out | {"message": NO_GUIDE}
    if kind == "enforcement":
        return out | {"result": _result("service", "خطوات تقديم طلب التنفيذ.", kind, "محكمة التنفيذ", [("طلب التنفيذ يحتاج سنداً تنفيذياً حلّ موعد أدائه.", ["enf7"])],
                                        ["لم نتحقق من أن مستندك سند تنفيذي. إن كان طلبك مبلغاً مالياً فأجب عن أسئلة المطالبة المالية."])}
    return out | {"result": _result("service", "خطوات رفع صحيفة دعوى عبر ناجز.", kind, None, [VENUE],
                                    ["لم نحدد المحكمة المختصة لأن وصفك لا يوضح نوع النزاع. إن كان طلبك مبلغاً مالياً فأجب عن أسئلة المطالبة المالية."])}
