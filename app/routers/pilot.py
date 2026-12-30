"""التجربة المحدودة: مستخدم يقيّم نتيجة ويرسل سؤاله معها بعد أن يراه مخفى البيانات. لا يُحفظ من صاحب التقييم شيء."""
import csv
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

from .. import __version__, library
from ..arabic import mask_pii
from ..config import settings
from ..db import q, q1, rows, tx
from ..security import current_user, rate_limit, require

router = APIRouter(prefix="/api", tags=["التجربة المحدودة"], dependencies=[Depends(rate_limit)])
FIELDS = ("day", "kind", "rating", "reason", "question", "note", "shown", "app_version")


def pilot_on() -> None:
    if not settings.pilot_mode:
        raise HTTPException(404, "التجربة المحدودة غير مفعّلة")


class PreviewIn(BaseModel):
    text: str = Field(max_length=5000)


class FeedbackIn(BaseModel):
    kind: Literal["search", "analysis"]
    question: str = Field(min_length=1, max_length=5000)
    rating: Literal["yes", "partly", "no"]
    reason: Literal["wrong_law", "wrong_article", "outdated", "unclear", "no_result", "other"] | None = None
    note: str = Field(default="", max_length=1000)
    article_ids: list[int] = Field(default=[], max_length=10)

    @field_validator("question")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("السؤال فارغ")
        return v.strip()


@router.post("/feedback/preview", dependencies=[Depends(pilot_on)])
def preview(body: PreviewIn, user=Depends(current_user)):
    return {"text": mask_pii(body.text)}


@router.post("/feedback", dependencies=[Depends(pilot_on)])
def send(body: FeedbackIn, user=Depends(current_user)):
    """لا يُكتب في سجل العمليات: قيد باسم المستخدم في اللحظة نفسها يكشف صاحب التقييم."""
    shown = []
    for aid in body.article_ids:  # وثائق المكتبة العامة وحدها، فلا يُذكر اسم وثيقة خاصة بمنشأة
        a = q1("""SELECT d.title, a.label FROM articles a JOIN document_versions v ON v.id=a.version_id JOIN documents d ON d.id=v.document_id
                  WHERE a.id=? AND d.org_id IS NULL""", (aid,))
        if a:
            shown.append(f"{a['title']}، {a['label']}")
    with tx() as c:
        c.execute(f"INSERT INTO pilot_feedback({', '.join(FIELDS)}) VALUES (?,?,?,?,?,?,?,?)",
                  (library.now_iso()[:10], body.kind, body.rating, body.reason, mask_pii(body.question), mask_pii(body.note.strip()),
                   json.dumps(shown, ensure_ascii=False), __version__))
    return {"ok": True, "message": "شكراً لك. حُفظ تقييمك بلا اسمك ولا بريدك."}


@router.get("/admin/pilot")
def listing(user=Depends(require("users.manage"))):
    items = rows(q("SELECT * FROM pilot_feedback ORDER BY id DESC LIMIT 500"))
    return {"on": settings.pilot_mode, "items": [{**r, "shown": json.loads(r["shown"])} for r in items],
            "counts": {r["rating"]: r["n"] for r in q("SELECT rating, COUNT(*) n FROM pilot_feedback GROUP BY rating")}}


def _cell(v) -> str:
    v = str(v or "")
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v  # كي لا ينفذه برنامج الجداول معادلة


@router.get("/admin/pilot.csv")
def export(user=Depends(require("users.manage"))):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(FIELDS)
    for r in q("SELECT * FROM pilot_feedback ORDER BY id"):
        w.writerow([_cell("، ".join(json.loads(r[f])) if f == "shown" else r[f]) for f in FIELDS])
    return Response(out.getvalue().encode("utf-8-sig"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="pilot-feedback.csv"'})


@router.delete("/admin/pilot/{fid}")
def delete(fid: int, user=Depends(require("users.manage"))):
    with tx() as c:
        if not c.execute("DELETE FROM pilot_feedback WHERE id=?", (fid,)).rowcount:
            raise HTTPException(404, "غير موجود")
    return {"ok": True}
