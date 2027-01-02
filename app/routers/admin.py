import json
import shutil
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .. import files as filesvc
from .. import legal_registry, library
from ..db import q, q1, rows, tx
from ..config import settings
from ..security import ROLES, audit, clear_login_failures, hash_password, rate_limit, require

router = APIRouter(prefix="/api/admin", tags=["الإدارة"], dependencies=[Depends(rate_limit)])


# ------------------------------------------------------------------ المصادر
class SourceIn(BaseModel):
    name_ar: str
    category: str = "قطاعي"
    allowed_domain: str
    home_url: str
    legislation_url: str | None = None
    doc_types: str = ""
    access_method: str = "manual"
    terms_notes: str | None = None
    status: str = "needs_review"
    reviewer: str | None = None
    access_notes: str = ""


def host_in_domain(host: str | None, allowed_domain: str) -> bool:
    """مطابقة آمنة: النطاق نفسه أو نطاق فرعي حقيقي له فقط (evilboe.gov.sa لا يطابق boe.gov.sa)."""
    if not host:
        return False
    h = host.lower().rstrip(".")
    dom = allowed_domain.lower().strip().lstrip(".").rstrip(".")
    return bool(dom) and (h == dom or h.endswith("." + dom))


def _check_url(url: str | None, allowed_domain: str):
    if not url:
        return
    try:
        u = urlparse(url.strip())
        port = u.port
    except ValueError:
        raise HTTPException(400, "رابط غير صالح")
    if u.scheme != "https" or u.username or u.password or port not in (None, 443) or not host_in_domain(u.hostname, allowed_domain):
        raise HTTPException(400, f"الرابط يجب أن يكون https وضمن النطاق المسموح {allowed_domain} دون بيانات دخول أو منفذ مخصص")


def _resolves_public(host: str) -> bool:
    """حماية SSRF عند طلبات الخادم: كل عناوين النطاق يجب أن تكون عامة (لا شبكات داخلية أو محلية)."""
    import ipaddress
    import socket
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return bool(infos)


@router.get("/sources")
def sources(user=Depends(require("library.read"))):
    if user["role"] not in ("admin", "content_manager", "reviewer"):
        raise HTTPException(403, "ليست لديك صلاحية")
    out = rows(q("SELECT s.*, (SELECT COUNT(*) FROM documents d WHERE d.source_id=s.id) AS documents FROM sources s ORDER BY category, name_ar"))
    return out


@router.post("/sources")
def add_source(body: SourceIn, user=Depends(require("sources.manage"))):
    _check_url(body.home_url, body.allowed_domain)
    _check_url(body.legislation_url, body.allowed_domain)
    d = body.model_dump(exclude_none=True)
    with tx() as c:
        cur = c.execute(f"INSERT INTO sources({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
    audit(user["id"], "source.create", f"source:{cur.lastrowid}", body.name_ar)
    return {"id": cur.lastrowid}


class SourcePatch(BaseModel):
    status: str | None = None
    reviewer: str | None = None
    access_notes: str | None = None
    terms_notes: str | None = None
    access_method: str | None = None
    legislation_url: str | None = None


@router.patch("/sources/{sid}")
def patch_source(sid: int, body: SourcePatch, user=Depends(require("sources.manage"))):
    s = q1("SELECT * FROM sources WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "المصدر غير موجود")
    d = body.model_dump(exclude_none=True)
    if "legislation_url" in d:
        _check_url(d["legislation_url"], s["allowed_domain"])
    if d:
        with tx() as c:
            c.execute(f"UPDATE sources SET {','.join(k + '=?' for k in d)} WHERE id=?", list(d.values()) + [sid])
        if d.get("status") == "stopped":
            with tx() as c:  # إيقاف مصدر عند الشك يوقف وثائقه عن محرك الإجابة
                c.execute("UPDATE documents SET is_enabled=0 WHERE source_id=?", (sid,))
            library._INDEX.invalidate()
    audit(user["id"], "source.update", f"source:{sid}", json.dumps(d, ensure_ascii=False))
    return {"ok": True}


@router.post("/sources/{sid}/check")
def check_source(sid: int, user=Depends(require("sources.manage"))):
    """يفحص توفر الرابط الرسمي (كشف الروابط المعطلة). لا يطلب إلا روابط ضمن النطاق المسموح للمصدر (حماية من SSRF)."""
    s = q1("SELECT * FROM sources WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "المصدر غير موجود")
    url = s["legislation_url"] or s["home_url"]
    _check_url(url, s["allowed_domain"])
    if not _resolves_public(urlparse(url).hostname):
        raise HTTPException(400, "النطاق لا يشير إلى عنوان عام؛ رُفض الطلب (حماية SSRF)")
    try:
        r = httpx.head(url, follow_redirects=False, timeout=10)
        result = f"HTTP {r.status_code}"
        ok = r.status_code < 400
    except Exception as e:
        result, ok = f"تعذر الوصول: {type(e).__name__}", False
    with tx() as c:
        c.execute("UPDATE sources SET last_sync_at=datetime('now'), last_sync_result=?" + (", last_verified_at=datetime('now')" if ok else "") + " WHERE id=?", (result, sid))
    return {"ok": ok, "result": result}


# ------------------------------------------------------------------ الوثائق
class DocIn(BaseModel):
    title: str = Field(min_length=3)
    doc_type: str
    issuer: str
    text: str = Field(min_length=10)
    doc_number: str | None = None
    source_id: int | None = None
    domain_code: str | None = None
    issued_at: str | None = None
    published_at: str | None = None
    effective_at: str | None = None
    legal_status: str = "unverified"
    status_evidence: str | None = None
    official_url: str | None = None
    keywords: str = ""
    usage_rights: str = "لم تحدد"
    is_demo: int = 0


def _validate_doc(d: dict):
    if d["doc_type"] not in library.DOC_TYPES:
        raise HTTPException(400, "نوع وثيقة غير معروف")
    if d.get("legal_status") not in library.LEGAL_STATUS:
        raise HTTPException(400, "حالة غير معروفة")
    if d.get("official_url"):
        if not d.get("source_id"):
            raise HTTPException(400, "الرابط الرسمي يتطلب ربط الوثيقة بمصدر مسجل")
        s = q1("SELECT allowed_domain FROM sources WHERE id=?", (d["source_id"],))
        if not s:
            raise HTTPException(400, "المصدر غير موجود")
        _check_url(d["official_url"], s["allowed_domain"])


@router.post("/documents")
def import_document(body: DocIn, user=Depends(require("content.edit"))):
    d = body.model_dump()
    text = d.pop("text")
    _validate_doc(d)
    r = library.create_document(d, text, user["id"])
    audit(user["id"], "document.import", f"document:{r['document_id']}", body.title)
    return r | {"review_status": "pending", "message": "أضيفت الوثيقة بحالة «قيد المراجعة» ولن تُستخدم في الإجابات حتى اعتمادها."}


@router.post("/documents/upload")
def import_document_file(file: UploadFile = File(...), meta: str = Form(...), user=Depends(require("content.edit"))):
    data = file.file.read(25 * 1024 * 1024 + 1)
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(400, "الملف أكبر من 25 ميجابايت")
    try:
        doc = DocIn(**{**json.loads(meta), "text": "المادة (1): يُستخرج من الملف"})
    except (ValueError, TypeError):
        raise HTTPException(400, "بيانات الوثيقة ناقصة أو غير صالحة: يلزم العنوان والنوع والجهة على الأقل")
    try:
        mime = filesvc.sniff(file.filename or "x", data)
        text, method = filesvc.extract_text(mime, data)
    except filesvc.UploadError as e:
        raise HTTPException(400, str(e))
    if not text.strip():
        raise HTTPException(400, "تعذر استخراج نص من الملف (قد يحتاج OCR). الصق النص يدوياً.")
    r = import_document(doc.model_copy(update={"text": text}), user)
    orig = library.attach_original(r["version_id"], file.filename or "original", mime, data, method)
    audit(user["id"], "document.original", f"version:{r['version_id']}", orig["original_sha256"])
    return r | orig | {"message": r["message"] + " حُفظ الملف الأصلي مع بصمته؛ قارن النص المستخرج بالأصل وقيّم جودته قبل الاعتماد."}


@router.get("/versions/{vid}")
def version_detail(vid: int, user=Depends(require("content.edit"))):
    v = q1("""SELECT v.id, v.document_id, v.version_no, v.review_status, v.sha256, v.original_filename, v.original_mime, v.original_size,
                     v.original_sha256, v.extraction_method, v.extraction_quality, v.extraction_notes, v.language, v.text_encoding,
                     v.submitted_by, v.reviewed_by, v.reviewed_at, v.review_notes, v.change_summary, v.full_text, d.title
              FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE v.id=?""", (vid,))
    if not v:
        raise HTTPException(404, "الإصدار غير موجود")
    out = dict(v)
    out["extraction_quality_ar"] = library.EXTRACTION_QUALITY.get(out["extraction_quality"], "")
    out["articles"] = rows(q("SELECT id, label, text FROM articles WHERE version_id=? ORDER BY position", (vid,)))
    return out


@router.get("/versions/{vid}/original")
def version_original(vid: int, user=Depends(require("content.edit"))):
    from fastapi.responses import Response
    try:
        meta, data = library.read_original(vid)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    audit(user["id"], "document.original.read", f"version:{vid}", "")
    return Response(content=data, media_type=meta["original_mime"] or "application/octet-stream",
                    headers={"Content-Disposition": "attachment", "X-Original-SHA256": meta["original_sha256"]})


class ExtractionIn(BaseModel):
    quality: str
    notes: str = Field(default="", max_length=2000)


@router.post("/versions/{vid}/extraction")
def version_extraction(vid: int, body: ExtractionIn, user=Depends(require("content.edit"))):
    if body.quality == "good" and len(body.notes.strip()) < 10:
        raise HTTPException(400, "اكتب ما قارنته بالأصل (10 أحرف على الأقل) قبل تقييم الاستخراج بـ«جيدة»")
    try:
        library.set_extraction_quality(vid, body.quality, body.notes)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(user["id"], "version.extraction", f"version:{vid}", body.quality)
    return {"ok": True, "quality": body.quality}


class VersionIn(BaseModel):
    text: str = Field(min_length=10)
    change_summary: str = ""


@router.post("/documents/{doc_id}/versions")
def new_version(doc_id: int, body: VersionIn, user=Depends(require("content.edit"))):
    if not q1("SELECT 1 FROM documents WHERE id=?", (doc_id,)):
        raise HTTPException(404, "الوثيقة غير موجودة")
    vid = library.add_version(doc_id, body.text, user["id"], body.change_summary)
    if vid is None:
        return {"changed": False, "message": "البصمة الرقمية لم تتغير؛ لا يوجد إصدار جديد."}
    audit(user["id"], "document.version", f"document:{doc_id}", f"version:{vid}")
    return {"changed": True, "version_id": vid, "message": "أنشئ إصدار جديد قيد المراجعة. الإصدار المعتمد الحالي يبقى مستخدماً حتى الاعتماد."}


class ReviewIn(BaseModel):
    approve: bool
    notes: str = ""


@router.post("/versions/{vid}/review")
def review(vid: int, body: ReviewIn, user=Depends(require("content.approve"))):
    try:
        r = library.review_version(vid, user["id"], body.approve, body.notes)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(user["id"], "version.approve" if body.approve else "version.reject", f"version:{vid}", body.notes)
    return r


@router.get("/documents")
def all_documents(status: str | None = None, user=Depends(require("content.edit"))):
    sql = """SELECT d.id, d.uid, d.title, d.doc_type, d.issuer, d.legal_status, d.is_enabled, d.is_demo, d.domain_code, d.last_verified_at,
                    d.current_version_id, s.name_ar AS source_name,
                    (SELECT COUNT(*) FROM document_versions v WHERE v.document_id=d.id AND v.review_status='pending') AS pending_versions
             FROM documents d LEFT JOIN sources s ON s.id=d.source_id"""
    out = rows(q(sql + " ORDER BY d.id DESC"))
    if status == "pending":
        out = [d for d in out if d["pending_versions"]]
    return out


@router.get("/review-queue")
def review_queue(user=Depends(require("content.edit"))):
    return rows(q("""SELECT v.id AS version_id, v.version_no, v.created_at, v.change_summary, v.sha256, v.submitted_by, d.id AS document_id, d.title,
                            v.original_sha256, v.original_filename, v.extraction_method, v.extraction_quality, v.extraction_notes,
                            (SELECT id FROM document_versions p WHERE p.document_id=d.id AND p.review_status='approved') AS approved_version_id
                     FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE v.review_status='pending' ORDER BY v.id"""))


class DocPatch(BaseModel):
    legal_status: str | None = None
    status_evidence: str | None = None
    is_enabled: int | None = None
    effective_at: str | None = None
    amended_at: str | None = None
    official_url: str | None = None
    domain_code: str | None = None
    keywords: str | None = None


@router.patch("/documents/{doc_id}")
def patch_document(doc_id: int, body: DocPatch, user=Depends(require("content.edit"))):
    d0 = q1("SELECT * FROM documents WHERE id=?", (doc_id,))
    if not d0:
        raise HTTPException(404, "الوثيقة غير موجودة")
    d = body.model_dump(exclude_none=True)
    if "legal_status" in d and not has_approve(user):
        raise HTTPException(403, "تغيير حالة النفاذ يحتاج صلاحية الاعتماد")
    if d.get("legal_status") in ("in_force", "amended"):
        # الحالة النظامية الموثقة لا تُضبط بنص حر؛ تُسجل فقط عبر تحقق موثق من المصدر الرسمي
        raise HTTPException(400, "حالة «نافذة/معدلة» تُسجل عبر «تحقق من المصدر الرسمي» (POST /api/admin/documents/{id}/official-check) لا بالتعديل المباشر")
    if d.get("is_enabled") == 1 and d0["source_id"]:
        src = q1("SELECT status FROM sources WHERE id=?", (d0["source_id"],))
        if src and src["status"] == "stopped":
            raise HTTPException(400, "لا يمكن تفعيل وثيقة مصدرها متوقف. أعد تفعيل المصدر أولاً بعد مراجعته.")
    if "legal_status" in d:
        # أي تغيير في الحالة يُسقط التحقق السابق منها
        d["status_verified_at"] = None
    if "legal_status" in d and d["legal_status"] not in library.LEGAL_STATUS:
        raise HTTPException(400, "حالة غير معروفة")
    if "official_url" in d:
        _validate_doc({**dict(d0), **d})
    if d:
        with tx() as c:
            c.execute(f"UPDATE documents SET {','.join(k + '=?' for k in d)} WHERE id=?", list(d.values()) + [doc_id])
        library._INDEX.invalidate()
    audit(user["id"], "document.update", f"document:{doc_id}", json.dumps(d, ensure_ascii=False))
    return {"ok": True}


class OfficialCheckIn(BaseModel):
    matches: bool
    status_confirmed: str | None = Field(default=None, pattern="^(in_force|amended|unverified)$")
    notes: str = Field(min_length=10, max_length=2000)


@router.post("/documents/{doc_id}/official-check")
def official_check(doc_id: int, body: OfficialCheckIn, user=Depends(require("content.approve"))):
    """مقارنة موثقة بالنص المنشور رسمياً: يسجلها مراجع مختص مع ملاحظاته. وحدها تحدّث «آخر تحقق» والحالة الموثقة."""
    d = q1("SELECT d.source_id, s.status FROM documents d LEFT JOIN sources s ON s.id=d.source_id WHERE d.id=?", (doc_id,))
    if not d:
        raise HTTPException(404, "الوثيقة غير موجودة")
    if body.status_confirmed in ("in_force", "amended") and (not d["source_id"] or d["status"] != "active"):
        raise HTTPException(400, "توثيق النفاذ يتطلب مصدراً رسمياً مسجلاً بحالة «نشط»")
    try:
        r = library.record_official_check(doc_id, user["id"], body.matches, body.notes, body.status_confirmed)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(user["id"], "document.official_check", f"document:{doc_id}", f"matches={body.matches} status={body.status_confirmed}")
    return r


@router.get("/explanations")
def explanation_queue(status: str = "pending", user=Depends(require("explanations.review"))):
    """قائمة شروح النموذج بانتظار المراجعة، مع نص المادة المقتبسة. لا تعرض وقائع القضية."""
    if status not in ("pending", "approved", "edited", "rejected"):
        raise HTTPException(400, "حالة غير معروفة")
    out = rows(q("""SELECT e.id, e.analysis_id, e.article_id, e.version_id, e.model, e.generated_text, e.approved_text, e.status, e.reason,
                           e.reviewed_at, e.created_at, a.label AS article_label, a.text AS article_text, d.title AS document_title, d.legal_status, d.is_demo
                    FROM explanation_reviews e JOIN articles a ON a.id=e.article_id JOIN documents d ON d.id=a.document_id
                    WHERE e.status=? ORDER BY e.id LIMIT 200""", (status,)))
    from ..analysis import claim_support
    for e in out:
        level, reason = claim_support(e["generated_text"], e["article_text"])
        e["auto_check"] = {"level": level, "reason": reason}  # إرشاد للمراجع فقط، لا يغني عن حكمه
    return out


class ExplanationDecision(BaseModel):
    decision: str            # approve | edit | reject
    text: str | None = Field(default=None, max_length=4000)
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/explanations/{eid}")
def review_explanation(eid: int, body: ExplanationDecision, user=Depends(require("explanations.review"))):
    e = q1("SELECT * FROM explanation_reviews WHERE id=?", (eid,))
    if not e:
        raise HTTPException(404, "غير موجود")
    if e["status"] != "pending":
        raise HTTPException(400, "رُوجع هذا الشرح سابقاً")
    if body.decision not in ("approve", "edit", "reject"):
        raise HTTPException(400, "قرار غير معروف")
    if body.decision == "edit" and not (body.text or "").strip():
        raise HTTPException(400, "اكتب النص المعدل")
    status = {"approve": "approved", "edit": "edited", "reject": "rejected"}[body.decision]
    text = e["generated_text"] if status == "approved" else (body.text.strip() if status == "edited" else None)
    with tx() as c:
        c.execute("UPDATE explanation_reviews SET status=?, approved_text=?, reviewer_id=?, reason=?, reviewed_at=? WHERE id=?",
                  (status, text, user["id"], body.reason, library.now_iso(), eid))
    audit(user["id"], "explanation." + status, f"explanation:{eid}", body.reason)
    return {"id": eid, "status": status}


@router.get("/llm-usage")
def llm_usage(days: int = 30, user=Depends(require("audit.read"))):
    """الاستهلاك والتكلفة التقريبية بحسب الرموز. لا يحتوي محتوى أي قضية."""
    days = max(1, min(days, 365))
    since = f"-{days} days"
    by_outcome = rows(q("SELECT outcome, COUNT(*) n FROM llm_usage WHERE created_at >= datetime('now', ?) GROUP BY outcome", (since,)))
    by_day = rows(q("""SELECT date(created_at) day, COUNT(*) calls, COALESCE(SUM(input_tokens),0) input_tokens, COALESCE(SUM(output_tokens),0) output_tokens
                       FROM llm_usage WHERE created_at >= datetime('now', ?) GROUP BY day ORDER BY day DESC""", (since,)))
    return {"days": days, "by_outcome": by_outcome, "by_day": by_day,
            "limits": {"per_user_daily": settings.llm_daily_limit_per_user, "total_daily": settings.llm_daily_limit_total, "timeout_seconds": settings.llm_timeout_seconds}}


@router.get("/library-status")
def library_status(user=Depends(require("content.edit"))):
    """أرقام فعلية من قاعدة البيانات عن المكتبة، لكل مجال. لا تقديرات."""
    out = []
    for d in rows(q("SELECT code, name_ar FROM domains WHERE parent_id IS NULL ORDER BY id")):
        c = d["code"]
        n = lambda sql: q1(sql, (c,))["n"]
        out.append({
            "domain": c, "name_ar": d["name_ar"],
            "documents": n("SELECT COUNT(*) n FROM documents WHERE domain_code=?"),
            "official": n("SELECT COUNT(*) n FROM documents WHERE domain_code=? AND is_demo=0"),
            "demo": n("SELECT COUNT(*) n FROM documents WHERE domain_code=? AND is_demo=1"),
            "approved": n("SELECT COUNT(*) n FROM documents d JOIN document_versions v ON v.id=d.current_version_id WHERE d.domain_code=? AND v.review_status='approved'"),
            "pending_review": n("SELECT COUNT(DISTINCT v.document_id) n FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE d.domain_code=? AND v.review_status='pending'"),
            "status_verified": n("SELECT COUNT(*) n FROM documents WHERE domain_code=? AND status_verified_at IS NOT NULL"),
            "with_original_file": n("SELECT COUNT(DISTINCT v.document_id) n FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE d.domain_code=? AND v.original_sha256 IS NOT NULL"),
            "eligible_strict": q1(f"""SELECT COUNT(*) n FROM documents d LEFT JOIN sources s ON s.id=d.source_id
                                     WHERE d.domain_code=? AND d.current_version_id IS NOT NULL AND {library.answer_clause(strict=True)}""", (c,))["n"],
        })
    totals = {k: sum(x[k] for x in out) for k in out[0] if k not in ("domain", "name_ar")} if out else {}
    totals["sources"] = q1("SELECT COUNT(*) n FROM sources")["n"]
    totals["sources_active"] = q1("SELECT COUNT(*) n FROM sources WHERE status='active'")["n"]
    totals["judgments_official"] = q1("SELECT COUNT(*) n FROM judgments WHERE is_demo=0")["n"]
    totals["judgments_demo"] = q1("SELECT COUNT(*) n FROM judgments WHERE is_demo=1")["n"]
    return {"by_domain": out, "totals": totals, "generated_at": library.now_iso()}


# ------------------------------------------------------------------ الحصر المرحلي وجمع المصادر الرسمية
@router.get("/collection-status")
def collection_status(user=Depends(require("content.edit"))):
    """لوحة إدارة المصادر: أرقام فعلية من قاعدة البيانات (القسم 9 من البرومبت). لا تقديرات."""
    from .. import collector
    return collector.status_report()


@router.get("/collection-attempts")
def collection_attempts(limit: int = 200, user=Depends(require("content.edit"))):
    return rows(q("""SELECT a.*, s.name_ar source_name, t.title target_title FROM collection_attempts a
                     LEFT JOIN sources s ON s.id=a.source_id LEFT JOIN collection_targets t ON t.id=a.target_id
                     ORDER BY a.id DESC LIMIT ?""", (max(1, min(limit, 1000)),)))


@router.post("/collection/check-sources")
def collection_check_sources(user=Depends(require("sources.manage"))):
    """محاولة وصول فعلية لكل جهة مسجلة. يسجل كل نتيجة في collection_attempts."""
    from .. import collector
    res = collector.check_sources(delay=0.2)
    audit(user["id"], "collection.check_sources", "sources", json.dumps(res, ensure_ascii=False))
    return res


@router.post("/collection/targets/{target_id}/fetch")
def collection_fetch_target(target_id: int, user=Depends(require("sources.manage"))):
    """تنزيل وثيقة مستهدفة من رابطها الرسمي (بعد robots.txt). النتيجة «قيد المراجعة» دائماً، لا اعتماد آلي."""
    from .. import collector
    try:
        res = collector.fetch_target(target_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    audit(user["id"], "collection.fetch", f"collection_targets:{target_id}", json.dumps(res, ensure_ascii=False))
    return res


def launch_blockers() -> list[dict]:
    """ما يمنع فتح المنصة للجمهور ولا يصلحه الكود: إعدادات وقرارات عند المالك."""
    from ..config import settings
    checks = [
        ("production_mode", settings.env == "production", "المنصة ليست في وضع الإنتاج (APP_ENV=production)"),
        ("operator_name", settings.operator_name, "اسم الجهة المشغلة غير محدد (OPERATOR_NAME)"),
        ("support_email", settings.support_email, "بريد الدعم غير محدد (SUPPORT_EMAIL)"),
        ("prices", not q1("SELECT 1 FROM plans WHERE active=1 AND code<>'free' AND price_sar_monthly IS NULL"), "أسعار الباقات المدفوعة غير محددة"),
        ("official_documents", q1("SELECT 1 FROM documents WHERE is_demo=0 AND current_version_id IS NOT NULL"), "لا وثائق رسمية في المكتبة"),
    ]
    if due := replacements_due():
        checks.append(("replacement_missing", False, "نصوص خرجت من الإجابات لانتهاء العمل بها ولم يدخل بديلها: " + "، ".join(due)
                       + ". اجمع البديل ثم شغّل collect.py recheck-held"))
    return [{"code": code, "message": message} for code, ok, message in checks if not ok]


def replacements_due() -> list[str]:
    """نص حل محله غيره وبديله ليس في الإجابات: يفقد المستخدم الموضوع كله ما لم يُنبَّه المدير."""
    today, out = library.now_iso()[:10], []
    for old, day in legal_registry.REPLACED_FROM.items():
        doc = q1("SELECT title FROM documents WHERE official_url=? AND current_version_id IS NOT NULL AND org_id IS NULL", (old,))
        if day <= today and doc and not q1("SELECT 1 FROM documents WHERE official_url=? AND current_version_id IS NOT NULL AND is_enabled=1 AND org_id IS NULL",
                                           (legal_registry.REPLACED_BY.get(old, ("",))[0],)):
            out.append(doc["title"])
    return out


@router.get("/readiness")
def readiness(user=Depends(require("audit.read"))):
    """فحص جاهزية التشغيل: الوضع الصارم، البيانات التجريبية، صلاحية معرّف النموذج."""
    from ..config import settings
    from ..llm import check_model_ready
    return {
        "env": settings.env, "strict_sources": settings.strict_sources, "launch_blockers": launch_blockers(),
        "demo_documents_present": q1("SELECT COUNT(*) n FROM documents WHERE is_demo=1 AND is_enabled=1")["n"],
        "eligible_documents": q1(f"SELECT COUNT(*) n FROM documents d LEFT JOIN sources s ON s.id=d.source_id WHERE d.current_version_id IS NOT NULL AND {library.eligibility_clause()}")["n"],
        "answer_documents": q1(f"SELECT COUNT(*) n FROM documents d LEFT JOIN sources s ON s.id=d.source_id WHERE d.current_version_id IS NOT NULL AND {library.answer_clause()}")["n"],
        "active_sources": q1("SELECT COUNT(*) n FROM sources WHERE status='active'")["n"],
        "llm_provider": settings.llm_provider, "llm_model": settings.anthropic_model if settings.llm_provider == "anthropic" else None,
        "llm_model_check": check_model_ready() if settings.llm_provider == "anthropic" else {"ok": None, "detail": "المزود الاستخراجي لا يحتاج نموذجاً"},
    }


def has_approve(user) -> bool:
    from ..security import has_perm
    return has_perm(user["role"], "content.approve")


class LinkIn(BaseModel):
    to_document_id: int
    relation: str = Field(pattern="^(implements|amends|repeals|related)$")


@router.post("/documents/{doc_id}/links")
def link_documents(doc_id: int, body: LinkIn, user=Depends(require("content.edit"))):
    if body.relation in ("repeals", "amends") and not has_approve(user):
        raise HTTPException(403, "تسجيل الإلغاء أو التعديل يحتاج صلاحية الاعتماد")
    if body.to_document_id == doc_id:
        raise HTTPException(400, "لا تُربط الوثيقة بنفسها")
    if not q1("SELECT 1 FROM documents WHERE id=?", (doc_id,)) or not q1("SELECT 1 FROM documents WHERE id=?", (body.to_document_id,)):
        raise HTTPException(404, "وثيقة غير موجودة")
    with tx() as c:
        c.execute("INSERT INTO document_links(from_document_id, to_document_id, relation) VALUES (?,?,?)", (doc_id, body.to_document_id, body.relation))
        if body.relation == "amends":
            c.execute("UPDATE documents SET amends_document_id=? WHERE id=?", (body.to_document_id, doc_id))
        if body.relation == "repeals":
            c.execute("UPDATE documents SET repealed_by_document_id=? WHERE id=?", (doc_id, body.to_document_id))
    audit(user["id"], "document.link", f"document:{doc_id}", f"{body.relation}->{body.to_document_id}")
    return {"ok": True}


# ------------------------------------------------------------------ الأحكام
class JudgmentIn(BaseModel):
    court: str
    dispute_type: str
    facts: str
    domain_code: str | None = None
    circuit: str | None = None
    case_number: str | None = None
    judgment_date: str | None = None
    claims: str | None = None
    legal_issues: str | None = None
    relied_texts: str | None = None
    principle: str | None = None
    ruling: str | None = None
    outcome_direction: str | None = None
    source_url: str | None = None
    finality: str | None = None
    source_id: int | None = None
    publication_ref: str | None = None
    usage_rights: str = "لم تحدد"


@router.post("/judgments")
def add_judgment(body: JudgmentIn, user=Depends(require("judgments.manage"))):
    from .. import arabic
    j = body.model_dump(exclude_none=True)
    if j.get("source_url"):
        if not j.get("source_id"):
            raise HTTPException(400, "رابط الحكم يتطلب ربطه بمصدر رسمي مسجل")
        s = q1("SELECT allowed_domain FROM sources WHERE id=?", (j["source_id"],))
        if not s:
            raise HTTPException(400, "المصدر غير موجود")
        _check_url(j["source_url"], s["allowed_domain"])
    for k in ("facts", "claims", "legal_issues", "ruling", "principle"):
        if j.get(k):
            j[k] = arabic.mask_pii(j[k])  # إخفاء البيانات الشخصية قبل النشر
    j["norm_text"] = library.judgment_norm(j)
    with tx() as c:
        cur = c.execute(f"INSERT INTO judgments({','.join(j)}) VALUES ({','.join('?' * len(j))})", list(j.values()))
    audit(user["id"], "judgment.create", f"judgment:{cur.lastrowid}")
    return {"id": cur.lastrowid, "review_status": "pending"}


@router.get("/judgments")
def list_judgments(user=Depends(require("judgments.manage"))):
    out = rows(q("SELECT * FROM judgments ORDER BY id DESC"))
    for r in out:
        r.pop("norm_text", None)
    return out


@router.post("/judgments/{jid}/review")
def review_judgment(jid: int, body: ReviewIn, user=Depends(require("content.approve"))):
    from ..config import settings
    j = q1("SELECT j.*, s.status AS source_status FROM judgments j LEFT JOIN sources s ON s.id=j.source_id WHERE j.id=?", (jid,))
    if not j:
        raise HTTPException(404, "الحكم غير موجود")
    if body.approve and settings.strict_sources and not j["is_demo"] and (j["source_status"] != "active" or not j["publication_ref"]):
        raise HTTPException(400, "اعتماد الحكم يتطلب مصدراً رسمياً نشطاً ومرجع نشر")
    with tx() as c:
        c.execute("UPDATE judgments SET review_status=?, verified_at=datetime('now'), verified_by=? WHERE id=?",
                  ("approved" if body.approve else "rejected", user["id"], jid))
    audit(user["id"], "judgment.review", f"judgment:{jid}", str(body.approve))
    return {"ok": True}


# ------------------------------------------------------------------ الاستشهادات والتدقيق
@router.get("/citation-reports")
def citation_reports(user=Depends(require("citations.review"))):
    return rows(q("""SELECT r.*, a.label, d.title FROM citation_reports r LEFT JOIN articles a ON a.id=r.article_id
                     LEFT JOIN documents d ON d.id=a.document_id ORDER BY r.id DESC"""))


class ResolveIn(BaseModel):
    status: str = Field(pattern="^(resolved|dismissed)$")


@router.post("/citation-reports/{rid}")
def resolve_report(rid: int, body: ResolveIn, user=Depends(require("citations.review"))):
    with tx() as c:
        c.execute("UPDATE citation_reports SET status=? WHERE id=?", (body.status, rid))
    audit(user["id"], "citation.resolve", f"citation_report:{rid}", body.status)
    return {"ok": True}


@router.get("/answer-audit")
def answer_audit(user=Depends(require("audit.read"))):
    out = rows(q("SELECT * FROM answer_audit ORDER BY id DESC LIMIT 200"))
    for r in out:
        for k in ("retrieved", "cited", "rejected_citations"):
            r[k] = json.loads(r[k])
    return out


@router.get("/audit-log")
def audit_log(user=Depends(require("audit.read"))):
    return rows(q("SELECT * FROM audit_log ORDER BY id DESC LIMIT 300"))


BACKUP_MAX_DAYS, DISK_MIN_BYTES = 7, 1024 ** 3


@router.get("/alerts")
def ops_alerts(user=Depends(require("audit.read"))):
    """ما يحتاج انتباه المدير الآن: أخطاء الخادم ومحاولات الدخول خلال 24 ساعة، والمساحة، وآخر نسخة احتياطية."""
    n = {r["action"]: r["n"] for r in q("SELECT action, COUNT(*) n FROM audit_log WHERE created_at >= datetime('now','-1 day') GROUP BY action")}
    out = []
    add = lambda code, count, message: out.append({"code": code, "count": count, "message": message})
    if c := n.get("server.error"):
        add("server_error", c, f"أخطاء غير متوقعة في الخادم خلال 24 ساعة: {c}. المسار والنوع في سجل الإجراءات.")
    if c := n.get("auth.locked"):
        add("auth_locked", c, f"مرات قفل الدخول بعد محاولات خاطئة خلال 24 ساعة: {c}. قد يكون البريد المجرَّب غير مسجل.")
    if (c := n.get("auth.mfa_failed", 0)) >= 5:
        add("mfa_failed", c, f"رموز تحقق خاطئة خلال 24 ساعة: {c}.")
    free = shutil.disk_usage(Path(settings.db_path).resolve().parent)[2]
    if free < DISK_MIN_BYTES:
        add("disk_low", 1, f"المساحة الباقية على القرص {free // 1024 ** 2} م.ب فقط.")
    last = q1("SELECT MAX(created_at) t FROM audit_log WHERE action='backup.done'")["t"]
    if not last or q1("SELECT ? < datetime('now', ?) old", (last, f"-{BACKUP_MAX_DAYS} days"))["old"]:
        add("backup_old", 1, f"آخر نسخة احتياطية مسجلة: {last[:10] if last else 'لا توجد'}. شغّل scripts/backup.py.")
    return {"alerts": out, "last_backup": last}


@router.get("/stats")
def stats(user=Depends(require("content.edit"))):
    one = lambda sql: q1(sql)["n"]
    return {
        "documents": one("SELECT COUNT(*) n FROM documents"),
        "approved_documents": one("SELECT COUNT(*) n FROM documents WHERE current_version_id IS NOT NULL"),
        "demo_documents": one("SELECT COUNT(*) n FROM documents WHERE is_demo=1"),
        "pending_versions": one("SELECT COUNT(*) n FROM document_versions WHERE review_status='pending'"),
        "articles_indexed": one("SELECT COUNT(*) n FROM articles a JOIN documents d ON d.current_version_id=a.version_id"),
        "judgments": one("SELECT COUNT(*) n FROM judgments"),
        "sources": one("SELECT COUNT(*) n FROM sources"),
        "sources_active": one("SELECT COUNT(*) n FROM sources WHERE status='active'"),
        "users": one("SELECT COUNT(*) n FROM users"),
        "analyses": one("SELECT COUNT(*) n FROM answer_audit"),
        "unsupported_answers": one("SELECT COUNT(*) n FROM answer_audit WHERE outcome='insufficient_sources'"),
        "open_citation_reports": one("SELECT COUNT(*) n FROM citation_reports WHERE status='open'"),
    }


# ------------------------------------------------------------------ المستخدمون والباقات
@router.get("/users")
def users(user=Depends(require("users.manage"))):
    return rows(q("SELECT id, email, display_name, role, plan_code, org_id, is_active, created_at FROM users ORDER BY id"))


class UserPatch(BaseModel):
    role: str | None = None
    plan_code: str | None = None
    is_active: int | None = None
    org_id: int | None = None


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, user=Depends(require("users.manage"))):
    d = body.model_dump(exclude_none=True)
    if "role" in d and d["role"] not in ROLES:
        raise HTTPException(400, "دور غير معروف")
    if uid == user["id"] and ("role" in d or d.get("is_active") == 0):
        raise HTTPException(400, "لا يمكنك تغيير دورك أو تعطيل حسابك بنفسك")
    if d:
        with tx() as c:
            c.execute(f"UPDATE users SET {','.join(k + '=?' for k in d)} WHERE id=?", list(d.values()) + [uid])
    audit(user["id"], "user.update", f"user:{uid}", json.dumps(d))
    return {"ok": True}


@router.post("/users/{uid}/reset-password")
def reset_password(uid: int, user=Depends(require("users.manage"))):
    """كلمة مرور مؤقتة تُعرض للمدير مرة واحدة، ويلزم صاحب الحساب تغييرها عند أول دخول. لا بريد خارجي في المنصة."""
    import secrets
    if uid == user["id"]:
        raise HTTPException(400, "غيّر كلمة مرورك من صفحة الإعدادات")
    u = q1("SELECT email FROM users WHERE id=?", (uid,))
    if not u:
        raise HTTPException(404, "المستخدم غير موجود")
    temp = secrets.token_urlsafe(9) + "7a"
    with tx() as c:
        c.execute("UPDATE users SET password_hash=?, must_change_password=1, token_version=token_version+1 WHERE id=?", (hash_password(temp), uid))
    clear_login_failures(u["email"])
    audit(user["id"], "user.password_reset", f"user:{uid}")
    return {"temporary_password": temp, "message": "سلّمها لصاحب الحساب بوسيلة آمنة بعد التأكد من هويته. لن تظهر مرة أخرى."}


class OrgIn(BaseModel):
    name: str
    kind: str = Field(pattern="^(law_firm|company)$")


@router.post("/organizations")
def create_org(body: OrgIn, user=Depends(require("users.manage"))):
    with tx() as c:
        cur = c.execute("INSERT INTO organizations(name, kind) VALUES (?,?)", (body.name, body.kind))
    return {"id": cur.lastrowid}


class PlanPatch(BaseModel):
    name_ar: str | None = None
    monthly_analyses: int | None = None
    monthly_searches: int | None = None
    max_uploads: int | None = None
    price_sar_monthly: float | None = None
    vat_percent: float | None = None
    discount_percent: float | None = None
    active: int | None = None
    unlimited_analyses: bool = False


@router.patch("/plans/{code}")
def patch_plan(code: str, body: PlanPatch, user=Depends(require("plans.manage"))):
    if not q1("SELECT 1 FROM plans WHERE code=?", (code,)):
        raise HTTPException(404, "الباقة غير موجودة")
    d = body.model_dump(exclude_none=True)
    unl = d.pop("unlimited_analyses", False)
    if unl:
        d["monthly_analyses"] = None
    sets = [k + "=?" for k in d] + ["updated_at=datetime('now')"]
    with tx() as c:
        c.execute(f"UPDATE plans SET {','.join(sets)} WHERE code=?", list(d.values()) + [code])
        if unl:
            c.execute("UPDATE plans SET monthly_analyses=NULL WHERE code=?", (code,))
    audit(user["id"], "plan.update", f"plan:{code}", json.dumps(d))
    return {"ok": True}


# ------------------------------------------------------------------ التصنيف
class DomainIn(BaseModel):
    code: str = Field(pattern=r"^[a-z_.0-9]+$")
    name_ar: str
    parent_code: str | None = None
    keywords: str = ""


@router.post("/domains")
def add_domain(body: DomainIn, user=Depends(require("content.edit"))):
    parent = q1("SELECT id FROM domains WHERE code=?", (body.parent_code,)) if body.parent_code else None
    if body.parent_code and not parent:
        raise HTTPException(400, "المجال الأب غير موجود")
    with tx() as c:
        c.execute("INSERT INTO domains(code, parent_id, name_ar, keywords) VALUES (?,?,?,?)", (body.code, parent["id"] if parent else None, body.name_ar, body.keywords))
    audit(user["id"], "domain.create", f"domain:{body.code}")
    return {"ok": True}
