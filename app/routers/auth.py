import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import files as filesvc
from ..db import q, q1, rows, tx
from ..config import settings
from ..security import (ROLE_LABELS, STAFF_ROLES, audit, current_user, decrypt, encrypt, hash_password, make_token, rate_limit,
                        totp_new_secret, totp_verify, validate_password_strength, verify_password)

router = APIRouter(prefix="/api", tags=["الحساب"], dependencies=[Depends(rate_limit)])


class RegisterIn(BaseModel):
    email: str = Field(min_length=5, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=2, max_length=80)
    accept_terms: bool


class LoginIn(BaseModel):
    email: str
    password: str
    mfa_code: str | None = Field(default=None, max_length=20)   # رمز TOTP من 6 أرقام أو رمز استرداد


def _public_user(u: dict) -> dict:
    return {"id": u["id"], "email": u["email"], "display_name": u["display_name"], "role": u["role"], "mfa_enabled": bool(u.get("mfa_enabled")),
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


# ------------------------------------------------------------------ رموز استرداد التحقق بخطوتين (D10)
RECOVERY_CODES_COUNT = 10


def _rc_hash(code: str) -> str:
    import hashlib
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def _new_recovery_codes(user_id: int) -> list[str]:
    """يولد رموزاً جديدة ويُبطل السابقة. الرموز تُعرض مرة واحدة ولا تُخزن إلا مجزأة (80 بت عشوائية لكل رمز)."""
    import secrets
    codes = []
    for _ in range(RECOVERY_CODES_COUNT):
        raw = secrets.token_hex(5)
        codes.append(f"{raw[:5]}-{raw[5:]}")
    with tx() as c:
        c.execute("DELETE FROM mfa_recovery_codes WHERE user_id=?", (user_id,))
        c.executemany("INSERT INTO mfa_recovery_codes(user_id, code_hash) VALUES (?,?)", [(user_id, _rc_hash(x)) for x in codes])
    return codes


def _use_recovery_code(user_id: int, code: str) -> bool:
    h = _rc_hash(code)
    with tx() as c:
        cur = c.execute("UPDATE mfa_recovery_codes SET used_at=datetime('now') WHERE user_id=? AND code_hash=? AND used_at IS NULL", (user_id, h))
        return cur.rowcount == 1


def _is_recovery_format(code: str) -> bool:
    return not code.strip().isdigit()


@router.post("/auth/login")
def login(body: LoginIn):
    u = q1("SELECT * FROM users WHERE email=?", (body.email.strip().lower(),))
    if not u or not u["is_active"] or not verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "البريد أو كلمة المرور غير صحيحة")
    mfa_ok = False
    if u["mfa_enabled"]:
        if not body.mfa_code:
            return {"mfa_required": True, "message": "أدخل رمز التحقق المكوّن من 6 أرقام من تطبيق المصادقة."}
        if _is_recovery_format(body.mfa_code):
            if not _use_recovery_code(u["id"], body.mfa_code):
                audit(u["id"], "auth.mfa_failed", f"user:{u['id']}", "recovery")
                raise HTTPException(401, "رمز الاسترداد غير صحيح أو مستخدم سابقاً")
            audit(u["id"], "auth.mfa_recovery_used", f"user:{u['id']}")
        else:
            step = totp_verify(decrypt(u["mfa_secret_enc"].encode()).decode(), body.mfa_code, u["mfa_last_step"])
            if step is None:
                audit(u["id"], "auth.mfa_failed", f"user:{u['id']}")
                raise HTTPException(401, "رمز التحقق غير صحيح أو مستخدم سابقاً")
            with tx() as c:
                c.execute("UPDATE users SET mfa_last_step=? WHERE id=?", (step, u["id"]))
        mfa_ok = True
    out = {"token": make_token(u["id"], u["role"], mfa=mfa_ok), "user": _public_user(dict(u))}
    if u["role"] in STAFF_ROLES and not u["mfa_enabled"]:
        out["mfa_setup_required"] = settings.require_mfa_for_staff
    return out


class MfaCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=10)


class MfaDisableIn(BaseModel):
    password: str
    code: str = Field(min_length=6, max_length=10)


@router.post("/me/mfa/setup")
def mfa_setup(user=Depends(current_user)):
    """يولد سراً جديداً (غير مفعل بعد). يُعرض مرة واحدة لإضافته في تطبيق المصادقة."""
    u = q1("SELECT mfa_enabled FROM users WHERE id=?", (user["id"],))
    if u["mfa_enabled"]:
        raise HTTPException(400, "التحقق بخطوتين مفعل مسبقاً؛ عطّله أولاً لإعادة الإعداد")
    secret = totp_new_secret()
    with tx() as c:
        c.execute("UPDATE users SET mfa_secret_enc=?, mfa_last_step=NULL WHERE id=?", (encrypt(secret.encode()).decode(), user["id"]))
    from urllib.parse import quote
    uri = f"otpauth://totp/{quote('المستشار القانوني')}:{quote(user['email'])}?secret={secret}&issuer={quote('SaudiLegalAdvisor')}&digits=6&period=30"
    return {"secret": secret, "otpauth_uri": uri, "message": "أضف السر في تطبيق المصادقة ثم أدخل الرمز لتأكيد التفعيل."}


@router.post("/me/mfa/enable")
def mfa_enable(body: MfaCodeIn, user=Depends(current_user)):
    u = q1("SELECT mfa_secret_enc, mfa_enabled, mfa_last_step FROM users WHERE id=?", (user["id"],))
    if u["mfa_enabled"] or not u["mfa_secret_enc"]:
        raise HTTPException(400, "ابدأ الإعداد أولاً")
    step = totp_verify(decrypt(u["mfa_secret_enc"].encode()).decode(), body.code, u["mfa_last_step"])
    if step is None:
        raise HTTPException(400, "الرمز غير صحيح")
    with tx() as c:
        c.execute("UPDATE users SET mfa_enabled=1, mfa_enabled_at=datetime('now'), mfa_last_step=? WHERE id=?", (step, user["id"]))
    audit(user["id"], "auth.mfa_enabled", f"user:{user['id']}")
    codes = _new_recovery_codes(user["id"])
    return {"ok": True, "token": make_token(user["id"], user["role"], mfa=True), "recovery_codes": codes,
            "message": "فُعّل التحقق بخطوتين. احفظ رموز الاسترداد في مكان آمن؛ لن تُعرض مرة أخرى، وكل رمز يُستخدم مرة واحدة."}


@router.post("/me/mfa/recovery-codes")
def mfa_regenerate_codes(body: MfaDisableIn, user=Depends(current_user)):
    """إعادة توليد رموز الاسترداد (تُبطل السابقة). تتطلب كلمة المرور ورمز التطبيق الحالي."""
    u = q1("SELECT password_hash, mfa_secret_enc, mfa_enabled, mfa_last_step FROM users WHERE id=?", (user["id"],))
    if not u["mfa_enabled"]:
        raise HTTPException(400, "التحقق بخطوتين غير مفعل")
    step = totp_verify(decrypt(u["mfa_secret_enc"].encode()).decode(), body.code, u["mfa_last_step"]) if verify_password(body.password, u["password_hash"]) else None
    if step is None:
        raise HTTPException(401, "كلمة المرور أو الرمز غير صحيح")
    with tx() as c:
        c.execute("UPDATE users SET mfa_last_step=? WHERE id=?", (step, user["id"]))
    audit(user["id"], "auth.mfa_recovery_regenerated", f"user:{user['id']}")
    return {"recovery_codes": _new_recovery_codes(user["id"])}


@router.post("/me/mfa/disable")
def mfa_disable(body: MfaDisableIn, user=Depends(current_user)):
    u = q1("SELECT password_hash, mfa_secret_enc, mfa_enabled, mfa_last_step FROM users WHERE id=?", (user["id"],))
    if not u["mfa_enabled"]:
        raise HTTPException(400, "التحقق بخطوتين غير مفعل")
    if not verify_password(body.password, u["password_hash"]) or totp_verify(decrypt(u["mfa_secret_enc"].encode()).decode(), body.code, u["mfa_last_step"]) is None:
        raise HTTPException(401, "كلمة المرور أو الرمز غير صحيح")
    with tx() as c:
        c.execute("UPDATE users SET mfa_enabled=0, mfa_secret_enc=NULL, mfa_enabled_at=NULL, mfa_last_step=NULL WHERE id=?", (user["id"],))
        c.execute("DELETE FROM mfa_recovery_codes WHERE user_id=?", (user["id"],))
    audit(user["id"], "auth.mfa_disabled", f"user:{user['id']}")
    return {"ok": True, "token": make_token(user["id"], user["role"], mfa=False)}


@router.get("/me")
def me(user=Depends(current_user)):
    plan = q1("SELECT * FROM plans WHERE code=?", (user["plan_code"],))
    from .common import period
    usage = {r["kind"]: r["count"] for r in q("SELECT kind, count FROM usage_counters WHERE user_id=? AND period=?", (user["id"], period()))}
    interests = [r["domain_code"] for r in q("SELECT domain_code FROM user_interests WHERE user_id=?", (user["id"],))]
    from ..security import PERMISSIONS
    return {"user": _public_user(user), "plan": dict(plan) if plan else None, "usage": usage, "interests": interests,
            "permissions": sorted(PERMISSIONS.get(user["role"], set())),
            "mfa_recovery_codes_left": q1("SELECT COUNT(*) n FROM mfa_recovery_codes WHERE user_id=? AND used_at IS NULL", (user["id"],))["n"]}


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
