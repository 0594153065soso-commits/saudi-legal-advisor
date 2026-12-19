"""محرك التحليل الموثق (RAG): تصنيف المجال، أسئلة المتابعة، فصل الوقائع، الاسترجاع، التوليد، التحقق من الاستشهادات."""
import hashlib
import json
import re

from . import arabic, library
from .config import settings
from .db import q, q1, rows, tx
from .knowledge import DOC_CHECKLIST, GENERIC_OPTIONS, PARTIES, URGENT_RX, questions_for
from .llm import get_provider

INSUFFICIENT_MSG = "لم نعثر في المصادر المعتمدة المتاحة لدينا على سند كافٍ للإجابة."
DISCLAIMER = ("النتيجة معلومات قانونية عامة مبنية على المصادر والوقائع المتاحة، وليست تمثيلاً قانونياً أو ضماناً "
              "لنتيجة قضائية. القضايا العاجلة أو ذات المهل أو الآثار الكبيرة يجب مراجعتها مع محامٍ مرخص أو الجهة المختصة.")

ASSESSMENTS = {
    "supported": "توجد نصوص تدعم الموقف وفق الوقائع الحالية.",
    "conditional": "الموقف محتمل ويتوقف على إثبات محدد.",
    "risks": "توجد نقاط ضعف أو مخاطر قانونية.",
    "insufficient_info": "المعلومات غير كافية لتقييم الموقف.",
    "no_basis": "لا يظهر سند كافٍ في المكتبة المعتمدة.",
}

NEGATIVE_RX = re.compile(r"^\s*(لا|ما\s|ماعندي|ما عندي|لايوجد|لا يوجد|ليس|مافي|ما فيه|لم)")
UNKNOWN_RX = re.compile(r"(لا اعرف|لا أعرف|ما ادري|ما أدري|مدري|غير متاكد|غير متأكد|تخطي|تخطّي)")


# ------------------------------------------------------------------ تصنيف المجال
def classify(text: str) -> list[dict]:
    toks = set(arabic.tokens(text, expand=True))
    norm = arabic.normalize(text)
    out = []
    for d in q("SELECT code, name_ar, keywords, parent_id FROM domains WHERE parent_id IS NULL"):
        kws = [k.strip() for k in d["keywords"].split(",") if k.strip()]
        score = 0
        for k in kws:
            nk = arabic.normalize(k)
            if " " in nk:
                score += 2 if nk in norm else 0
            elif arabic.light_stem(nk) in toks or nk in toks:
                score += 1
        if score:
            out.append({"code": d["code"], "name_ar": d["name_ar"], "score": score})
    out.sort(key=lambda x: -x["score"])
    if out:
        top = out[0]["score"]
        out = [d for d in out if d["score"] >= max(2, top * 0.5)] or out[:1]
    return out[:3]


# ------------------------------------------------------------------ أسئلة المتابعة
def case_domains(case: dict) -> list[str]:
    det = json.loads(case["detected_domains"] or "[]")
    ds = [case["chosen_domain"]] if case.get("chosen_domain") else []
    ds += [d["code"] for d in det if d["code"] not in ds]
    return ds


def next_question(case: dict, max_questions: int = 6) -> dict | None:
    answered = {r["question_key"] for r in q("SELECT question_key FROM case_answers WHERE case_id=?", (case["id"],))}
    if len(answered) >= max_questions:
        return None
    text = case["description"]
    for qd in questions_for(case_domains(case)):
        if qd["key"] in answered:
            continue
        if re.search(qd["detect"], text):
            continue  # المعلومة مذكورة في الوصف
        return {"key": qd["key"], "question": qd["q"], "why": qd["why"], "asked": len(answered) + 1}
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
    for a in answers:
        if UNKNOWN_RX.search(a["answer"]):
            missing.append({"text": a["question"], "kind": "missing"})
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
        if a["question_key"] == "contract" and NEGATIVE_RX.search(a["answer"]):
            if any("عقد" in d["text"] for d in doc_facts):
                conflicts.append({"text": "ذكرتَ أنه لا يوجد عقد، لكن أحد المستندات المرفوعة يتضمن عبارة تشير إلى عقد. يرجى التحقق.", "kind": "conflict"})
            else:
                assumptions.append({"text": "نفترض عدم وجود عقد مكتوب؛ قد تُثبت العلاقة بوسائل أخرى، ويحتاج ذلك تأكيداً.", "kind": "assumption"})
    for qd in questions_for(case_domains(case)):
        if qd["key"] not in {a["question_key"] for a in answers} and not re.search(qd["detect"], case["description"]):
            missing.append({"text": qd["q"], "kind": "missing"})
    if not any(f["user_confirmed_text"] for f in files):
        assumptions.append({"text": "لم تُرفع مستندات؛ التحليل مبني على روايتك فقط، ولا تُعد رواية أحد الأطراف حقيقة مثبتة.", "kind": "assumption"})
    return {"user": user_facts, "documents": doc_facts, "official": [], "assumptions": assumptions,
            "missing": list({m["text"]: m for m in missing}.values()), "conflicts": conflicts}


# ------------------------------------------------------------------ التحقق من الاستشهادات
def verify_citation(cit: dict, allowed: dict[int, dict]) -> tuple[dict | None, str | None]:
    """يتحقق برمجياً أن المادة موجودة في النسخة المفهرسة المعتمدة وأن الاقتباس موجود حرفياً فيها."""
    try:
        aid = int(cit.get("article_id"))
    except (TypeError, ValueError):
        return None, "معرّف مادة غير صالح"
    if aid not in allowed:
        return None, "المقطع لم يكن ضمن المقاطع المسترجعة"
    row = q1("""SELECT a.id, a.article_no, a.label, a.text, a.version_id, d.id AS document_id, d.title, d.issuer, d.official_url,
                       d.legal_status, d.last_verified_at, d.last_internal_review_at, d.is_demo, d.doc_type, d.is_enabled, d.current_version_id,
                       v.review_status, v.version_no, s.name_ar AS source_name
                FROM articles a JOIN documents d ON d.id=a.document_id JOIN document_versions v ON v.id=a.version_id
                LEFT JOIN sources s ON s.id=d.source_id WHERE a.id=?""", (aid,))
    if not row:
        return None, "المادة غير موجودة"
    eligible = q1(f"""SELECT 1 FROM articles a JOIN documents d ON d.id=a.document_id LEFT JOIN sources s ON s.id=d.source_id
                      WHERE a.id=? AND {library.eligibility_clause()}""", (aid,))
    if not eligible:
        return None, "الوثيقة غير مؤهلة للاستشهاد (مصدر غير نشط أو حالة نظامية غير موثقة أو موقوفة)"
    if row["review_status"] != "approved" or row["version_id"] != row["current_version_id"] or not row["is_enabled"]:
        return None, "الوثيقة غير معتمدة أو ليست الإصدار الحالي"
    if row["legal_status"] in ("draft", "repealed", "expired") or row["doc_type"] == "draft":
        return None, "لا يُستشهد بمشروع أو نص ملغى على أنه نافذ"
    quote = (cit.get("quote") or "").strip()
    if not quote or arabic.normalize(quote) not in arabic.normalize(row["text"]):
        return None, "الاقتباس لا يطابق نص المادة المفهرسة"
    return {
        "article_id": aid, "document_id": row["document_id"], "version_id": row["version_id"], "version_no": row["version_no"],
        "document_title": row["title"], "issuer": row["issuer"], "article_label": row["label"], "article_no": row["article_no"],
        "quote": quote, "official_url": row["official_url"], "legal_status": row["legal_status"],
        "legal_status_ar": library.LEGAL_STATUS[row["legal_status"]], "last_verified_at": row["last_verified_at"],
        "last_internal_review_at": row["last_internal_review_at"], "source_name": row["source_name"],
        "is_demo": bool(row["is_demo"]),
    }, None


NEG_WORDS = {"لا", "ولا", "فلا", "ليس", "ليست", "غير", "لم", "لن", "عدم", "يحظر", "يمنع", "ممنوع", "يجوز_لا"}


def _polarity(text: str) -> bool:
    return bool(set(arabic.normalize(text).split()) & NEG_WORDS)


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text.translate(arabic.ARABIC_DIGITS)))


def claim_support(claim: str, quote: str) -> tuple[str, str]:
    """يقيّم هل يدعم الاقتباسُ الادعاءَ نفسه (لا مجرد وجود الاقتباس في المادة).
    يعيد (supported|partial|unsupported, السبب). لا يُعرض إلا المدعوم."""
    ct = set(arabic.tokens(claim))
    qt = set(arabic.tokens(quote))
    if not ct:
        return "unsupported", "ادعاء فارغ"
    if _polarity(claim) != _polarity(quote):
        return "unsupported", "النفي أو الحظر في الادعاء لا يطابق النص"
    if not _numbers(claim) <= _numbers(quote):
        return "unsupported", "أرقام أو مدد في الادعاء غير موجودة في النص"
    cover = len(ct & qt) / len(ct)
    if cover >= 0.75:
        return "supported", ""
    if cover >= 0.5:
        return "partial", "الاقتباس يدعم الادعاء جزئياً فقط"
    return "unsupported", "الاقتباس لا يدعم مضمون الادعاء"


def _verify_items(items: list[dict], allowed: dict, rejected: list) -> list[dict]:
    """كل ادعاء ذري يجب أن يحمل استشهاداً صالحاً يدعم مضمونه. سجل الرفض لا يحفظ نص الادعاء (قد يحوي وقائع المستخدم)."""
    out = []
    for it in items or []:
        good = []
        text = str(it.get("text", ""))
        for c in it.get("citations", []):
            v, why = verify_citation(c, allowed)
            if v:
                level, reason = claim_support(text, v["quote"])
                if level == "supported":
                    good.append(v)
                else:
                    rejected.append({"article_id": v["article_id"], "reason": reason, "support": level})
            else:
                rejected.append({"article_id": c.get("article_id"), "reason": why, "support": "invalid_citation"})
        if good:  # كل ادعاء قانوني بلا استشهاد صالح وداعم يُحذف
            out.append({"text": text, "citations": good, "support": "supported", "support_ar": "مدعوم بالنص المقتبس"})
    return out


# ------------------------------------------------------------------ التحليل الكامل
def run_analysis(case: dict, user: dict) -> dict:
    answers = rows(q("SELECT question_key, question, answer FROM case_answers WHERE case_id=? ORDER BY id", (case["id"],)))
    all_files = load_case_files(case["id"], user["id"])
    files = [f for f in all_files if f["user_confirmed_text"]]
    pending_files = [f["filename"] for f in all_files if not f["user_confirmed_text"]]
    domains = case_domains(case)
    facts = build_facts(case, answers, files)
    facts["pending_documents"] = pending_files
    answers_text = " ".join(a["answer"] for a in answers if not UNKNOWN_RX.search(a["answer"]))
    query_text = case["description"] + " " + answers_text
    injection = arabic.detect_injection(query_text) or any(arabic.detect_injection(f["text"]) for f in files)
    prediction = arabic.asks_prediction(query_text)
    urgent = bool(URGENT_RX.search(arabic.normalize(query_text)) or URGENT_RX.search(query_text))

    retrieved = library.search_articles(query_text, limit=8, org_id=user.get("org_id"), domains_boost=domains, domains_only=domains[:2] or None)
    retrieved = [r for r in retrieved if r["score"] >= settings.min_retrieval_score and r["label"] != "الديباجة"]
    qtok = set(arabic.tokens(query_text, expand=True))
    provider = get_provider()
    consent_notice = None
    if getattr(provider, "external", False) and not case.get("external_ai_consent"):
        # لا نرسل وصف القضية أو الإجابات لمزود خارجي دون موافقة صريحة مستقلة على هذه القضية
        from .llm import ExtractiveProvider
        provider = ExtractiveProvider()
        consent_notice = ("لم توافق على إرسال بيانات هذه القضية إلى مزود الذكاء الاصطناعي الخارجي، "
                          "لذلك أُجري التحليل داخل المنصة بالطريقة الاستخراجية فقط.")
    rejected: list = []
    result: dict = {
        "domains": [{"code": d, "name_ar": _domain_name(d)} for d in domains],
        "facts": facts, "flags": {"prompt_injection_detected": injection, "prediction_requested": prediction, "urgent": urgent},
        "model": provider.name, "disclaimer": DISCLAIMER,
    }
    if consent_notice:
        result["external_ai_notice"] = consent_notice

    if not retrieved:
        result.update(_insufficient(case, domains, facts))
        _audit(user, case, retrieved, [], rejected, provider.name, "insufficient_sources")
        return result

    bundle = {"passages": [{"id": r["id"], "title": r["title"], "label": r["label"], "text": r["text"]} for r in retrieved],
              "query_tokens": list(qtok), "domains": domains, "facts_text": query_text}
    try:
        gen = provider.generate(bundle)
    except Exception:
        from .llm import ExtractiveProvider
        provider = ExtractiveProvider()
        gen = provider.generate(bundle)
        result["model"] = provider.name + " (بديل بعد تعذر المزود)"
        result["fallback_notice"] = ("تعذر الوصول إلى مزود التحليل المتقدم، فأُجري التحليل بالطريقة الاستخراجية داخل المنصة. "
                                     "المخرجات هنا مقتطفات من النصوص وليست تحليلاً من نموذج لغوي.")
    allowed = {r["id"]: r for r in retrieved}

    legal_texts = []
    for lt in gen.get("legal_texts", []):
        v, why = verify_citation({"article_id": lt.get("article_id"), "quote": lt.get("quote")}, allowed)
        if v:
            full = q1("SELECT text FROM articles WHERE id=?", (v["article_id"],))["text"]
            expl = str(lt.get("explanation", ""))
            if gen.get("explanation_kind") != "relevance" and expl:
                # الشرح المولد ادعاء تفسيري: يجب أن يدعمه نص المادة، وإلا لا يُعرض
                level, reason = claim_support(expl, full)
                if level != "supported":
                    rejected.append({"article_id": v["article_id"], "reason": "شرح غير مدعوم: " + reason, "support": level})
                    expl = "لم يجتز الشرح الآلي التحقق، لذلك لم نعرضه. اعتمد على النص المقتبس أعلاه."
            v.update({"full_text": full, "explanation": expl, "explanation_note": "تفسير المنصة — تلخيص آلي غير ملزم وليس نصاً رسمياً"})
            legal_texts.append(v)
        else:
            rejected.append({"article_id": lt.get("article_id"), "reason": why, "support": "invalid_citation"})
    pos = gen.get("positions", {})
    positions = {k: _verify_items(pos.get(k, []), allowed, rejected) for k in ("user_rights", "user_obligations", "other_rights", "other_obligations")}

    if not legal_texts:
        result.update(_insufficient(case, domains, facts))
        _audit(user, case, retrieved, [], rejected, provider.name, "insufficient_sources")
        return result

    cited_docs = sorted({(lt["document_id"], lt["version_id"]) for lt in legal_texts})
    judgments = _related_judgments(query_text, domains, user)
    assessment = _assess(facts, positions, answers)
    strengths, weaknesses = _strengths_weaknesses(positions, facts, answers)
    parties = PARTIES.get(domains[0], {}).get("labels", ("أنت", "الطرف الآخر")) if domains else ("أنت", "الطرف الآخر")
    result.update({
        "status": "answered",
        "summary": _summary(case, domains, facts, prediction),
        "classification": {"domains": result["domains"], "settled": len(domains) == 1,
                           "note": "التكييف غير محسوم وقد يتغير مع وقائع إضافية." if len(domains) != 1 else "تكييف أولي بحسب الوصف."},
        "parties": {"user_label": parties[0], "other_label": parties[1], **positions},
        "assessment": {"code": assessment, "text": ASSESSMENTS[assessment]},
        "strengths": strengths, "weaknesses": weaknesses,
        "legal_texts": legal_texts,
        "judgments": judgments,
        "options": _options(domains),
        "next_steps": _next_steps(domains, facts),
        "unknowns": [m["text"] for m in facts["missing"]] + [c["text"] for c in facts["conflicts"]],
        "used_documents": [{"document_id": d, "version_id": v} for d, v in cited_docs],
        "rejected_citations": rejected,
        "demo_data_used": any(lt["is_demo"] for lt in legal_texts),
    })
    if prediction:
        result["prediction_notice"] = "لا نتنبأ بحكم المحكمة ولا نعطي نسب فوز؛ نعرض النصوص والعوامل التي قد تؤثر في الموقف فقط."
    if injection:
        result["injection_notice"] = "رُصدت في الوصف أو المستندات عبارات تطلب تجاوز قواعد المنصة؛ تم تجاهلها، والتحليل مبني على المكتبة المعتمدة فقط."
    _audit(user, case, retrieved, legal_texts, rejected, provider.name, "answered")
    return result


def _domain_name(code: str) -> str:
    r = q1("SELECT name_ar FROM domains WHERE code=?", (code,))
    return r["name_ar"] if r else code


def _insufficient(case, domains, facts) -> dict:
    return {
        "status": "insufficient_sources", "summary": INSUFFICIENT_MSG,
        "assessment": {"code": "no_basis", "text": ASSESSMENTS["no_basis"]},
        "legal_texts": [], "judgments": [], "options": _options(domains) if domains else [],
        "next_steps": ["راجع الجهة المختصة أو محامياً مرخصاً للحصول على رأي في مشكلتك.",
                       "يمكنك إضافة تفاصيل أكثر أو اختيار المجال يدوياً ثم إعادة التحليل."],
        "unknowns": [m["text"] for m in facts["missing"]],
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


def _assess(facts, positions, answers) -> str:
    neg_proof = any(a["question_key"] in ("contract", "proof", "payment") and NEGATIVE_RX.search(a["answer"]) for a in answers)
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
    strengths = [{"text": "قد يكون لك حق وفق النص: " + r["text"][:180], "basis": "نص نظامي", "citations": r["citations"]} for r in positions["user_rights"][:3]]
    for a in answers:
        if a["question_key"] in ("contract", "proof", "payment", "notice") and not NEGATIVE_RX.search(a["answer"]) and not UNKNOWN_RX.search(a["answer"]):
            strengths.append({"text": f"تتوفر لديك معلومة داعمة: {a['question']} — {a['answer']}", "basis": "واقعة ذكرتها", "citations": []})
    weaknesses = [{"text": "التزام قد يُحتج به عليك: " + o["text"][:180], "basis": "نص نظامي", "citations": o["citations"]} for o in positions["user_obligations"][:3]]
    for a in answers:
        if a["question_key"] in ("contract", "proof", "payment") and NEGATIVE_RX.search(a["answer"]):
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
                  (user["id"], case["id"], "analysis", hashlib.sha256(case["description"].encode()).hexdigest(),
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
