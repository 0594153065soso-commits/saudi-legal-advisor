import json
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .. import __version__, analysis, arabic, library
from .. import files as filesvc
from ..config import settings
from ..db import q, q1, rows, tx
from ..knowledge import ROLE_QUESTION, ROLE_UNKNOWN, detect_stated_role, role_label, role_options
from ..security import audit, current_user, decrypt, has_perm, rate_limit, require
from .common import check_and_count, own_case

router = APIRouter(prefix="/api", tags=["القضايا والتحليل"], dependencies=[Depends(rate_limit)])


class CaseIn(BaseModel):
    description: str = Field(min_length=15, max_length=8000)
    domain: str | None = None
    title: str | None = Field(default=None, max_length=120)


def _event(case_id: int, kind: str, note: str):
    with tx() as c:
        c.execute("INSERT INTO case_events(case_id, kind, note) VALUES (?,?,?)", (case_id, kind, note))


@router.post("/cases")
def create_case(body: CaseIn, user=Depends(require("case.own"))):
    desc = arabic.mask_pii(body.description.strip())
    detected = analysis.classify(desc)
    if body.domain and not q1("SELECT 1 FROM domains WHERE code=? AND parent_id IS NULL", (body.domain,)):
        raise HTTPException(400, "مجال غير معروف")
    title = arabic.mask_pii(body.title or desc[:60]).strip()
    with tx() as c:
        cur = c.execute("INSERT INTO cases(owner_id, org_id, title, description, chosen_domain, detected_domains) VALUES (?,?,?,?,?,?)",
                        (user["id"], user.get("org_id"), title, desc, body.domain, json.dumps(detected, ensure_ascii=False)))
    _event(cur.lastrowid, "created", "تم إنشاء القضية")
    case = dict(q1("SELECT * FROM cases WHERE id=?", (cur.lastrowid,)))
    doms = analysis.case_domains(case)
    stated = detect_stated_role(desc, doms[0] if doms else None)
    if stated:  # صفة مذكورة صراحة بضمير المتكلم («أنا المستأجر»)؛ تظهر للمستخدم ويمكنه تغييرها
        with tx() as c:
            c.execute("UPDATE cases SET user_role=?, user_role_source='stated' WHERE id=?", (stated, case["id"]))
        case = dict(q1("SELECT * FROM cases WHERE id=?", (case["id"],)))
    return {"case": _case_out(case), "detected_domains": detected, "next_question": analysis.next_question(case),
            "pii_masked": desc != body.description.strip()}


def _case_out(c: dict) -> dict:
    c = dict(c)
    dom = (analysis.case_domains(c) or [None])[0]
    c["detected_domains"] = json.loads(c["detected_domains"] or "[]")
    c["role_options"] = role_options(dom)
    c["user_role_label"] = role_label(dom, analysis.case_role(c))
    return c


@router.get("/cases")
def list_cases(user=Depends(require("case.own"))):
    return [_case_out(c) for c in rows(q("SELECT * FROM cases WHERE owner_id=? ORDER BY updated_at DESC", (user["id"],)))]


@router.get("/cases/{case_id}")
def get_case(case_id: int, user=Depends(current_user)):
    c = own_case(case_id, user)
    out = _case_out(c)
    out["answers"] = rows(q("SELECT id, question_key, question, answer, created_at FROM case_answers WHERE case_id=? ORDER BY id", (case_id,)))
    out["files"] = rows(q("SELECT id, filename, mime, size_bytes, extraction_method, user_confirmed_text, external_processing_consent, retention_until, created_at FROM user_files WHERE case_id=? AND owner_id=?", (case_id, user["id"])))
    out["analyses"] = []
    for a in rows(q("SELECT id, assessment, created_at, lawyer_notes, result_json FROM analyses WHERE case_id=? ORDER BY id DESC", (case_id,))):
        a["role_label"] = _analysis_role_label(json.loads(a.pop("result_json")))
        out["analyses"].append(a)
    out["events"] = rows(q("SELECT kind, note, created_at FROM case_events WHERE case_id=? ORDER BY id", (case_id,)))
    out["next_question"] = analysis.next_question(c)
    return out


class AnswerIn(BaseModel):
    key: str = Field(max_length=40)
    answer: str = Field(min_length=1, max_length=2000)


@router.post("/cases/{case_id}/answers")
def answer(case_id: int, body: AnswerIn, user=Depends(current_user)):
    c = own_case(case_id, user)
    nq = analysis.next_question(c)
    if not nq or nq["key"] != body.key:
        raise HTTPException(409, "هذا السؤال لم يعد مطلوباً؛ حدّث الصفحة")
    if body.key == "role":
        _save_role(c, body.answer.strip(), "answer", nq)
        return {"next_question": analysis.next_question(c)}
    with tx() as cx:
        cx.execute("INSERT INTO case_answers(case_id, question_key, question, answer) VALUES (?,?,?,?)",
                   (case_id, body.key, nq["question"], arabic.mask_pii(body.answer.strip())))
        cx.execute("UPDATE cases SET updated_at=datetime('now') WHERE id=?", (case_id,))
    return {"next_question": analysis.next_question(c)}


def _save_role(c: dict, code: str, source: str, nq: dict | None = None):
    doms = analysis.case_domains(c)
    valid = {o["code"] for o in role_options(doms[0] if doms else None)}
    if code in ("لا أعرف", "لا اعرف", ""):
        code = ROLE_UNKNOWN
    if code != ROLE_UNKNOWN and code not in valid:
        raise HTTPException(400, "صفة غير معروفة لهذا المجال")
    label = role_label(doms[0] if doms else None, code) or "غير ذلك / لا أعرف"
    with tx() as cx:
        cx.execute("UPDATE cases SET user_role=?, user_role_source=?, updated_at=datetime('now') WHERE id=?", (code, source, c["id"]))
        cx.execute("DELETE FROM case_answers WHERE case_id=? AND question_key='role'", (c["id"],))
        cx.execute("INSERT INTO case_answers(case_id, question_key, question, answer) VALUES (?,?,?,?)",
                   (c["id"], "role", ROLE_QUESTION["q"], label))
    _event(c["id"], "role", "صفة المستخدم في النزاع: " + label)


class RoleIn(BaseModel):
    role: str = Field(max_length=40)


@router.post("/cases/{case_id}/role")
def set_role(case_id: int, body: RoleIn, user=Depends(current_user)):
    """تغيير صفة المستخدم في النزاع في أي وقت؛ يلزم إعادة التحليل بعدها."""
    c = own_case(case_id, user)
    _save_role(c, body.role, "changed")
    c = dict(q1("SELECT * FROM cases WHERE id=?", (case_id,)))
    return {"user_role": analysis.case_role(c), "role_options": role_options((analysis.case_domains(c) or [None])[0])}


@router.post("/cases/{case_id}/skip-questions")
def skip_questions(case_id: int, user=Depends(current_user)):
    c = own_case(case_id, user)
    while (nq := analysis.next_question(c)):
        if nq["key"] == "role":
            _save_role(c, ROLE_UNKNOWN, "answer")
            continue
        with tx() as cx:
            cx.execute("INSERT INTO case_answers(case_id, question_key, question, answer) VALUES (?,?,?,?)", (case_id, nq["key"], nq["question"], "لا أعرف"))
    return {"ok": True}


@router.post("/cases/{case_id}/files")
def upload(case_id: int, file: UploadFile = File(...), external_consent: bool = Form(False), user=Depends(require("file.upload"))):
    own_case(case_id, user)
    plan = q1("SELECT max_uploads FROM plans WHERE code=?", (user["plan_code"],))
    used = q1("SELECT COUNT(*) n FROM user_files WHERE owner_id=?", (user["id"],))["n"]
    if not settings.personal_use and plan and plan["max_uploads"] is not None and used >= plan["max_uploads"]:
        raise HTTPException(402, "بلغت حد رفع المستندات في باقتك. الباقة المجانية لا تشمل رفع المستندات.")
    data = file.file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    try:
        info = filesvc.store(user["id"], file.filename or "file", data, external_consent)
    except filesvc.UploadError as e:
        raise HTTPException(400, str(e))
    text = info.pop("text")
    with tx() as c:
        cols = ["owner_id", "case_id"] + list(info)
        cur = c.execute(f"INSERT INTO user_files({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [user["id"], case_id] + list(info.values()))
    _event(case_id, "file", f"رفع مستند: {info['filename']}")
    audit(user["id"], "file.upload", f"file:{cur.lastrowid}")
    return {"id": cur.lastrowid, "filename": info["filename"], "extraction_method": info["extraction_method"], "extracted_text": text,
            "needs_confirmation": True,
            "message": ("تعذر استخراج النص تلقائياً (يتطلب OCR غير مفعّل حالياً). يمكنك كتابة النص المهم يدوياً وتأكيده."
                        if info["extraction_method"] == "ocr-required" else "راجع النص المستخرج وأكّده قبل استخدامه في التحليل.")}


def _own_file(file_id: int, user: dict):
    f = q1("SELECT * FROM user_files WHERE id=? AND owner_id=?", (file_id, user["id"]))
    if not f:
        raise HTTPException(404, "الملف غير موجود")
    return f


class ConfirmIn(BaseModel):
    text: str | None = Field(default=None, max_length=100000)


@router.get("/files/{file_id}")
def get_file(file_id: int, user=Depends(current_user)):
    f = _own_file(file_id, user)
    audit(user["id"], "file.read", f"file:{file_id}")
    return {"id": f["id"], "filename": f["filename"], "extraction_method": f["extraction_method"],
            "user_confirmed_text": f["user_confirmed_text"], "text": decrypt(f["extracted_text_enc"]).decode() if f["extracted_text_enc"] else ""}


@router.post("/files/{file_id}/confirm")
def confirm_file(file_id: int, body: ConfirmIn, user=Depends(current_user)):
    import hashlib
    from ..security import encrypt
    f = _own_file(file_id, user)
    text = arabic.mask_pii(body.text) if body.text is not None else (decrypt(f["extracted_text_enc"]).decode() if f["extracted_text_enc"] else "")
    if not text.strip():
        raise HTTPException(400, "لا يوجد نص لتأكيده. اكتب النص المهم من المستند ثم أكّده.")
    with tx() as c:
        c.execute("""UPDATE user_files SET extracted_text_enc=?, user_confirmed_text=1, confirmed_sha256=?, confirmed_at=datetime('now'), confirmed_by=?
                     WHERE id=?""", (encrypt(text.encode()), hashlib.sha256(text.encode()).hexdigest(), user["id"], file_id))
    audit(user["id"], "file.confirm", f"file:{file_id}")
    return {"ok": True}


@router.get("/files/{file_id}/flags")
def file_flags(file_id: int, user=Depends(current_user)):
    f = _own_file(file_id, user)
    text = decrypt(f["extracted_text_enc"]).decode() if f["extracted_text_enc"] else ""
    return {"flags": filesvc.flag_clauses(text, user.get("org_id")), "confirmed": bool(f["user_confirmed_text"])}


@router.delete("/files/{file_id}")
def delete_file(file_id: int, user=Depends(current_user)):
    f = _own_file(file_id, user)
    filesvc.delete_blob(f["storage_key"])
    with tx() as c:
        c.execute("DELETE FROM user_files WHERE id=?", (file_id,))
    audit(user["id"], "file.delete", f"file:{file_id}")
    return {"ok": True}


class ConsentIn(BaseModel):
    external_ai: bool


@router.post("/cases/{case_id}/consent")
def set_consent(case_id: int, body: ConsentIn, user=Depends(current_user)):
    """موافقة مستقلة لكل قضية على إرسال الوصف والإجابات لمزود خارجي. يمكن سحبها في أي وقت."""
    from ..llm import external_ai_info
    own_case(case_id, user)
    info = external_ai_info()
    if body.external_ai and not info["enabled"]:
        raise HTTPException(400, "لا يوجد مزود خارجي مفعّل حالياً")
    with tx() as c:
        c.execute("UPDATE cases SET external_ai_consent=?, external_ai_consent_at=datetime('now'), external_ai_provider=? WHERE id=?",
                  (1 if body.external_ai else 0, info["provider"] if body.external_ai else None, case_id))
    _event(case_id, "consent", "موافقة على الإرسال لمزود خارجي" if body.external_ai else "سحب الموافقة على الإرسال الخارجي")
    audit(user["id"], "case.consent", f"case:{case_id}", str(body.external_ai))
    return {"ok": True}


@router.post("/cases/{case_id}/analyze")
def analyze(case_id: int, user=Depends(current_user)):
    c = own_case(case_id, user)
    check_and_count(user, "analyses")
    result = analysis.run_analysis(c, user)
    pending = result.pop("_pending_explanations", [])
    with tx() as cx:
        cur = cx.execute("INSERT INTO analyses(case_id, owner_id, result_json, assessment) VALUES (?,?,?,?)",
                         (case_id, user["id"], json.dumps(result, ensure_ascii=False), result["assessment"]["code"]))
        for p in pending:
            cx.execute("INSERT INTO explanation_reviews(analysis_id, article_id, version_id, model, generated_text) VALUES (?,?,?,?,?)",
                       (cur.lastrowid, p["article_id"], p["version_id"], result.get("model", ""), arabic.mask_pii(p["text"])))
        cx.execute("UPDATE cases SET status='analyzed', updated_at=datetime('now') WHERE id=?", (case_id,))
    _event(case_id, "analysis", "تم إجراء تحليل: " + result["assessment"]["text"])
    result["analysis_id"] = cur.lastrowid
    return result


def merge_reviewed_explanations(aid: int, result: dict) -> dict:
    """يعرض الشرح فقط إذا اعتمده مراجع. الاقتباس وبيانات الوثيقة لا تتغير أبداً بالشرح."""
    revs = {r["article_id"]: r for r in rows(q(
        "SELECT article_id, status, approved_text, reviewed_at FROM explanation_reviews WHERE analysis_id=? ORDER BY id", (aid,)))}
    for lt in result.get("legal_texts", []):
        r = revs.get(lt.get("article_id"))
        if not r or lt.get("explanation_status") != "pending_review":
            continue
        if r["status"] in ("approved", "edited"):
            lt["explanation"] = r["approved_text"]
            lt["explanation_status"] = "human_reviewed"
            lt["explanation_note"] = "شرح راجعه واعتمده مراجع قانوني في " + (r["reviewed_at"] or "")[:10] + " — يبقى معلومة عامة لا رأياً في قضيتك"
        elif r["status"] == "rejected":
            lt["explanation"] = "رفض المراجع القانوني الشرح الآلي لهذه المادة. اعتمد على النص المقتبس."
            lt["explanation_status"] = "human_rejected"
    return result


def _analysis_role_label(result: dict) -> str | None:
    """الصفة التي بُني عليها تحليل محفوظ (None = بُني دون صفة محددة)."""
    p = result.get("parties") or {}
    return p.get("user_label") if p.get("role_known") else None


def _own_analysis(aid: int, user: dict) -> dict:
    a = q1("SELECT a.*, c.title, c.description FROM analyses a JOIN cases c ON c.id=a.case_id WHERE a.id=? AND a.owner_id=?", (aid, user["id"]))
    if not a:
        raise HTTPException(404, "التحليل غير موجود")
    return dict(a)


def _outdated(result: dict) -> str | None:
    """تقرير محفوظ استشهد بوثيقة لم تعد تصلح سنداً: يبقى كما حُفظ، ويُنبه إلى ذلك كلما عُرض."""
    gone = library.not_settled_now([t["article_id"] for t in result.get("legal_texts") or [] if t.get("article_id")])
    return gone and ("هذا التقرير محفوظ ويستند إلى ما لم نتحقق من أنه ساري اليوم: " + "، ".join(gone) + ". أعد التحليل قبل الاعتماد عليه.") or None


@router.get("/analyses/{aid}")
def get_analysis(aid: int, user=Depends(current_user)):
    a = _own_analysis(aid, user)
    result = merge_reviewed_explanations(a["id"], json.loads(a["result_json"]))
    if notice := _outdated(result):
        result["outdated_notice"] = notice
    case = dict(q1("SELECT * FROM cases WHERE id=?", (a["case_id"],)))
    dom = (analysis.case_domains(case) or [None])[0]
    current = role_label(dom, analysis.case_role(case))
    based_on = _analysis_role_label(result)
    return {"id": a["id"], "case_id": a["case_id"], "title": a["title"], "description": a["description"], "created_at": a["created_at"],
            "lawyer_notes": a["lawyer_notes"], "lawyer_approved": bool(a["lawyer_approved_by"]), "result": result,
            "role_label": based_on, "current_role_label": current, "role_changed_since": based_on != current,
            # رقم نسخة التقرير = ترتيب هذا التحليل بين تحليلات القضية نفسها، مع إصدار المنصة التي أنشأته
            "report_version": q1("SELECT COUNT(*) n FROM analyses WHERE case_id=? AND id<=?", (a["case_id"], a["id"]))["n"],
            "app_version": __version__}


@router.get("/reports")
def reports(user=Depends(current_user)):
    return rows(q("SELECT a.id, a.case_id, a.assessment, a.created_at, c.title FROM analyses a JOIN cases c ON c.id=a.case_id WHERE a.owner_id=? ORDER BY a.id DESC", (user["id"],)))


class NotesIn(BaseModel):
    notes: str = Field(max_length=10000)
    approve: bool = False


@router.post("/analyses/{aid}/notes")
def lawyer_notes(aid: int, body: NotesIn, user=Depends(require("analysis.annotate"))):
    _own_analysis(aid, user)
    with tx() as c:
        c.execute("UPDATE analyses SET lawyer_notes=?, lawyer_approved_by=? WHERE id=?", (body.notes, user["id"] if body.approve else None, aid))
    return {"ok": True}


class CitationReportIn(BaseModel):
    article_id: int
    reason: str = Field(min_length=3, max_length=1000)


@router.post("/analyses/{aid}/citation-reports")
def report_citation(aid: int, body: CitationReportIn, user=Depends(current_user)):
    _own_analysis(aid, user)
    with tx() as c:
        c.execute("INSERT INTO citation_reports(analysis_id, article_id, reporter_id, reason) VALUES (?,?,?,?)", (aid, body.article_id, user["id"], body.reason))
    return {"ok": True, "message": "شكراً، سيراجع فريق المحتوى الاستشهاد."}


@router.post("/analyses/{aid}/share")
def share(aid: int, user=Depends(current_user)):
    """رابط مشاركة آمن للقراءة فقط وينتهي بعد 7 أيام."""
    a = _own_analysis(aid, user)
    version = a["share_version"]
    if _outdated(json.loads(a["result_json"])):
        raise HTTPException(409, "يستند هذا التقرير إلى وثيقة لم نتحقق من أنها سارية اليوم. أعد التحليل ثم شارك التقرير الجديد.")
    tok = jwt.encode({"aid": aid, "sv": version, "typ": "share", "exp": datetime.now(timezone.utc) + timedelta(days=7)}, settings.jwt_secret, algorithm="HS256")
    audit(user["id"], "analysis.share", f"analysis:{aid}")
    return {"token": tok, "expires_in_days": 7}


@router.delete("/analyses/{aid}/share")
def revoke_share(aid: int, user=Depends(current_user)):
    """يلغي كل روابط المشاركة السابقة لهذا التقرير."""
    _own_analysis(aid, user)
    with tx() as c:
        c.execute("UPDATE analyses SET share_version=share_version+1 WHERE id=?", (aid,))
    audit(user["id"], "analysis.share_revoked", f"analysis:{aid}")
    return {"ok": True, "message": "أُلغيت كل روابط المشاركة السابقة لهذا التقرير."}


# ما يظهر في الرابط المشترك: نصوص المكتبة وما بُني عليها وحدها. كل ما قد يحمل كلام المستخدم أو مستنداته يبقى خارجها.
_SHARED_KEYS = ("status", "domains", "classification", "legal_texts", "options", "disclaimer", "demo_data_used",
                "auto_approval_notice", "unverified_status_notice", "held_sources", "held_notice", "newer_notice", "sole_unsettled_basis", "fallback_notice", "prediction_notice")


@router.get("/shared/{token}")
def shared(token: str):
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        if data.get("typ") != "share":
            raise ValueError
    except Exception:
        raise HTTPException(404, "الرابط غير صالح أو منتهي")
    a = q1("SELECT result_json, created_at, share_version FROM analyses WHERE id=?", (data["aid"],))
    if not a or a["share_version"] != data.get("sv", 0):
        raise HTTPException(404, "الرابط غير صالح أو منتهي")
    full = merge_reviewed_explanations(data["aid"], json.loads(a["result_json"]))
    res = {k: full[k] for k in _SHARED_KEYS if k in full}
    if notice := _outdated(full):
        res["outdated_notice"] = notice
    # حقوق كل طرف كما في النصوص، دون بيان أيهم صاحب التقرير ولا تقييم موقفه. ترتيب التقرير يبدأ بطرف صاحبه، فيُرتب هنا ترتيباً ثابتاً
    parties = full.get("parties") or {}
    res["parties"] = {"groups": [{k: v for k, v in g.items() if k != "is_user"} for g in sorted(parties.get("groups") or [], key=lambda g: g["party"])
                                 if g["rights"] or g["obligations"]],
                      "unattributed": parties.get("unattributed") or []}
    names = "، ".join(d["name_ar"] for d in res.get("domains", []))
    res["summary"] = "نصوص نظامية متصلة بموضوع" + (f" في مجال: {names}." if names else ".")
    return {"title": "تقرير قانوني" + (f" — {names}" if names else ""), "created_at": a["created_at"], "result": res, "shared": True}


@router.delete("/cases/{case_id}")
def delete_case(case_id: int, user=Depends(current_user)):
    own_case(case_id, user)
    for f in q("SELECT storage_key FROM user_files WHERE case_id=? AND owner_id=?", (case_id, user["id"])):
        filesvc.delete_blob(f["storage_key"])
    with tx() as c:
        c.execute("DELETE FROM citation_reports WHERE analysis_id IN (SELECT id FROM analyses WHERE case_id=?)", (case_id,))
        c.execute("DELETE FROM user_files WHERE case_id=?", (case_id,))
        c.execute("DELETE FROM analyses WHERE case_id=?", (case_id,))
        c.execute("DELETE FROM case_answers WHERE case_id=?", (case_id,))
        c.execute("DELETE FROM case_events WHERE case_id=?", (case_id,))
        c.execute("DELETE FROM cases WHERE id=?", (case_id,))
    return {"ok": True}
