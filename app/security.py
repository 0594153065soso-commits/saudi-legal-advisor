"""المصادقة والأدوار والصلاحيات وتحديد معدل الطلبات والتشفير."""
import base64
import hashlib
import hmac
import logging
import os
import sqlite3
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request

from .config import settings
from .db import q1, tx

log = logging.getLogger("sla")

ROLES = ["individual", "pro", "lawyer", "company", "content_manager", "reviewer", "admin"]

ROLE_LABELS = {
    "visitor": "زائر", "individual": "مستخدم فرد", "pro": "مشترك احترافي", "lawyer": "محامٍ / مستشار",
    "company": "شركة", "content_manager": "مدير محتوى قانوني", "reviewer": "مراجع قانوني", "admin": "مدير النظام",
}

# مبدأ أقل صلاحية: كل دور يحصل على ما يحتاجه فقط
PERMISSIONS: dict[str, set[str]] = {
    "visitor": {"library.read"},
    "individual": {"library.read", "case.own", "report.own", "file.upload"},
    "pro": {"library.read", "case.own", "report.own", "file.upload", "compare.use"},
    "lawyer": {"library.read", "case.own", "report.own", "file.upload", "compare.use", "analysis.annotate"},
    "company": {"library.read", "case.own", "report.own", "file.upload", "compare.use", "org.library"},
    "content_manager": {"library.read", "content.edit", "sources.manage", "judgments.manage"},
    "reviewer": {"library.read", "content.edit", "content.approve", "judgments.manage", "citations.review", "explanations.review"},
    "admin": {"library.read", "content.edit", "content.approve", "sources.manage", "judgments.manage",
              "citations.review", "explanations.review", "users.manage", "plans.manage", "audit.read"},
}


def has_perm(role: str, perm: str) -> bool:
    return perm in PERMISSIONS.get(role, set())


def user_perms(user: dict) -> set[str]:
    """صلاحيات الدور وما تضيفه الباقة."""
    perms = PERMISSIONS.get(user["role"], set())
    if "case.own" in perms and "compare.use" not in perms:
        plan = q1("SELECT can_compare FROM plans WHERE code=?", (user["plan_code"],))
        if settings.personal_use or (plan and plan["can_compare"]):
            return perms | {"compare.use"}
    return perms


# ---------- كلمات المرور (scrypt) ----------
def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, s, h = stored.split("$")
        dk = hashlib.scrypt(pw.encode(), salt=base64.b64decode(s), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk, base64.b64decode(h))
    except Exception:
        return False


def validate_password_strength(pw: str) -> str | None:
    if len(pw) < 10:
        return "كلمة المرور يجب ألا تقل عن 10 أحرف"
    if pw.isdigit() or pw.isalpha():
        return "استخدم مزيجاً من الحروف والأرقام"
    return None


# ---------- التحقق بخطوتين TOTP (RFC 6238) دون مكتبات خارجية ----------
STAFF_ROLES = {"content_manager", "reviewer", "admin"}
END_USER_PERMS = {"library.read", "case.own", "report.own", "file.upload", "compare.use", "analysis.annotate", "org.library"}


def totp_new_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def totp_code(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, step.to_bytes(8, "big"), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    return f"{(int.from_bytes(digest[off:off + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def totp_verify(secret: str, code: str, last_step: int | None, now: float | None = None) -> int | None:
    """يعيد الخطوة الزمنية المطابقة (بسماحية ±30 ثانية) أو None. يرفض إعادة استخدام خطوة سبق استخدامها."""
    code = (code or "").strip().replace(" ", "")
    if not (len(code) == 6 and code.isdigit()):
        return None
    cur = int((now if now is not None else time.time()) // 30)
    for st in (cur - 1, cur, cur + 1):
        if last_step is not None and st <= last_step:
            continue
        if hmac.compare_digest(totp_code(secret, st), code):
            return st
    return None


# ---------- الرموز JWT ----------
def make_token(user_id: int, role: str, mfa: bool = False) -> str:
    now = datetime.now(timezone.utc)
    version = q1("SELECT token_version FROM users WHERE id=?", (user_id,))["token_version"]
    payload = {"sub": str(user_id), "role": role, "mfa": bool(mfa), "tv": version, "iat": now, "exp": now + timedelta(hours=12)}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def _decode(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])


def optional_user(request: Request) -> dict | None:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        data = _decode(auth[7:])
    except jwt.PyJWTError:
        raise HTTPException(401, "انتهت الجلسة أو الرمز غير صالح. سجّل الدخول مرة أخرى.")
    row = q1("SELECT id, email, display_name, role, org_id, plan_code, is_active, mfa_enabled, token_version, must_change_password FROM users WHERE id=?", (int(data["sub"]),))
    if not row or not row["is_active"]:
        raise HTTPException(401, "الحساب غير موجود أو معطّل")
    if data.get("tv", 0) != row["token_version"]:
        raise HTTPException(401, "انتهت هذه الجلسة. سجّل الدخول مرة أخرى.")
    if row["must_change_password"] and request.url.path not in ("/api/me", "/api/me/password"):
        raise HTTPException(403, "كلمة مرورك مؤقتة. غيّرها من صفحة الإعدادات أولاً.")
    u = dict(row)
    u["_mfa_session"] = bool(data.get("mfa"))
    return u


def current_user(user: dict | None = Depends(optional_user)) -> dict:
    if not user:
        raise HTTPException(401, "يلزم تسجيل الدخول")
    return user


def require(perm: str):
    def dep(user: dict = Depends(current_user)) -> dict:
        if perm not in user_perms(user):
            raise HTTPException(403, "ليست لديك صلاحية لهذا الإجراء")
        if settings.require_mfa_for_staff and perm not in END_USER_PERMS and user["role"] in STAFF_ROLES and not (user.get("_mfa_session") and user.get("mfa_enabled")):
            raise HTTPException(403, "فعّل التحقق بخطوتين وسجّل الدخول به قبل استخدام صلاحيات الإدارة (الإعدادات ← التحقق بخطوتين)")
        return user
    return dep


def audit(actor_id: int | None, action: str, target: str, details: str = ""):
    with tx() as c:
        c.execute("INSERT INTO audit_log(actor_id, action, target, details) VALUES (?,?,?,?)", (actor_id, action, target, details[:500]))


_background = ThreadPoolExecutor(1, thread_name_prefix="audit")


def _write_audit(action: str, target: str, details: str) -> None:
    try:
        conn = sqlite3.connect(settings.db_path, timeout=2)  # اتصال مستقل: لا ينتظر قفل التطبيق ولا يحجزه
        try:
            with conn:
                conn.execute("INSERT INTO audit_log(action, target, details) VALUES (?,?,?)", (action, target, details[:500]))
        finally:
            conn.close()
    except sqlite3.Error:
        log.error("تعذر تسجيل الخطأ في سجل التنبيهات")


def audit_in_background(action: str, target: str, details: str = "") -> None:
    _background.submit(_write_audit, action, target, details)


def flush_background_audit() -> None:
    """ينتظر ما أُرسل قبله."""
    _background.submit(lambda: None).result()


# ---------- قفل محاولات الدخول ----------
MAX_LOGIN_FAILURES = 10
LOGIN_LOCK_SECONDS = 15 * 60


def _email_key(email: str) -> str:
    return hmac.new(settings.jwt_secret.encode(), email.encode(), hashlib.sha256).hexdigest()


def check_login_allowed(email: str) -> None:
    row = q1("SELECT failures, last_at FROM login_failures WHERE email_hash=?", (_email_key(email),))
    if row and row["failures"] >= MAX_LOGIN_FAILURES and time.time() - row["last_at"] < LOGIN_LOCK_SECONDS:
        raise HTTPException(429, "محاولات دخول كثيرة غير صحيحة. حاول بعد 15 دقيقة.")


def record_login_failure(email: str) -> None:
    now = int(time.time())
    with tx() as c:
        c.execute("DELETE FROM login_failures WHERE last_at < ?", (now - LOGIN_LOCK_SECONDS,))
        c.execute("INSERT INTO login_failures(email_hash, failures, last_at) VALUES (?,1,?) "
                  "ON CONFLICT(email_hash) DO UPDATE SET failures=failures+1, last_at=excluded.last_at", (_email_key(email), now))
        locked = c.execute("SELECT failures FROM login_failures WHERE email_hash=?", (_email_key(email),)).fetchone()[0] == MAX_LOGIN_FAILURES
    if locked:
        audit(None, "auth.locked", f"login:{_email_key(email)[:12]}")  # بصمة لا بريد


def clear_login_failures(email: str) -> None:
    with tx() as c:
        c.execute("DELETE FROM login_failures WHERE email_hash=?", (_email_key(email),))


# ---------- تحديد المعدل (في الذاكرة؛ استبدله بـ Redis عند تعدد الخوادم) ----------
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_swept = 0.0


def _db_hit(key: str, now: float) -> int:
    """عداد نافذة دقيقة مشترك بين العمليات (SQLite). يعيد عدد الطلبات في النافذة الحالية بعد احتساب هذا الطلب."""
    window = int(now // 60)
    with tx() as c:
        c.execute("INSERT INTO rate_limit_hits(key, window_start, hits) VALUES (?,?,1) "
                  "ON CONFLICT(key, window_start) DO UPDATE SET hits=hits+1", (key, window))
        n = c.execute("SELECT hits FROM rate_limit_hits WHERE key=? AND window_start=?", (key, window)).fetchone()[0]
        if window % 10 == 0:
            c.execute("DELETE FROM rate_limit_hits WHERE window_start < ?", (window - 2,))
    return n


def rate_limit(request: Request):
    parts = request.url.path.strip("/").split("/")
    group = parts[1] if len(parts) > 1 else parts[0]
    key = (request.client.host if request.client else "x") + ":" + group
    now = time.time()
    if settings.rate_limit_backend == "db":
        if _db_hit(key, now) > settings.rate_limit_per_minute:
            raise HTTPException(429, "طلبات كثيرة خلال وقت قصير. حاول بعد دقيقة.")
        return
    global _swept
    with _hits_lock:
        if len(_hits) > 2000 and now - _swept > 60:  # عناوين لم تعد نشطة
            _swept = now
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
                del _hits[k]
        dq = _hits[key]
        while dq and now - dq[0] > 60:
            dq.popleft()
        if len(dq) >= settings.rate_limit_per_minute:
            raise HTTPException(429, "طلبات كثيرة خلال وقت قصير. حاول بعد دقيقة.")
        dq.append(now)


def reset_rate_limits():
    _hits.clear()
    try:
        with tx() as c:
            c.execute("DELETE FROM rate_limit_hits")
    except Exception:  # noqa: BLE001 — قبل تطبيق الترحيل
        pass


# ---------- تشفير الملفات أثناء التخزين ----------
def fernet() -> Fernet:
    return Fernet(settings.file_encryption_key.encode())


def encrypt(data: bytes) -> bytes:
    return fernet().encrypt(data)


def decrypt(data: bytes) -> bytes:
    return fernet().decrypt(data)
