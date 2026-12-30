"""واجهة دليل الخدمات والإجراءات. الاستشارة العامة لا تُحفظ، وإجابات القضية تُحفظ منفصلة عن أسئلة التحليل القانوني."""
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, Field

from .. import arabic, services_guide, services_route
from ..db import q1, tx
from ..security import audit, current_user, rate_limit, require
from .common import own_case

router = APIRouter(prefix="/api", tags=["دليل الخدمات والإجراءات"], dependencies=[Depends(rate_limit)])


@router.get("/services")
def services():
    return services_guide.listing()


@router.get("/services/undocumented")
def undocumented():
    """ما لم نوثقه، مع جهته الرسمية. لا خطوات فيه."""
    return services_route.undocumented()


@router.get("/services/{code}")
def service(code: str):
    s = services_guide.detail(code)
    if not s:
        raise HTTPException(404, "الخدمة غير موجودة في الدليل")
    return s


def _topic(v: str) -> str:
    if v not in services_route.TOPICS:
        raise ValueError("موضوع غير معروف")
    return v


Topic = Annotated[str, AfterValidator(_topic)]


class AskIn(BaseModel):
    text: str = Field(default="", max_length=8000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=30)
    topic: Topic | None = None


@router.post("/services/ask")
def ask(body: AskIn):
    return services_route.ask(body.text, body.answers, body.topic)


class ProcedureIn(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict, max_length=30)
    topic: Topic = "money_claim"


@router.get("/cases/{case_id}/procedure")
def case_procedure(case_id: int, user=Depends(current_user)):
    case = own_case(case_id, user)
    row = q1("SELECT answers_json, topic FROM case_procedures WHERE case_id=?", (case_id,))
    answers = json.loads(row["answers_json"]) if row else {}
    return services_route.ask(case["description"], answers, row["topic"] if answers else None)


@router.put("/cases/{case_id}/procedure")
def save_procedure(case_id: int, body: ProcedureIn, user=Depends(current_user)):
    case = own_case(case_id, user)
    answers = services_route.known(body.answers)  # يُحفظ ما خرج من المسار أيضاً، ليعود إن رجع إليه
    if answers != body.answers:
        raise HTTPException(400, "إجابة غير معروفة")
    with tx() as c:
        c.execute("""INSERT INTO case_procedures(case_id, answers_json, topic) VALUES (?,?,?)
                     ON CONFLICT(case_id) DO UPDATE SET answers_json=excluded.answers_json, topic=excluded.topic, updated_at=datetime('now')""",
                  (case_id, json.dumps(answers), body.topic))
    return services_route.ask(case["description"], answers, body.topic)  # من يجيب اختار الموضوع ولو لم يفهمه النص


@router.get("/admin/services/{code}", dependencies=[Depends(require("sources.manage"))])
def service_for_staff(code: str):
    """الخدمة كاملة ولو سُجل تغيّرها، ليقارنها الموظف بالصفحة الرسمية."""
    s = services_guide.detail(code, staff=True)
    if not s:
        raise HTTPException(404, "الخدمة غير موجودة في الدليل")
    return s


class CheckIn(BaseModel):
    status: Literal["verified", "changed", "unreachable"]
    note: str = Field(min_length=3, max_length=300)


@router.post("/admin/services/{code}/check")
def check(code: str, body: CheckIn, user=Depends(require("sources.manage"))):
    """يسجل نتيجة مراجعة الخدمة على مصدرها اليوم. لا يعدل خطواتها."""
    if not q1("SELECT 1 FROM services WHERE code=?", (code,)):
        raise HTTPException(404, "الخدمة غير موجودة في الدليل")
    note = arabic.mask_pii(body.note)
    out = services_guide.record_check(code, body.status, note, user["id"])
    audit(user["id"], "service.check", f"service:{code}", f"{body.status}: {note}")
    return out
