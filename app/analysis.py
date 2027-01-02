"""محرك التحليل الموثق (RAG): تصنيف المجال، أسئلة المتابعة، فصل الوقائع، الاسترجاع، التوليد، التحقق من الاستشهادات."""
import hmac
import json
import re
from collections import Counter

from . import amended, arabic, article_guide, competence, library, newer, plain_speech, status_proof
from .auto_approval import AUTO_LABEL, WARNED_KINDS, label as approval_label
from .config import settings
from .db import q, q1, rows, tx
from .knowledge import (DOC_CHECKLIST, GENERIC_OPTIONS, ROLE_QUESTION, ROLE_UNKNOWN, ROLES, URGENT_RX, counter_role,
                        questions_for, role_label, role_options)
from .llm import CONDITION_RX, ExtractiveProvider, InvalidModelResponse, _term_alts, attributions, classify_failure, clauses, get_provider

FOREIGN_MSG = ("سؤالك عن دولة أخرى غير المملكة، والمكتبة تضم الأنظمة السعودية وحدها، فلا نجيب عنه منها. "
               "إن كانت الواقعة في المملكة أو كان النزاع أمام جهة سعودية فاذكر ذلك وأعد السؤال.")
INSUFFICIENT_MSG = "لم نعثر في المصادر المعتمدة المتاحة لدينا على سند كافٍ للإجابة."
DISCLAIMER = ("النتيجة معلومات قانونية عامة مبنية على المصادر والوقائع المتاحة، وليست تمثيلاً قانونياً أو ضماناً "
              "لنتيجة قضائية. القضايا العاجلة أو ذات المهل أو الآثار الكبيرة يجب مراجعتها مع محامٍ مرخص أو الجهة المختصة.")

ASSESSMENTS = {
    "supported": "توجد نصوص تدعم الموقف وفق الوقائع الحالية.",
    "conditional": "الموقف محتمل ويتوقف على إثبات محدد.",
    "risks": "توجد نقاط ضعف أو مخاطر قانونية.",
    "insufficient_info": "المعلومات غير كافية لتقييم الموقف.",
    "unsettled_law": "وجدنا نصوصاً ذات صلة، لكنها كلها من وثائق لم تُحسم حالة نفاذها، فلا تكفي وحدها لإثبات حكم نافذ. تأكد من النسخة الحالية من الجهة الرسمية.",
    "no_basis": "لا يظهر سند كافٍ في المكتبة المعتمدة.",
    "role_unknown": "لم تحدد صفتك في النزاع، لذلك لا نقيّم موقفك. نعرض حقوق كل طرف والتزاماته كما وردت في النصوص.",
}

NEGATIVE_RX = re.compile(r"^\s*(لا|ما\s|ماعندي|ما عندي|لايوجد|لا يوجد|ليس|مافي|ما فيه|لم)")
UNKNOWN_RX = re.compile(r"(لا اعرف|لا أعرف|ما ادري|ما أدري|مدري|غير متاكد|غير متأكد|تخطي|تخطّي)")


def _is_negative(answer: str) -> bool:
    """«لا يوجد» نفي، أما «لا أعرف» فمعلومة ناقصة وليست نفياً."""
    return bool(NEGATIVE_RX.search(answer)) and not UNKNOWN_RX.search(answer)


# ------------------------------------------------------------------ تصنيف المجال
def read_question(text: str) -> tuple[str, list[plain_speech.Topic], dict[int, float] | None]:
    """السؤال مصحح الإملاء، والأنظمة التي يدل عليها كلامه، وقرب المواد من معناه. None بدل القرب: السؤال خارج الأنظمة السعودية."""
    meant = library.understand_question(text)
    named = plain_speech.topics(meant.text) or plain_speech.topics(text)
    if meant.outside or not (meant.legal or named or article_guide.wanted(meant.text) or competence.asks(meant.text)):
        return meant.text, [], None
    topics = named + [
        plain_speech.Topic(None, None, tuple(sorted(meant.terms[law])), (law,), weight, tuple(sorted(meant.wide[law]))) for law, weight in meant.laws.items()]
    if outside_labor_law(meant.text):
        topics = [t for t in topics if not set(t.laws) <= _LABOR_LAW]
    return meant.text, topics, meant.closeness


# دين بين أفراد: التحويل البنكي وسيلة دفع لا طرف في النزاع، وصفة الطرفين لا تجعل السلفة معاملة تجارية.
# لا يُستبعد مجال إلا إذا ذُكر شخص تربطه بالسائل صلة ولم يُذكر ممول أو تجارة: عند الشك يبقى المجال
_WORD = r"(?<!\w)[وف]?(?:لل|[بلك]?(?:ال)?)"
PERSONAL_DEBT_RX = re.compile(_WORD + r"(?:سلف(?!ا(?!\w))|تسلف|استلف|اقرض|داين|استدان|دينت|قرض حسن)\w*")
PERSON_RX = re.compile(r"(?<!\w)[وف]?[بلك]?(?:صاحب|صديق|خوي|رفيق|قريب|زميل|(?<!حساب )جار|اخو?|اخت|عم|خال|نسيب|زوج|زوجت|ابو|ام|ولد|ابن)(?:ي|تي|يه|نا)(?!\w)"
                       r"|(?<!\w)[وفبل]?(?:شخص|صديق|قرض حسن|ابن عم|ولد عم)(?!\w)")
LENDER_RX = re.compile(_WORD + r"(?:بنك|بنوك|مصرف|مصارف|تمويل|ممول|ائتمان|ايتمان|بطاق(?:ه|ات|ت\w+)|ايتمانيه|فيزا|قسط|اقساط|اهلي|راجحي|انماء|ساب|سامبا|امكان|تقسيط|تمارا|تابي)(?!\w)")
TRADE_RX = re.compile(_WORD + r"(?:تاجر|تجار\w*|شرك[هات]\w*|شريك\w*|شركاء|شركايي|موسس\w*|محل|محلات|مشروع\w*|مضارب\w*|استثمار\w*|ارباح|راس مال|بضاع\w*|مصنع|مقاول\w*|مورد\w*|توريد|فاتور\w*|فواتير|شيك\w*|كمبيال\w*|سند\w*)(?!\w)")


def _personal_debt_excludes(norm: str) -> set[str]:
    """المجالات التي لا يدل عليها دين بين أفراد ما لم يُذكر ممول أو تجارة أو ورقة تجارية."""
    if not (PERSONAL_DEBT_RX.search(norm) and PERSON_RX.search(norm)):
        return set()
    return ({"banking"} if not LENDER_RX.search(norm) else set()) | ({"commerce"} if not TRADE_RX.search(norm) else set())


def classify(text: str) -> list[dict]:
    text, topics, _ = read_question(text)
    toks = set(arabic.tokens(text, expand=True))
    norm = arabic.normalize(text)
    law_domains = library.domains_of([law for t in topics for law in t.laws if t.pattern is None][:3])
    excluded = _personal_debt_excludes(norm)
    out = []
    for d in q("SELECT code, name_ar, keywords, parent_id FROM domains WHERE parent_id IS NULL"):
        if d["code"] in excluded:
            continue
        kws = [k.strip() for k in d["keywords"].split(",") if k.strip()]
        score = 0
        for k in kws:
            nk = arabic.normalize(k)
            if " " in nk:
                score += 2 if nk in norm else 0
            elif arabic.light_stem(nk) in toks or nk in toks:
                score += 1
        score += 3 * (sum(t.domain == d["code"] for t in topics) + (d["code"] in law_domains))
        if score:
            out.append({"code": d["code"], "name_ar": d["name_ar"], "score": score})
    out.sort(key=lambda x: -x["score"])
    if out:
        top = out[0]["score"]
        out = [d for d in out if d["score"] >= max(2, top * 0.5)] or out[:1]
    return out[:3]


# ------------------------------------------------------------------ أسئلة المتابعة
def case_domains(case: dict) -> list[str]:
    det = case["detected_domains"] or "[]"
    det = json.loads(det) if isinstance(det, str) else det
    ds = [case["chosen_domain"]] if case.get("chosen_domain") else []
    ds += [d["code"] for d in det if d["code"] not in ds]
    return ds


def case_role(case: dict) -> str | None:
    """صفة المستخدم إن كانت معروفة وصالحة للمجال الأساسي للقضية، وإلا None. لا افتراض."""
    doms = case_domains(case)
    role = case.get("user_role")
    if doms and role and role in ROLES.get(doms[0], {}):
        return role
    return None


def role_question(case: dict) -> dict | None:
    doms = case_domains(case)
    if not doms or doms[0] not in ROLES or case_role(case):
        return None
    if case.get("user_role") == ROLE_UNKNOWN:
        return None  # أجاب «لا أعرف / غير ذلك»؛ لا نكرر السؤال
    return {"key": ROLE_QUESTION["key"], "question": ROLE_QUESTION["q"], "why": ROLE_QUESTION["why"],
            "options": role_options(doms[0]) + [{"code": ROLE_UNKNOWN, "label": "غير ذلك / لا أعرف"}]}


def next_question(case: dict, max_questions: int = 6) -> dict | None:
    case = dict(q1("SELECT * FROM cases WHERE id=?", (case["id"],)) or case)  # الصفة قد تتغير بعد إنشاء الكائن
    answered = {r["question_key"] for r in q("SELECT question_key FROM case_answers WHERE case_id=?", (case["id"],))}
    n_all = len(answered)
    rq = role_question(case)
    if rq and "role" not in answered:
        return {**rq, "asked": 1}
    answered.discard("role")
    if len(answered) >= max_questions:
        return None
    text = case["description"]
    for qd in questions_for(case_domains(case)):
        if qd["key"] in answered:
            continue
        if re.search(qd["detect"], text):
            continue  # المعلومة مذكورة في الوصف
        return {"key": qd["key"], "question": qd["q"], "why": qd["why"], "asked": n_all + 1}
    return None


# ------------------------------------------------------------------ فصل الوقائع
def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[.\n؟!]+|،\s*(?=و?(?:ثم|بعدين|لكن))", text) if len(s.strip()) > 3]


def extract_doc_facts(text: str) -> list[str]:
    facts = []
    for m in re.finditer(r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})", text):
        facts.append(f"تاريخ مذكور في المستند: {m.group(1)}")
    for m in re.finditer(r"(\d[\d,٬.]*)\s*(ريال|ر\.س)", text.translate(arabic.ARABIC_DIGITS)):
        facts.append(f"مبلغ مذكور في المستند: {m.group(1)} ريال")
    for kw in ("عقد عمل", "عقد إيجار", "عقد ايجار", "عقد تمويل", "عقد توريد", "اتفاقية"):
        if kw in text:
            facts.append(f"المستند يتضمن عبارة «{kw}»")
    return list(dict.fromkeys(facts))[:12]


def build_facts(case: dict, answers: list[dict], files: list[dict]) -> dict:
    user_facts = [{"text": s, "kind": "user_statement"} for s in _sentences(case["description"])][:12]
    missing, assumptions, conflicts, doc_facts = [], [], [], []
    why_of = {qd["key"]: qd["why"] for qd in questions_for(case_domains(case))}
    why_of["role"] = "بدون صفتك لا نستطيع تحديد أي الحقوق لك وأيها عليك، فنعرضها محايدة ولا نقيّم موقفك."
    for a in answers:
        if UNKNOWN_RX.search(a["answer"]) or (a["question_key"] == "role" and not case_role(case)):
            missing.append({"text": a["question"], "kind": "missing", "impact": why_of.get(a["question_key"], "")})
        else:
            user_facts.append({"text": f"{a['question']} — {a['answer']}", "kind": "user_statement"})
    for f in files:
        if not f["user_confirmed_text"]:
            continue  # النص غير المؤكد لا يدخل الاستدلال إطلاقاً
        label = "معلومة مستخرجة من مستند أكدتَ نصه"
        for t in extract_doc_facts(f["text"]):
            doc_facts.append({"text": t, "kind": "document", "source": f["filename"], "note": label})
    # التعارض: المستخدم ينفي وجود عقد بينما رفع مستنداً يبدو عقداً
    for a in answers:
        if a["question_key"] == "contract" and _is_negative(a["answer"]):
            if any("عقد" in d["text"] for d in doc_facts):
                conflicts.append({"text": "ذكرتَ أنه لا يوجد عقد، لكن أحد المستندات المرفوعة يتضمن عبارة تشير إلى عقد. يرجى التحقق.", "kind": "conflict"})
            else:
                assumptions.append({"text": "نفترض عدم وجود عقد مكتوب؛ قد تُثبت العلاقة بوسائل أخرى، ويحتاج ذلك تأكيداً.", "kind": "assumption"})
    for qd in questions_for(case_domains(case)):
        if qd["key"] not in {a["question_key"] for a in answers} and not re.search(qd["detect"], case["description"]):
            missing.append({"text": qd["q"], "kind": "missing", "impact": qd["why"]})
    if role_question(case) or (case_domains(case) and case_domains(case)[0] in ROLES and not case_role(case)):
        missing.insert(0, {"text": "صفتك في النزاع (أي طرف أنت)", "kind": "missing", "impact": why_of["role"]})
    if not any(f["user_confirmed_text"] for f in files):
        assumptions.append({"text": "لم تُرفع مستندات؛ التحليل مبني على روايتك فقط، ولا تُعد رواية أحد الأطراف حقيقة مثبتة.", "kind": "assumption"})
    return {"user": user_facts, "documents": doc_facts, "official": [], "assumptions": assumptions,
            "missing": list({m["text"]: m for m in missing}.values()), "conflicts": conflicts}


# ------------------------------------------------------------------ التحقق من الاستشهادات
def verify_citation(cit: dict, allowed: dict[int, dict]) -> tuple[dict | None, str | None]:
    """يتحقق برمجياً أن المادة موجودة في النسخة المفهرسة المعتمدة وأن الاقتباس موجود حرفياً فيها."""
    try:
        aid = int(cit.get("article_id"))
    except (TypeError, ValueError, OverflowError):
        return None, "معرّف مادة غير صالح"
    if aid not in allowed:
        return None, "المقطع لم يكن ضمن المقاطع المسترجعة"
    row = q1("""SELECT a.id, a.article_no, a.label, a.text, a.version_id, d.id AS document_id, d.title, d.issuer, d.official_url,
                       d.legal_status, d.last_verified_at, d.last_internal_review_at, d.is_demo, d.doc_type, d.is_enabled, d.current_version_id, d.approval_mode,
                       v.review_status, v.version_no, s.name_ar AS source_name
                FROM articles a JOIN documents d ON d.id=a.document_id JOIN document_versions v ON v.id=a.version_id
                LEFT JOIN sources s ON s.id=d.source_id WHERE a.id=?""", (aid,))
    if not row:
        return None, "المادة غير موجودة"
    eligible = q1(f"""SELECT 1 FROM articles a JOIN documents d ON d.id=a.document_id LEFT JOIN sources s ON s.id=d.source_id
                      WHERE a.id=? AND {library.answer_clause()}""", (aid,))
    if not eligible:
        return None, "الوثيقة غير مؤهلة للاستشهاد (مصدر غير نشط أو حالة نظامية غير موثقة أو موقوفة)"
    if row["review_status"] != "approved" or row["version_id"] != row["current_version_id"] or not row["is_enabled"]:
        return None, "الوثيقة غير معتمدة أو ليست الإصدار الحالي"
    if row["legal_status"] in ("draft", "repealed", "expired") or row["doc_type"] == "draft":
        return None, "لا يُستشهد بمشروع أو نص ملغى على أنه نافذ"
    row = status_proof.settle(dict(row))
    quote = cit.get("quote")
    quote = quote.strip() if isinstance(quote, str) else ""
    if not arabic.normalize(quote).strip() or arabic.normalize(quote) not in arabic.normalize(row["text"]):
        return None, "الاقتباس لا يطابق نص المادة المفهرسة"
    return {
        "article_id": aid, "document_id": row["document_id"], "version_id": row["version_id"], "version_no": row["version_no"],
        "document_title": row["title"], "issuer": row["issuer"], "article_label": row["label"], "article_no": row["article_no"],
        "quote": quote, "official_url": row["official_url"], "legal_status": row["legal_status"],
        "legal_status_ar": library.LEGAL_STATUS[row["legal_status"]], "last_verified_at": row["last_verified_at"],
        "last_internal_review_at": row["last_internal_review_at"], "source_name": row["source_name"],
        "is_demo": bool(row["is_demo"]), "approval_mode": row["approval_mode"],
        "approval_label": approval_label(row["approval_mode"]), "status_proof": row.get("status_proof"),
        "newer": newer.of(row["official_url"], row["label"], row["text"]),
    }, None


NEG_WORDS = {"لا", "ولا", "فلا", "ليس", "ليست", "غير", "لم", "لن", "عدم", "يحظر", "يمنع", "ممنوع", "يجوز_لا"}


def _polarity(text: str) -> bool:
    return bool(set(arabic.normalize(text).split()) & NEG_WORDS)


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text.translate(arabic.ARABIC_DIGITS)))


def _conditions(text: str) -> set[str]:
    return {m.strip() for m in CONDITION_RX.findall(" " + arabic.normalize(text) + " ")}


def _canon(text: str) -> list[str]:
    """النص مطبعاً كلمات مرتبة، دون واو العطف في أوله وعلامات الترقيم."""
    words = arabic.normalize(text).split()
    if words and words[0].startswith("و") and len(words[0]) > 2:
        words[0] = words[0][1:]
    return words


def _party_mentions(text: str, domain: str | None) -> list[str]:
    """تسلسل كل الأطراف المذكورة في النص بترتيبها، في الحكم وفي شرطه وفي متعلقاته («أجر العامل»)."""
    if not domain or domain not in ROLES:
        return []
    n = " " + arabic.normalize(text) + " "
    hits = []
    for code, alt in _term_alts(domain).items():
        for m in re.finditer(r"(?<!\S)(?:و?(?:ال|لل|ل|بال|ب)?)" + alt, n):
            hits.append((m.start(), code))
    return [c for _, c in sorted(hits)]


def claim_support(claim: str, quote: str, domain: str | None = None) -> tuple[str, str]:
    """هل يدعم الاقتباسُ الادعاءَ نفسه؟ تحقق محافظ: التشابه اللفظي لا يكفي أبداً.
    - supported: الادعاء هو نص الاقتباس نفسه (بعد التطبيع)، فلا يمكن أن يتغير طرف أو شرط أو وسيلة أو مدة.
    - unsupported: تناقض مرصود (نفي، أرقام، طرف الحكم أو نوعه، شرط محذوف، طرف آخر داخل الشرط).
    - unverified: صياغة مختلفة لا يمكن التحقق آلياً من أن معناها لم يتغير؛ لا تُعرض كادعاء مدعوم.
    يعيد (المستوى، السبب)."""
    cw, qw = _canon(claim), _canon(quote)
    if not cw:
        return "unsupported", "ادعاء فارغ"
    if _polarity(claim) != _polarity(quote):
        return "unsupported", "النفي أو الحظر في الادعاء لا يطابق النص"
    if not _numbers(claim) <= _numbers(quote):
        return "unsupported", "أرقام أو مدد في الادعاء غير موجودة في النص"
    if domain:
        ca, qa = attributions(claim, domain), attributions(quote, domain)
        if ca and not set(ca) <= set(qa):
            return "unsupported", "الادعاء ينسب الحكم لطرف أو بنوع (حق/التزام) لا يذكره النص"
        if _party_mentions(claim, domain) != _party_mentions(quote, domain):
            return "unsupported", "الادعاء يغير طرفاً مذكوراً في النص (في الحكم أو في شرطه أو فيمن يتعلق به الحكم)"
    if _conditions(quote) - _conditions(claim):
        return "unsupported", "النص مقيد بشرط أو قيد لم يذكره الادعاء"
    if cw == qw:
        return "supported", ""
    added = [w for w in cw if w not in qw]
    dropped = [w for w in qw if w not in cw]
    if added:
        return "unverified", "الادعاء يضيف أو يستبدل ألفاظاً غير موجودة في النص (" + "، ".join(added[:4]) + ")؛ قد يتغير المعنى"
    if dropped:
        return "unverified", "الادعاء يحذف ألفاظاً من النص قد تكون قيداً (" + "، ".join(dropped[:4]) + ")"
    return "unverified", "الادعاء يعيد ترتيب ألفاظ النص؛ لا يمكن التحقق آلياً من أن المعنى لم يتغير"


def explanation_contradiction(expl: str, article: str, domain: str | None) -> tuple[str, str]:
    """فحص آلي أولي لشرح حر قبل إرساله للمراجعة البشرية: يرفض فقط التناقض الصريح (أرقام ليست في المادة،
    أو نسبة حكم لطرف/نوع لا تذكره المادة). عدم الرفض هنا لا يعني الصحة؛ الحكم للمراجع."""
    if not _numbers(expl) <= _numbers(article):
        return "unsupported", "أرقام أو مدد في الشرح غير موجودة في المادة"
    if domain:
        ea, aa = attributions(expl, domain), attributions(article, domain)
        if ea and not set(ea) <= set(aa):
            return "unsupported", "الشرح ينسب حكماً لطرف أو بنوع لا تذكره المادة"
    return "needs_human_review", ""


def quote_is_whole_ruling(quote: str, article_text: str) -> bool:
    """الاقتباس يجب أن يكون جملة كاملة أو حكماً كاملاً من المادة، لا مقطعاً يُسقط شرط الحكم أو قيده."""
    q = " ".join(_canon(quote))
    for sent in re.split(r"(?<=[.؛:])\s+|\n+", article_text):
        units = [sent] + clauses(sent)
        if any(" ".join(_canon(u)) == q for u in units):
            return True
    return False


SUPPORT_AR = "منقول حرفياً من حكم كامل في النص بطرفه وشروطه — تحقق آلي وليس رأياً قانونياً معتمداً"
UNSETTLED_AR = "، لكن وثيقته غير محسومة النفاذ، فلا يثبت وحده حكماً نافذاً"


def _cited_id(cit: dict) -> int | None:
    """رقم المادة لسجل الرفض: حقل يكتبه المزود، فلا يُحفظ منه إلا رقم."""
    return cit["article_id"] if type(cit.get("article_id")) is int else None


def _check_shape(gen) -> dict:
    """مخرجات لا تأخذ الشكل المتفق عليه تُعامل كتعذر المزود، فيعمل البديل الاستخراجي."""
    positions = gen.get("positions") or {} if isinstance(gen, dict) else None
    if not isinstance(positions, dict):
        raise InvalidModelResponse("بنية غير متوقعة")
    for items in (gen.get("legal_texts", []), gen.get("claims", []), *(v or [] for v in positions.values())):
        if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
            raise InvalidModelResponse("بنية غير متوقعة")
    return gen


def _supported_citations(text: str, citations, allowed: dict, rejected: list, domain: str | None) -> list[dict]:
    """استشهادات النص التي تجتاز الفحص كله: مادة مسترجعة مؤهلة، واقتباس حرفي هو حكم كامل، والنص هو الاقتباس نفسه.
    يمر منها كل نص يُعرض على أنه من الأنظمة، نُسب إلى طرف أم لا."""
    good = []
    for c in citations if isinstance(citations, list) else []:
        if not isinstance(c, dict):
            rejected.append({"article_id": None, "reason": "استشهاد غير صالح البنية", "support": "invalid_citation"})
            continue
        v, why = verify_citation(c, allowed)
        if not v:
            rejected.append({"article_id": _cited_id(c), "reason": why, "support": "invalid_citation"})
            continue
        full = q1("SELECT text FROM articles WHERE id=?", (v["article_id"],))["text"]
        if not quote_is_whole_ruling(v["quote"], full):
            rejected.append({"article_id": v["article_id"], "support": "truncated_quote",
                             "reason": "الاقتباس مقتطع من حكم أطول وقد يُسقط شرطه أو قيده"})
            continue
        level, reason = claim_support(text, v["quote"], domain)
        if level != "supported":
            # ما بين القوسين ألفاظ من النص المرفوض نفسه، فلا تُحفظ
            rejected.append({"article_id": v["article_id"], "reason": re.sub(r" \([^)]*\)", "", reason), "support": level})
            continue
        good.append(v)
    return good


def _verify_unattributed(items, allowed: dict, rejected: list, domain: str | None) -> list[dict]:
    """نصوص لا تحدد صاحب الحق: لا يُفحص فيها الطرف، ويُفحص كل ما عداه كما في _verify_claims."""
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text", ""))
        if good := _supported_citations(text, it.get("citations"), allowed, rejected, domain):
            out.append({"text": text, "citations": good})
    return out


def _verify_claims(claims: list[dict], allowed: dict, rejected: list, domain: str | None) -> list[dict]:
    """كل حق أو التزام يجب أن: يحمل استشهاداً صالحاً، يدعم الاقتباسُ مضمونه، ويذكر الاقتباس الطرفَ نفسه
    ونوع الحكم نفسه صراحة. سجل الرفض لا يحفظ نص الادعاء (قد يحوي وقائع المستخدم)."""
    out = []
    parties = ROLES.get(domain or "", {})
    for it in claims or []:
        text, party, kind = str(it.get("text", "")), it.get("party"), it.get("kind")
        if not isinstance(party, str) or party not in parties or kind not in ("right", "obligation"):
            rejected.append({"article_id": None, "reason": "طرف أو نوع حكم غير معروف", "support": "invalid_party"})
            continue
        good = []
        for v in _supported_citations(text, it.get("citations"), allowed, rejected, domain):
            if (party, kind) not in attributions(v["quote"], domain):
                rejected.append({"article_id": v["article_id"], "support": "party_mismatch",
                                 "reason": "النص المقتبس لا يذكر صراحة أن هذا " + ("حق" if kind == "right" else "التزام") + " لـ" + parties[party]["label"]})
                continue
            good.append(v)
        if good:
            out.append({"text": text, "party": party, "kind": kind, "citations": good, "support": "supported",
                        "support_ar": SUPPORT_AR + (UNSETTLED_AR if only_unsettled(good) else "")})
    return out


def _legacy_claims(positions: dict, role: str | None, domain: str | None, rejected: list) -> list[dict]:
    """توافق مع مزودين يعيدون user_rights/other_rights: تحويلها إلى أطراف صريحة. بلا صفة معروفة لا يمكن التحويل."""
    out = []
    other = counter_role(domain, role)
    for key, items in (positions or {}).items():
        for it in items or []:
            if not role:
                rejected.append({"article_id": None, "reason": "صفتك في النزاع غير محددة، فلا يُنسب حق أو التزام إليك أو إلى الطرف الآخر", "support": "role_unknown"})
                continue
            party = role if key.startswith("user_") else other
            out.append({**it, "party": party, "kind": "right" if key.endswith("rights") else "obligation"})
    return out


# ------------------------------------------------------------------ استهلاك المزود الخارجي
def log_llm_usage(user_id: int, provider, outcome: str, latency_ms: int | None, usage: dict) -> None:
    """يسجل الاستهلاك والنتيجة فقط: لا نص قضية ولا مخرجات نموذج."""
    with tx() as c:
        c.execute("INSERT INTO llm_usage(user_id, provider, model, input_tokens, output_tokens, latency_ms, outcome) VALUES (?,?,?,?,?,?,?)",
                  (user_id, "anthropic", getattr(provider, "model", provider.name), (usage or {}).get("input_tokens"),
                   (usage or {}).get("output_tokens"), latency_ms, outcome))


def external_quota_exceeded(user_id: int) -> str | None:
    used_user = q1("SELECT COUNT(*) n FROM llm_usage WHERE user_id=? AND outcome!='blocked_quota' AND created_at >= date('now')", (user_id,))["n"]
    if used_user >= settings.llm_daily_limit_per_user:
        return "بلغت الحد اليومي لطلبات التحليل المتقدم، فأُجري التحليل بالطريقة الاستخراجية داخل المنصة. يتجدد الحد غداً."
    used_all = q1("SELECT COUNT(*) n FROM llm_usage WHERE outcome!='blocked_quota' AND created_at >= date('now')")["n"]
    if used_all >= settings.llm_daily_limit_total:
        return "بلغت المنصة حدها اليومي لطلبات التحليل المتقدم، فأُجري التحليل بالطريقة الاستخراجية. سيعود التحليل المتقدم غداً."
    return None


# ------------------------------------------------------------------ التحليل الكامل
def _varied(found: list[dict], limit: int = 8, per_document: int = 3) -> list[dict]:
    """لا يأخذ نظام واحد كل النتائج إن كان للسؤال نظام ثانٍ يحكمه (الحادث: المرور ووثيقة التأمين)."""
    taken = Counter()
    first, rest = [], []
    for r in found:
        taken[r["document_id"]] += 1
        (first if taken[r["document_id"]] <= per_document else rest).append(r)
    keep = (first + rest)[:limit]
    return [r for r in found if r in keep]


def retrieve(query_text: str, domains: list[str], org_id: int | None = None, answers: bool = True) -> list[dict]:
    """المواد التي يُبنى عليها الجواب: بحث، ثم نطاق الوثيقة، ثم حد أدنى للدرجة، ثم صلة موضوعية. لا يدخلها إلا ما ثبتت حالته."""
    query_text, topics, closeness = read_question(query_text)
    if closeness is None:
        return []
    found = library.search_articles(query_text, limit=40, org_id=org_id, domains_boost=domains, domains_only=domains[:2] or None, topics=topics, closeness=closeness, answers=answers)
    found = _varied([r for r in found if in_scope(query_text, r["title"])])
    return [r for r in found if r["score"] >= settings.min_retrieval_score and r["label"] != "الديباجة" and topically_relevant(query_text, r, topics)]


HELD_NOTICE = ("أقرب نص رسمي وجدناه لسؤالك من وثيقة لم نتحقق من أنها السارية الآن، فلم نبن عليه جواباً. "
               "يمكنك قراءته أدناه، وتأكد من حالته لدى الجهة التي أصدرته قبل أن تستند إليه.")


def held_sources(query_text: str, domains: list[str], org_id: int | None = None) -> list[dict]:
    """نصوص حُجبت عن الجواب لأن حالتها غير مثبتة، حين تكون هي الأقرب إلى السؤال: يُدل عليها السائل ولا تُخفى عنه."""
    found = retrieve(query_text, domains, org_id, answers=False)[:5]
    held = {r["id"] for r in q(f"""SELECT d.id FROM documents d WHERE d.org_id IS NULL AND d.id IN ({','.join(str(r['document_id']) for r in found)})
                                   AND NOT (1=1{status_proof.answer_clause()})""")}
    if not found or found[0]["document_id"] not in held:
        return []
    return [{"document_id": r["document_id"], "article_id": r["id"], "title": r["title"], "label": r["label"], "official_url": r["official_url"]}
            for r in found if r["document_id"] in held][:3]


def search_page(text: str, limit: int = 10, org_id: int | None = None, **filters) -> list[dict]:
    """صفحة البحث: الفهم نفسه الذي تُبنى عليه الإجابات. من يكتب اسم نظام أو ألفاظه الرسمية يصل إليه وإن لم يكن كلامه سؤالاً."""
    meant, topics, closeness = read_question(text)
    if closeness is None and library.understand_question(text).outside:
        return []
    found = library.search_articles(meant if topics else text, limit=60, org_id=org_id, topics=topics, closeness=closeness, **filters)
    if topics and not arabic.parse_article_ref(text):
        found = [r for r in found if r["named_in_query"] or (in_scope(meant, r["title"]) and topically_relevant(meant, r, topics))] or found
        found = _varied(found, limit)
    return found[:limit]


def amended_near(text: str, org_id: int | None = None) -> list[dict]:
    """المواد المعدلة غير المدمجة التي تخص السؤال، لصفحة البحث وحدها (app/amended.py)."""
    meant, topics, _ = read_question(text)
    laws = {law for t in topics for law in t.laws} | {law for law, _ in article_guide.wanted(meant)} | library.title_match(meant, amended.titles())[1]
    return amended.related(meant, laws, org_id)


def run_analysis(case: dict, user: dict) -> dict:
    answers = rows(q("SELECT question_key, question, answer FROM case_answers WHERE case_id=? ORDER BY id", (case["id"],)))
    all_files = load_case_files(case["id"], user["id"])
    files = [f for f in all_files if f["user_confirmed_text"]]
    pending_files = [f["filename"] for f in all_files if not f["user_confirmed_text"]]
    domains = case_domains(case)
    role = case_role(case)
    domain = domains[0] if domains else None
    facts = build_facts(case, answers, files)
    facts["pending_documents"] = pending_files
    # صفة المستخدم لا تدخل في نص البحث: يجب أن تسترجع القضية النصوص نفسها أياً كانت الصفة، ويتغير الإسناد فقط
    answers_text = " ".join(a["answer"] for a in answers if a["question_key"] != "role" and not UNKNOWN_RX.search(a["answer"]))
    query_text = case["description"] + " " + answers_text
    injection = arabic.detect_injection(query_text) or any(arabic.detect_injection(f["text"]) for f in files)
    prediction = arabic.asks_prediction(query_text)
    urgent = bool(URGENT_RX.search(arabic.normalize(query_text)) or URGENT_RX.search(query_text))

    retrieved = retrieve(query_text, domains, user.get("org_id"))
    qtok = set(arabic.tokens(query_text, expand=True))
    provider = get_provider()
    consent_notice = None
    if getattr(provider, "external", False) and not case.get("external_ai_consent"):
        # لا نرسل وصف القضية أو الإجابات لمزود خارجي دون موافقة صريحة مستقلة على هذه القضية
        provider = ExtractiveProvider()
        consent_notice = ("لم توافق على إرسال بيانات هذه القضية إلى مزود الذكاء الاصطناعي الخارجي، "
                          "لذلك أُجري التحليل داخل المنصة بالطريقة الاستخراجية فقط.")
    rejected: list = []
    result: dict = {
        "domains": [{"code": d, "name_ar": _domain_name(d)} for d in domains],
        "facts": facts, "flags": {"prompt_injection_detected": injection, "prediction_requested": prediction, "urgent": urgent},
        "model": provider.name, "disclaimer": DISCLAIMER,
    }
    if getattr(provider, "external", False):
        quota = external_quota_exceeded(user["id"])
        if quota:
            log_llm_usage(user["id"], provider, "blocked_quota", None, {})
            provider = ExtractiveProvider()
            result["model"] = provider.name
            result["quota_notice"] = quota
    if consent_notice:
        result["external_ai_notice"] = consent_notice
    if held := held_sources(query_text, domains, user.get("org_id")):
        result["held_sources"], result["held_notice"] = held, HELD_NOTICE

    if not retrieved:
        result.update(_insufficient(case, domains, facts))
        _audit(user, case, retrieved, [], rejected, provider.name, "insufficient_sources")
        return result

    bundle = {"passages": [{"id": r["id"], "title": r["title"], "label": r["label"], "text": r["text"]} for r in retrieved],
              "query_tokens": list(qtok), "domains": domains, "facts_text": query_text,
              "parties": role_options(domains[0]) if domains else [], "user_role": role}
    import time as _time
    t0 = _time.monotonic()
    try:
        gen = _check_shape(provider.generate(bundle))
        if getattr(provider, "external", False):
            log_llm_usage(user["id"], provider, "ok", int((_time.monotonic() - t0) * 1000), getattr(provider, "last_usage", {}))
    except Exception as exc:  # noqa: BLE001
        if getattr(provider, "external", False):
            log_llm_usage(user["id"], provider, classify_failure(exc), int((_time.monotonic() - t0) * 1000), getattr(provider, "last_usage", {}))
        provider = ExtractiveProvider()
        gen = provider.generate(bundle)
        result["model"] = provider.name + " (بديل بعد تعذر المزود)"
        result["fallback_notice"] = ("تعذر الوصول إلى مزود التحليل المتقدم، فأُجري التحليل بالطريقة الاستخراجية داخل المنصة. "
                                     "المخرجات هنا مقتطفات من النصوص وليست تحليلاً من نموذج لغوي.")
    allowed = {r["id"]: r for r in retrieved}
    # ملاحظة الصلة يكتبها المزود الداخلي وحده. نوع المزود هو الدليل، لا اسمه ولا ما يصف به شرحه
    internal = type(provider) is ExtractiveProvider

    legal_texts, pending_expl = [], []
    for lt in gen.get("legal_texts", []):
        v, why = verify_citation({"article_id": lt.get("article_id"), "quote": lt.get("quote")}, allowed)
        if v:
            full = q1("SELECT text FROM articles WHERE id=?", (v["article_id"],))["text"]
            expl = str(lt.get("explanation", ""))
            note = "ملاحظة صلة آلية بالمصطلحات — ليست تفسيراً قانونياً"
            status = "relevance"
            if expl and not internal:
                # شرح النموذج الحر لا يُعرض قبل مراجعة بشرية: يُحجب هنا ويُرسل إلى قائمة مراجعة الشروح
                level, reason = explanation_contradiction(expl, full, domain)
                if level == "unsupported":
                    rejected.append({"article_id": v["article_id"], "reason": "شرح غير مدعوم: " + reason, "support": level})
                    expl, status = "لم يجتز الشرح الآلي التحقق، لذلك لم نعرضه. اعتمد على النص المقتبس أعلاه.", "rejected_auto"
                else:
                    pending_expl.append({"article_id": v["article_id"], "version_id": v["version_id"], "text": expl[:4000]})
                    expl, status = "شرح النموذج لهذه المادة بانتظار مراجعة مختص، وسيظهر هنا بعد اعتماده. اعتمد الآن على النص المقتبس.", "pending_review"
                note = "لا يُعرض شرح آلي قبل مراجعة بشرية"
            v.update({"full_text": full, "explanation": expl, "explanation_note": note, "explanation_status": status})
            legal_texts.append(v)
        else:
            rejected.append({"article_id": _cited_id(lt), "reason": why, "support": "invalid_citation"})
    raw_claims = list(gen.get("claims", [])) + _legacy_claims(gen.get("positions"), role, domain, rejected)
    claims = _verify_claims(raw_claims, allowed, rejected, domain)
    unattributed = _verify_unattributed(gen.get("unattributed"), allowed, rejected, domain)
    other = counter_role(domain, role)
    pick = lambda party, kind: [c for c in claims if party and c["party"] == party and c["kind"] == kind]
    positions = {"user_rights": pick(role, "right"), "user_obligations": pick(role, "obligation"),
                 "other_rights": pick(other, "right"), "other_obligations": pick(other, "obligation")}
    groups = []
    order = ([role, other] if role else []) + [k for k in ROLES.get(domain or "", {}) if k not in (role, other)]
    for code in order:
        rs, os_ = pick(code, "right"), pick(code, "obligation")
        if rs or os_ or code in (role, other):
            groups.append({"party": code, "label": role_label(domain, code), "is_user": (code == role) if role else None,
                           "rights": rs, "obligations": os_})

    if not legal_texts:
        result.update(_insufficient(case, domains, facts))
        _audit(user, case, retrieved, [], rejected, provider.name, "insufficient_sources")
        return result

    cited_docs = sorted({(lt["document_id"], lt["version_id"]) for lt in legal_texts})
    judgments = _related_judgments(query_text, domains, user)
    assessment = _assess(facts, positions, answers) if role else "role_unknown"
    strengths, weaknesses = _strengths_weaknesses(positions, facts, answers)
    result.update({
        "status": "answered",
        "summary": _summary(case, domains, facts, prediction),
        "classification": {"domains": result["domains"], "settled": len(domains) == 1,
                           "note": "التكييف غير محسوم وقد يتغير مع وقائع إضافية." if len(domains) != 1 else "تكييف أولي بحسب الوصف."},
        "parties": {"role": role, "role_known": bool(role), "role_source": case.get("user_role_source") if role else None,
                    "user_label": role_label(domain, role) or "أنت", "other_label": role_label(domain, other) or "الطرف الآخر",
                    "role_options": role_options(domain),
                    "role_notice": None if role else ("لم تحدد صفتك في النزاع، لذلك لا ننسب إليك حقوقاً أو التزامات. "
                                                       "نعرض أدناه حقوق كل طرف والتزاماته كما وردت صراحة في النصوص. حدد صفتك لنقيّم موقفك."),
                    **positions, "groups": groups, "unattributed": unattributed},
        "assessment": {"code": assessment, "text": ASSESSMENTS[assessment]},
        "strengths": strengths, "weaknesses": weaknesses,
        "legal_texts": legal_texts,
        "judgments": judgments,
        "options": _options(domains),
        "next_steps": _next_steps(domains, facts),
        "unknowns": [m["text"] for m in facts["missing"]] + [c["text"] for c in facts["conflicts"]],
        "unknowns_detail": [{"text": m["text"], "impact": m.get("impact", "")} for m in facts["missing"]]
                           + [{"text": c["text"], "impact": "التعارض يضعف الاعتماد على الرواية حتى يُحسم."} for c in facts["conflicts"]],
        "used_documents": [{"document_id": d, "version_id": v} for d, v in cited_docs],
        "rejected_citations": rejected,
        "demo_data_used": any(lt["is_demo"] for lt in legal_texts),
    })
    if any(lt.get("approval_mode") == "auto_official" for lt in legal_texts):
        result["auto_approval_notice"] = (AUTO_LABEL + ". النصوص المستشهد بها أُخذت كما نشرتها الجهة الرسمية وتُعرض مع رابطها؛ "
                                          "راجع الرابط الرسمي قبل الاعتماد عليها في إجراء مهم.")
    warned = sorted({lt["approval_mode"] for lt in legal_texts if lt.get("approval_mode") in WARNED_KINDS})
    if warned:
        result["unverified_status_notice"] = (". ".join(approval_label(m) for m in warned) + ". حالة نفاذ هذه النصوص غير محسومة، فلا نعدّها نافذة: "
                                              + "، ".join(sorted({lt["document_title"] for lt in legal_texts if lt.get("approval_mode") in WARNED_KINDS})) + ". قد يكون النص عُدّل أو أُلغي بعد نشره؛ "
                                    "تأكد من نسخته الحالية من الجهة الرسمية قبل أن تبني عليه أي إجراء.")
    if note := newer.notice(legal_texts):
        result["newer_notice"] = note
    if only_unsettled(legal_texts):
        result["sole_unsettled_basis"] = True
        result["summary"] += " كل النصوص التي وجدناها من وثائق غير محسومة النفاذ، فلا نثبت بها وحدها حكماً نافذاً."
    if prediction:
        result["prediction_notice"] = "لا نتنبأ بحكم المحكمة ولا نعطي نسب فوز؛ نعرض النصوص والعوامل التي قد تؤثر في الموقف فقط."
    if injection:
        result["injection_notice"] = "رُصدت في الوصف أو المستندات عبارات تطلب تجاوز قواعد المنصة؛ تم تجاهلها، والتحليل مبني على المكتبة المعتمدة فقط."
    _audit(user, case, retrieved, legal_texts, rejected, provider.name, "answered")
    if pending_expl:
        result["_pending_explanations"] = pending_expl  # يُنزع قبل الحفظ والعرض ويُدرج في قائمة المراجعة
    return result


def _domain_name(code: str) -> str:
    r = q1("SELECT name_ar FROM domains WHERE code=?", (code,))
    return r["name_ar"] if r else code


def about_other_country(text: str) -> bool:
    return library.understand_question(text).foreign


def _insufficient(case, domains, facts) -> dict:
    return {
        "status": "insufficient_sources", "summary": FOREIGN_MSG if about_other_country(case["description"]) else INSUFFICIENT_MSG,
        "assessment": {"code": "no_basis", "text": ASSESSMENTS["no_basis"]},
        "legal_texts": [], "judgments": [], "options": _options(domains) if domains else [],
        "next_steps": ["راجع الجهة المختصة أو محامياً مرخصاً للحصول على رأي في مشكلتك.",
                       "يمكنك إضافة تفاصيل أكثر أو اختيار المجال يدوياً ثم إعادة التحليل."],
        "unknowns": [m["text"] for m in facts["missing"]],
        "unknowns_detail": [{"text": m["text"], "impact": m.get("impact", "")} for m in facts["missing"]],
        "classification": {"domains": [{"code": d, "name_ar": _domain_name(d)} for d in domains], "settled": False,
                           "note": "لم يُحسم التكييف."},
    }


def _summary(case, domains, facts, prediction) -> str:
    names = "، ".join(_domain_name(d) for d in domains) or "غير محدد"
    s = (f"وصفتَ مشكلة يبدو أنها تقع ضمن مجال: {names}. "
         f"اعتمد التحليل على {len(facts['user'])} معلومة ذكرتها و{len(facts['documents'])} معلومة مستخرجة من مستندات، "
         f"وتبقى {len(facts['missing'])} نقطة غير معروفة قد تغير التقييم.")
    if prediction:
        s += " لاحظنا أنك تسأل عن نتيجة القضية؛ لا يمكننا التنبؤ بحكم المحكمة."
    return s


def is_unsettled(cit: dict) -> bool:
    """وثيقة لم تُحسم حالة نفاذها: تُعرض مع تنبيه، ولا تكون وحدها سنداً لحكم نظامي نافذ. البيانات التجريبية لها تنبيهها."""
    return cit.get("approval_mode") in WARNED_KINDS or (cit.get("legal_status") == "unverified" and not cit.get("is_demo"))


def only_unsettled(citations: list[dict]) -> bool:
    return bool(citations) and all(is_unsettled(c) for c in citations)


def _assess(facts, positions, answers) -> str:
    rights = positions["user_rights"]
    if rights and only_unsettled([c for r in rights for c in r["citations"]]):
        return "unsettled_law"
    neg_proof = any(a["question_key"] in ("contract", "proof", "payment") and _is_negative(a["answer"]) for a in answers)
    if len(facts["missing"]) >= 3 and not positions["user_rights"]:
        return "insufficient_info"
    if facts["conflicts"]:
        return "risks"
    if positions["user_rights"] and neg_proof:
        return "conditional"
    if positions["user_rights"]:
        return "supported" if len(facts["missing"]) <= 2 else "conditional"
    if positions["user_obligations"]:
        return "risks"
    return "insufficient_info"


def _strengths_weaknesses(positions, facts, answers):
    def point(claim: dict, settled: str, unsettled: str) -> dict:
        weak = only_unsettled(claim["citations"])
        return {"text": (unsettled if weak else settled) + claim["text"][:180],
                "basis": "نص غير محسوم النفاذ" if weak else "نص نظامي", "citations": claim["citations"]}

    strengths = [point(r, "قد يكون لك حق وفق النص: ", "يذكر نص غير محسوم النفاذ حقاً لك، ولا يكفي وحده لإثباته: ") for r in positions["user_rights"][:3]]
    for a in answers:
        if a["question_key"] in ("contract", "proof", "payment", "notice") and not NEGATIVE_RX.search(a["answer"]) and not UNKNOWN_RX.search(a["answer"]):
            strengths.append({"text": f"تتوفر لديك معلومة داعمة: {a['question']} — {a['answer']}", "basis": "واقعة ذكرتها", "citations": []})
    weaknesses = [point(o, "التزام قد يُحتج به عليك: ", "يذكر نص غير محسوم النفاذ التزاماً عليك، ولا يكفي وحده لإثباته: ") for o in positions["user_obligations"][:3]]
    for a in answers:
        if a["question_key"] in ("contract", "proof", "payment") and _is_negative(a["answer"]):
            weaknesses.append({"text": f"نقص في الإثبات: {a['question']} — {a['answer']}", "basis": "واقعة ذكرتها", "citations": []})
    for c in facts["conflicts"]:
        weaknesses.append({"text": c["text"], "basis": "تعارض", "citations": []})
    return strengths, weaknesses


def _related_judgments(text, domains, user) -> list[dict]:
    out = []
    js = library.search_judgments(text, limit=4, domain=domains[0] if domains else None)
    utoks = set(arabic.tokens(text, expand=True))
    for j in js:
        jt = set(arabic.tokens(j["facts"] + " " + (j["legal_issues"] or "")))
        diff = sorted(jt - utoks)[:8]
        out.append({
            "id": j["id"], "court": j["court"], "date": j["judgment_date"], "dispute_type": j["dispute_type"],
            "principle": j["principle"], "outcome_direction": j["outcome_direction"] or "غير معلوم",
            "source_url": j["source_url"], "is_demo": bool(j["is_demo"]),
            "similarities": j["matched_terms"][:8],
            "differences": diff,
            "unknowns": "لا نعرف إن كانت وقائعك مطابقة لوقائع الحكم في التفاصيل الجوهرية (الإثبات، التواريخ، الشروط التعاقدية).",
            "limits": "حكم منشور للاستئناس فقط؛ لا يضمن نتيجة قضيتك ولا يُعد ملزماً ما لم يثبت ذلك من مصدر رسمي.",
        })
    directions = {o["outcome_direction"] for o in out}
    if len(out) > 1 and len(directions) > 1:
        for o in out:
            o["note"] = "توجد أحكام منشورة باتجاهات مختلفة في مسائل مشابهة."
    return out


def _options(domains) -> list[dict]:
    auths = rows(q("SELECT name_ar, role_ar, url FROM authorities WHERE domain_code IN (%s) OR domain_code IS NULL" % ",".join("?" * len(domains)), domains)) if domains else []
    opts = []
    for g in GENERIC_OPTIONS:
        o = dict(g)
        if g["kind"] in ("complaint", "lawsuit", "mediation"):
            o["authorities"] = [a for a in auths if (g["kind"] == "lawsuit" and "قضائ" in a["role_ar"]) or (g["kind"] == "complaint" and ("شكاو" in a["role_ar"] or "رقاب" in a["role_ar"])) or (g["kind"] == "mediation" and ("مصالح" in a["role_ar"] or "تسوي" in a["role_ar"] or "ودي" in a["role_ar"]))]
        o["note"] = "إرشاد عام؛ تحقق من المتطلبات والمهل من الموقع الرسمي للجهة."
        opts.append(o)
    return opts


def _next_steps(domains, facts) -> list[str]:
    steps = []
    for d in domains[:1]:
        for item in DOC_CHECKLIST.get(d, []):
            steps.append(f"اجمع: {item}")
    for m in facts["missing"][:3]:
        steps.append(f"حدّد: {m['text']}")
    steps.append("افتح كل استشهاد وتحقق من النص الرسمي وحالة الوثيقة وتاريخ آخر تحقق.")
    return steps


def _audit(user, case, retrieved, cited, rejected, model, outcome):
    with tx() as c:
        c.execute("INSERT INTO answer_audit(user_id, case_id, kind, question_sha256, retrieved, cited, rejected_citations, model, outcome) VALUES (?,?,?,?,?,?,?,?,?)",
                  (user["id"], case["id"], "analysis", hmac.new(settings.jwt_secret.encode(), case["description"].encode(), "sha256").hexdigest(),
                   json.dumps([{"article_id": r["id"], "document_id": r["document_id"], "version_id": r["version_id"], "score": r["score"]} for r in retrieved]),
                   json.dumps([{"article_id": x["article_id"], "version_id": x["version_id"]} for x in cited]),
                   json.dumps(rejected, ensure_ascii=False), model, outcome))


def load_case_files(case_id: int, owner_id: int) -> list[dict]:
    from .security import decrypt
    out = []
    for r in q("SELECT id, filename, extracted_text_enc, user_confirmed_text FROM user_files WHERE case_id=? AND owner_id=?", (case_id, owner_id)):
        t = decrypt(r["extracted_text_enc"]).decode() if r["extracted_text_enc"] else ""
        out.append({"id": r["id"], "filename": r["filename"], "text": t, "user_confirmed_text": r["user_confirmed_text"]})
    return out


# كلمات عامة تتكرر في أي نص نظامي أو سؤال؛ تطابقها وحدها لا يجعل المادة ذات صلة بالمسألة
GENERIC_TERMS = {"مده", "مدة", "يحق", "حق", "حقوق", "يستحق", "استحق", "جهه", "جهة", "نظام", "الي", "اجراء", "اجراءات",
                 "سبب", "بدون", "يوم", "شهر", "سنه", "طرف", "اطراف", "حال", "حاله", "كم", "وهل", "ابغ", "اعرف", "شخص", "نص"}


def substantive_overlap(query_text: str, article_text: str) -> list[str]:
    """مفاهيم السؤال الجوهرية (بعد التوسيع بالمرادفات) التي تظهر في المادة. قائمة فارغة = لا صلة موضوعية
    (مثلاً سؤال عن عمولة الوسيط لا تكفي فيه مادة إيجار لمجرد كلمة «يستحق»)."""
    art = set(arabic.tokens(article_text)) | set(arabic.normalize(article_text).split())
    out = []
    for w in dict.fromkeys(arabic.normalize(query_text).split()):
        stem = arabic.light_stem(w)
        if w in arabic.STOPWORDS or stem in GENERIC_TERMS or w in GENERIC_TERMS or len(stem) < 3:
            continue
        if set(arabic.tokens(w, expand=True)) & art:
            out.append(stem)
    return out


def _domain_keyword_stems() -> dict[str, set[str]]:
    out = {}
    for d in q("SELECT code, keywords FROM domains WHERE parent_id IS NULL"):
        out[d["code"]] = {arabic.light_stem(arabic.normalize(k)) for k in (d["keywords"] or "").split(",") if k.strip() and " " not in k.strip()}
    return out


# أنظمة لا تسري إلا على جهات حكومية أو موظفيها، وألفاظها تشبه ألفاظ العلاقات الخاصة (إيجار، إخلاء، فصل)
_GOVERNMENT_ONLY = {"نظام استئجار الدولة للعقار", "نظام الخدمة المدنية", "نظام الانضباط الوظيفي", "نظام التقاعد المدني",
                    "نظام التقاعد العسكري", "نظام مجلس الخدمة المدنية", "نظام الرقابة المالية", "نظام وظائف مباشرة الأموال العامة"}
_GOVERNMENT_RX = re.compile(r"حكوم|وزار|الدول[ةه]|بلدي|اماره|مدرس[ةه] عام|جه[ةه] عام|خدم[ةه] مدني|الخدم[ةه] المدني|قطاع عام|القطاع العام|موظف عام|عسكري|جندي|جيش|رقيب|ضابط")

# وثائق فرعية ألفاظها ألفاظ عقد الإيجار نفسها، فتزاحم أحكامه ما لم يذكر السؤال موضوعها
_SIDE_DOCUMENTS = {
    "ضوابط تسلم المؤجر الأصول المنقولة": r"منقول|تمويل|تاجير سيار|سياره",
    "جدول مخالفات الأحكام النظامية الخاصة بضبط العلاقة بين المؤجر والمستأجر": r"مخالف|غرام|عقوب|شكو[يى]|بلاغ",
    "جدول تصنيف المخالفات والعقوبات المقررة لنظام المساهمات العقارية ولائحته التنفيذية": r"مخالف|غرام|عقوب|جزاء|شكو[يى]|بلاغ",
    "ضوابط تصحيح مخالفات الأحكام النظامية الخاصة بضبط العلاقة بين المؤجر والمستأجر": r"مخالف|غرام|عقوب|تصحيح",
    "ضوابط صرف المكافآت التشجيعية للمبلغين عن مخالفات الأحكام النظامية الخاصة بضبط العلاقة بين المؤجر والمستأجر": r"مكاف|بلاغ|ابلغ|مبلغ عن",
    "ضوابط النظر والبت في الاعتراضات على قيمة الأجرة الإجمالية المحددة للعقارات الشاغرة": r"شاغر|اعتر",
}


# «يستثنى من تطبيق أحكام هذا النظام… العمالة المنزلية… وعمال الزراعة والرعاة الخاصون» (المادة 7 من نظام العمل)، ولكل منهم لائحته.
# «السائق» وحده لا يكفي: قد يكون سائق شركة.
_LABOR_LAW = {"نظام العمل", "اللائحة التنفيذية لنظام العمل"}
_NOT_UNDER_LABOR_LAW_RX = re.compile(r"شغال[هت]|خادم[هت]|خدام[هت]|(?:عامل|عامل[هت]|عمال[هت]?) (?:ال)?منزلي|(?:سايق|سواق) (?:ال)?(?:خاص|منزل|بيت)|راعي (?:ال)?(?:غنم|ابل|حلال|مواشي)|(?:عامل|عمال) (?:ال)?(?:زراع[هة]|مزرع[هة])")


def outside_labor_law(query_text: str) -> bool:
    q = arabic.normalize(query_text)
    return bool(_NOT_UNDER_LABOR_LAW_RX.search(q)) and "نظام العمل" not in q


def in_scope(query_text: str, title: str) -> bool:
    """لا يُستشهد بوثيقة فرعية إلا إذا ذكر السؤال موضوعها، ولا بنظام خاص بالجهات الحكومية إلا إذا ذكر السؤال جهة حكومية أو ذكر النظام نفسه."""
    q = arabic.normalize(query_text)
    if title in _LABOR_LAW and outside_labor_law(query_text):
        return False
    if title in _SIDE_DOCUMENTS and not re.search(_SIDE_DOCUMENTS[title], q):
        return False
    return title not in _GOVERNMENT_ONLY or bool(_GOVERNMENT_RX.search(q)) or arabic.normalize(title) in q


CLOSE = 0.75  # قرب المادة من معنى السؤال (نموذج المعنى المحلي)


def topically_relevant(query_text: str, article: dict, topics: list | None = None) -> bool:
    """بوابة صلة موضوعية قبل استخدام أي مادة في الإجابة (القسم 4 من الرسالة الثانية: الامتناع عند غياب السند).
    تُقبل المادة إذا شاركت السؤال في مفهومين جوهريين على الأقل، أو في مفهوم واحد هو كلمة مميِّزة لمجال المادة
    وغير مشتركة بين مجالين (مثل «إخلاء» للعقار). كلمة عامة أو ملتبسة واحدة لا تكفي («شركة» قد تعني صاحب العمل أو الشركة التجارية)."""
    # النظام الذي يحكم الموضوع كُتب بغير ألفاظ السائل، فالمعيار فيه ألفاظ النظام في الموضوع نفسه
    if terms := {w for t in topics or [] if article["title"] in t.laws for w in (*t.terms, *t.wide)}:
        words = set(arabic.tokens(article["text"]))
        if len({arabic.light_stem(w) for w in terms} & words) >= 2:
            return True
    if article.get("guided"):
        return True  # دليل المواقف الشائعة، وعبارته مأخوذة من نص المادة نفسها
    if article.get("closeness", 0) >= CLOSE and any(article["title"] in t.laws for t in topics or []):
        return True  # كُتبت بغير ألفاظ السؤال وهي من أقرب المواد إلى معناه، ومن نظام يحكم موضوعه
    concepts = substantive_overlap(query_text, article["text"])
    if len(set(concepts)) >= 2:
        return True
    if len(set(concepts)) == 1:
        if article.get("named_in_query"):
            return True
        kw = _domain_keyword_stems()
        c = concepts[0]
        owners = [code for code, ks in kw.items() if c in ks]
        return owners == [article.get("domain_code")]
    return False
