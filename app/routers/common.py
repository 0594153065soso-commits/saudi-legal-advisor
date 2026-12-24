from datetime import datetime, timezone

from fastapi import HTTPException

from ..config import settings
from ..db import q1, tx


def period() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def check_and_count(user: dict, kind: str):
    """يطبق حدود الباقة الشهرية (قابلة للتعديل من لوحة الإدارة)."""
    if settings.personal_use or user["role"] in ("admin", "reviewer", "content_manager"):
        return
    plan = q1("SELECT * FROM plans WHERE code=?", (user["plan_code"],))
    limit = plan[f"monthly_{kind}"] if plan else 0
    row = q1("SELECT count FROM usage_counters WHERE user_id=? AND period=? AND kind=?", (user["id"], period(), kind))
    used = row["count"] if row else 0
    if limit is not None and used >= limit:
        raise HTTPException(402, f"بلغت الحد الشهري لباقتك ({limit}). يمكنك الترقية من صفحة الاشتراكات.")
    with tx() as c:
        c.execute("INSERT INTO usage_counters(user_id, period, kind, count) VALUES (?,?,?,1) ON CONFLICT(user_id, period, kind) DO UPDATE SET count=count+1",
                  (user["id"], period(), kind))


def own_case(case_id: int, user: dict) -> dict:
    """عزل البيانات: لا يصل المستخدم إلا لقضاياه. نعيد 404 (لا 403) كي لا نكشف وجود القضية."""
    c = q1("SELECT * FROM cases WHERE id=? AND owner_id=?", (case_id, user["id"]))
    if not c:
        raise HTTPException(404, "القضية غير موجودة")
    return dict(c)
