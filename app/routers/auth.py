import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import files as filesvc
from ..db import q, q1, rows, tx
from ..security import (ROLE_LABELS, audit, current_user, decrypt, hash_password, make_token, rate_limit,
                        validate_password_strength, verify_password)

router = APIRouter(prefix="/api", tags=["الحساب"], dependencies=[Depends(rate_limit)])


class RegisterIn(BaseModel):
    email: str = Field(min_length=5, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=2, max_length=80)
    accept_terms: bool


class LoginIn(BaseModel):
    email: str
    password: str


def _public_user(u: dict) -> dict:
    return {"id": u["id"], "email": u["email"], "display_name": u["display_name"], "role": u["role"],
            "role_ar": ROLE_LABELS.get(u["role"], u["role"]), "plan_code": u["plan_code"], "org_id": u.get("org_id")}


@router.post("/auth/register")
def register(body: RegisterIn):
    if not body.accept_terms:
        raise HTTPException(400, "يجب الموافقة على الشروط وسياسة الخصوصية")
    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(400, "البريد الإلكتروني غير صالح")
    if err := validate_password_strength(body.password):
        raise HTTPException(400, err)
    if q1("SELECT 1 FROM users WHERE email=?", (email,)):
        raise HTTPException(409, "هذا البريد مسجل مسبقاً")
    with tx() as c:
        cur = c.execute("INSERT INTO users(email, display_name, password_hash, role, plan_code) VALUES (?,?,?,?,?)",
                        (email, body.display_name.strip(), hash_password(body.password), "individual", "free"))
    u = dict(q1("SELECT * FROM users WHERE id=?", (cur.lastrowid,)))
    audit(u["id"], "user.register", f"user:{u['id']}")
    return {"token": make_token(u["id"], u["role"]), "user": _public_user(u)}


@router.post("/auth/login")
def login(body: LoginIn):
    u = q1("SELECT * FROM users WHERE email=?", (body.email.strip().lower(),))
    if not u or not u["is_active"] or not verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "البريد أو كلمة المرور غير صحيحة")
    return {"token": make_token(u["id"], u["role"]), "user": _public_user(dict(u))}


@router.get("/me")
def me(user=Depends(current_user)):
    plan = q1("SELECT * FROM plans WHERE code=?", (user["plan_code"],))
    from .common import period
    usage = {r["kind"]: r["count"] for r in q("SELECT kind, count FROM usage_counters WHERE user_id=? AND period=?", (user["id"], period()))}
    interests = [r["domain_code"] for r in q("SELECT domain_code FROM user_interests WHERE user_id=?", (user["id"],))]
    from ..security import PERMISSIONS
    return {"user": _public_user(user), "plan": dict(plan) if plan else None, "usage": usage, "interests": interests,
            "permissions": sorted(PERMISSIONS.get(user["role"], set()))}


class InterestsIn(BaseModel):
    domains: list[str]


@router.put("/me/interests")
def set_interests(body: InterestsIn, user=Depends(current_user)):
    with tx() as c:
        c.execute("DELETE FROM user_interests WHERE user_id=?", (user["id"],))
        for d in body.domains[:20]:
            if q1("SELECT 1 FROM domains WHERE code=?", (d,)):
                c.execute("INSERT INTO user_interests(user_id, domain_code) VALUES (?,?)", (user["id"], d))
    return {"ok": True}


@router.get("/me/export")
def export_data(user=Depends(current_user)):
    """تنزيل بيانات المستخدم (حق الوصول وفق سياسة الخصوصية)."""
    cases = rows(q("SELECT * FROM cases WHERE owner_id=?", (user["id"],)))
    for c in cases:
        c["answers"] = rows(q("SELECT question, answer, created_at FROM case_answers WHERE case_id=?", (c["id"],)))
        c["analyses"] = [dict(a, result_json=json.loads(a["result_json"])) for a in rows(q("SELECT id, result_json, assessment, created_at FROM analyses WHERE case_id=?", (c["id"],)))]
        c["files"] = []
        for f in q("SELECT id, filename, mime, size_bytes, extracted_text_enc, created_at, retention_until FROM user_files WHERE case_id=? AND owner_id=?", (c["id"], user["id"])):
            c["files"].append({"filename": f["filename"], "mime": f["mime"], "size_bytes": f["size_bytes"], "created_at": f["created_at"],
                               "retention_until": f["retention_until"],
                               "extracted_text": decrypt(f["extracted_text_enc"]).decode() if f["extracted_text_enc"] else ""})
    audit(user["id"], "user.export", f"user:{user['id']}")
    return {"user": _public_user(user), "cases": cases}


@router.delete("/me")
def delete_account(user=Depends(current_user)):
    """حذف الحساب وجميع القضايا والملفات. سجل التدقيق يحتفظ فقط بمعرّفات بلا محتوى."""
    for f in q("SELECT storage_key FROM user_files WHERE owner_id=?", (user["id"],)):
        filesvc.delete_blob(f["storage_key"])
    filesvc.delete_user_dir(user["id"])
    with tx() as c:
        c.execute("DELETE FROM user_files WHERE owner_id=?", (user["id"],))
        c.execute("DELETE FROM citation_reports WHERE reporter_id=?", (user["id"],))
        c.execute("DELETE FROM analyses WHERE owner_id=?", (user["id"],))
        c.execute("DELETE FROM cases WHERE owner_id=?", (user["id"],))
        c.execute("DELETE FROM user_interests WHERE user_id=?", (user["id"],))
        c.execute("DELETE FROM usage_counters WHERE user_id=?", (user["id"],))
        c.execute("UPDATE answer_audit SET user_id=NULL WHERE user_id=?", (user["id"],))
        c.execute("UPDATE audit_log SET actor_id=NULL WHERE actor_id=?", (user["id"],))
        c.execute("UPDATE document_versions SET submitted_by=NULL WHERE submitted_by=?", (user["id"],))
        c.execute("UPDATE document_versions SET reviewed_by=NULL WHERE reviewed_by=?", (user["id"],))
        c.execute("UPDATE analyses SET lawyer_approved_by=NULL WHERE lawyer_approved_by=?", (user["id"],))
        c.execute("DELETE FROM users WHERE id=?", (user["id"],))
    return {"ok": True, "message": "تم حذف حسابك وبياناتك."}
