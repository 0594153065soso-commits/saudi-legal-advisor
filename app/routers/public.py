from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import adoption, amended, analysis, library, newer, status_proof
from ..config import TERMS_VERSION, settings
from ..llm import external_ai_info
from ..db import q, q1, rows
from ..security import optional_user, rate_limit, require
from .common import check_and_count

router = APIRouter(prefix="/api", tags=["المكتبة والمحتوى العام"], dependencies=[Depends(rate_limit)])


@router.get("/meta")
def meta():
    return {
        "doc_types": library.DOC_TYPES, "legal_status": library.LEGAL_STATUS, "review_status": library.REVIEW_STATUS,
        "demo_documents": q1("SELECT COUNT(*) n FROM documents WHERE is_demo=1")["n"],
        "external_ai": external_ai_info(),
        "strict_sources": settings.strict_sources,
        "operator": {"name": settings.operator_name, "support_email": settings.support_email},
        "terms_version": TERMS_VERSION,
        "pilot": settings.pilot_mode,
        "auto_delete_files": settings.env == "production",
        "file_retention_days": settings.file_retention_days,
        "official_documents": q1("SELECT COUNT(*) n FROM documents WHERE is_demo=0 AND current_version_id IS NOT NULL AND org_id IS NULL")["n"],
    }


@router.get("/domains")
def domains():
    ds = rows(q("SELECT id, code, parent_id, name_ar, is_mvp, sort_order FROM domains ORDER BY sort_order"))
    tops = [d for d in ds if d["parent_id"] is None]
    for t in tops:
        t["children"] = [d for d in ds if d["parent_id"] == t["id"]]
    return tops


@router.get("/glossary")
def glossary():
    return rows(q("SELECT term, explanation FROM glossary ORDER BY term"))


@router.get("/authorities")
def authorities(domain: str | None = None):
    if domain:
        return rows(q("SELECT * FROM authorities WHERE domain_code=? OR domain_code IS NULL", (domain,)))
    return rows(q("SELECT * FROM authorities"))


@router.get("/plans")
def plans():
    return rows(q("SELECT * FROM plans WHERE active=1"))


@router.get("/sources")
def sources_public():
    return rows(q("SELECT id, name_ar, category, home_url, legislation_url, access_method, status, last_verified_at FROM sources ORDER BY category, name_ar"))


@router.get("/library/search")
def search(q_: str = Query("", alias="q"), domain: str | None = None, doc_type: str | None = None, status: str | None = None,
           user=Depends(optional_user)):
    """بحث باللغة الطبيعية داخل الوثائق المعتمدة فقط. الزائر يحصل على 5 نتائج."""
    text = q_.strip()
    if not text:
        return {"results": [], "message": "اكتب ما تبحث عنه"}
    if user:
        check_and_count(user, "searches")
    res = analysis.search_page(text, limit=10 if user else 5, domain=domain, doc_type=doc_type, status=status,
                               org_id=user.get("org_id") if user else None)
    old = [] if domain or doc_type or status else analysis.amended_near(text, user.get("org_id") if user else None)
    return {"results": [_slim(r) for r in res], "amended": old,
            "message": None if res else analysis.FOREIGN_MSG if analysis.about_other_country(text) else "لم نعثر في المصادر المعتمدة المتاحة لدينا على نتائج مطابقة."}


def _slim(r: dict) -> dict:
    return {k: r[k] for k in ("id", "document_id", "version_id", "version_no", "article_no", "label", "text", "title", "issuer",
                              "doc_type", "legal_status", "official_url", "last_verified_at", "is_demo", "domain_code", "score")} | {
        "approval_mode": r.get("approval_mode", "human"), "status_proof": r.get("status_proof"),
        "legal_status_ar": library.LEGAL_STATUS.get(r["legal_status"]), "doc_type_ar": library.DOC_TYPES.get(r["doc_type"]),
        "match_reasons": r.get("match_reasons", []), "newer": newer.of(r["official_url"], r["label"], r["text"])}


@router.get("/library/documents")
def list_documents(domain: str | None = None, doc_type: str | None = None, user=Depends(optional_user)):
    sql = """SELECT d.id, d.uid, d.title, d.doc_type, d.issuer, d.legal_status, d.domain_code, d.is_demo, d.last_verified_at, d.official_url, d.approval_mode,
                    v.version_no FROM documents d JOIN document_versions v ON v.id=d.current_version_id
             WHERE d.is_enabled=1 AND (d.org_id IS NULL OR d.org_id=?)"""
    params: list = [user.get("org_id") if user else -1]
    if domain:
        sql += " AND d.domain_code=?"
        params.append(domain)
    if doc_type:
        sql += " AND d.doc_type=?"
        params.append(doc_type)
    out = rows(q(sql + " ORDER BY d.title", params))
    proven = status_proof.proven()
    for d in out:
        status_proof.settle(d, proven, "id")
        d["legal_status_ar"] = library.LEGAL_STATUS[d["legal_status"]]
        d["doc_type_ar"] = library.DOC_TYPES.get(d["doc_type"], d["doc_type"])
    return out


def _can_view_doc(d: dict, user: dict | None) -> bool:
    if d["org_id"] and (not user or user.get("org_id") != d["org_id"]):
        return False
    if not d["is_enabled"] and not library.is_staff(user):
        return False
    if not d["current_version_id"]:
        return bool(user) and user["role"] in ("admin", "reviewer", "content_manager")
    return True


@router.get("/library/documents/{doc_id}")
def get_document(doc_id: int, version_id: int | None = None, user=Depends(optional_user)):
    d = library.document_detail(doc_id, version_id)
    if not d or not _can_view_doc(d, user):
        raise HTTPException(404, "الوثيقة غير موجودة")
    staff = bool(user) and user["role"] in ("admin", "reviewer", "content_manager")
    if version_id and not staff:
        v = q1("SELECT review_status FROM document_versions WHERE id=? AND document_id=?", (version_id, doc_id))
        if not v or v["review_status"] not in ("approved", "superseded"):
            raise HTTPException(404, "الإصدار غير متاح")
    if not staff:
        d["versions"] = [v for v in d["versions"] if v["review_status"] in ("approved", "superseded")]
    if d["shown_version_id"] == d["current_version_id"]:
        status_proof.settle(d, key="id")
        d["legal_status_ar"] = library.LEGAL_STATUS.get(d["legal_status"], d["legal_status"])
    d["amended"] = amended.of_version(d["shown_version_id"])
    d["adopted"] = adoption.of_version(d["shown_version_id"])
    d |= newer.of_document(d["official_url"], d["articles"]) if d["shown_version_id"] == d["current_version_id"] else {"newer": {}, "newer_added": [], "newer_document": None}
    return d


@router.get("/library/documents/{doc_id}/diff")
def doc_diff(doc_id: int, old: int, new: int, user=Depends(optional_user)):
    d = q1("SELECT org_id, is_enabled, current_version_id FROM documents WHERE id=?", (doc_id,))
    if not d or not _can_view_doc(dict(d), user):
        raise HTTPException(404, "الوثيقة غير موجودة")
    for vid in (old, new):
        v = q1("SELECT document_id, review_status FROM document_versions WHERE id=?", (vid,))
        if not v or v["document_id"] != doc_id:
            raise HTTPException(404, "إصدار غير موجود")
        staff = bool(user) and user["role"] in ("admin", "reviewer", "content_manager")
        if not staff and v["review_status"] not in ("approved", "superseded"):
            raise HTTPException(404, "إصدار غير متاح")
    return library.diff_versions(old, new)


@router.get("/library/articles/{article_id}")
def get_article(article_id: int, user=Depends(optional_user)):
    a = library.article_for_viewer(article_id, user)
    if not a:
        raise HTTPException(404, "المادة غير موجودة")
    a["neighbours"] = library.neighbours(a)
    return a


@router.get("/judgments")
def judgments(q_: str = Query("", alias="q"), domain: str | None = None):
    if q_.strip():
        res = library.search_judgments(q_, limit=10, domain=domain)
    else:
        sql = "SELECT * FROM judgments WHERE review_status='approved'"
        params = []
        if domain:
            sql += " AND domain_code=?"
            params.append(domain)
        res = rows(q(sql + " ORDER BY judgment_date DESC LIMIT 50", params))
    for r in res:
        r.pop("norm_text", None)
    return {"results": res, "note": "الأحكام المنشورة والمتاحة في المصادر المعتمدة فقط، ولا تشمل جميع أحكام المحاكم."}


@router.get("/judgments/{jid}")
def judgment(jid: int):
    j = q1("SELECT * FROM judgments WHERE id=? AND review_status='approved'", (jid,))
    if not j:
        raise HTTPException(404, "الحكم غير موجود")
    j = dict(j)
    j.pop("norm_text", None)
    return j


class CompareIn(BaseModel):
    left_article_id: int | None = None
    right_article_id: int | None = None
    left_text: str | None = None
    right_text: str | None = None


@router.post("/compare/texts")
def compare_texts(body: CompareIn, user=Depends(require("compare.use"))):
    def get(aid, txt):
        if aid:
            a = library.article_for_viewer(aid, user)  # سياسة العرض نفسها: لا مواد غير معتمدة
            if not a:
                raise HTTPException(404, "المادة غير موجودة")
            return a["text"]
        txt = txt or ""
        if len(txt) > 50_000 or txt.count("\n") > 2_000:  # زمن المقارنة يتضاعف بعدد الأسطر
            raise HTTPException(400, "النص أطول من حد المقارنة (50 ألف حرف و2000 سطر). قارن جزءاً منه.")
        return txt
    return {"ops": library.diff_texts(get(body.left_article_id, body.left_text), get(body.right_article_id, body.right_text))}


class CompareJudgmentsIn(BaseModel):
    ids: list[int] = Field(max_length=4)


@router.post("/compare/judgments")
def compare_judgments(body: CompareJudgmentsIn, user=Depends(require("compare.use"))):
    js = [dict(r) for r in q(f"SELECT * FROM judgments WHERE review_status='approved' AND id IN ({','.join('?' * len(body.ids[:4]))})", body.ids[:4])] if body.ids else []
    if len(js) < 2:
        raise HTTPException(400, "اختر حكمين على الأقل")
    sets = [set(j["norm_text"].split()) for j in js]
    common = set.intersection(*sets)
    for j, s in zip(js, sets):
        j["unique_terms"] = sorted(s - common)[:15]
        j.pop("norm_text", None)
    return {"judgments": js, "common_terms": sorted(common)[:20],
            "note": "المقارنة آلية بالمصطلحات؛ أوجه التشابه لا تعني تطابق الوقائع الجوهرية."}


@router.get("/alerts")
def alerts(user=Depends(optional_user)):
    if user:
        ints = [r["domain_code"] for r in q("SELECT domain_code FROM user_interests WHERE user_id=?", (user["id"],))]
        if ints:
            return rows(q(f"SELECT * FROM alerts WHERE domain_code IN ({','.join('?' * len(ints))}) OR domain_code IS NULL ORDER BY id DESC LIMIT 50", ints))
    return rows(q("SELECT * FROM alerts ORDER BY id DESC LIMIT 20"))
