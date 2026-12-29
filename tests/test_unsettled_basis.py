"""وثيقة غير محسومة النفاذ لا تكون وحدها سنداً لحكم نظامي نافذ (قرار المالك 2026-12-29، البند 4)."""
from app import analysis, library
from app.db import q, rows, tx
from tests.conftest import analyze as analyze_case, new_case

FACTS = {"missing": [], "conflicts": []}


def cit(mode="auto_official", status="in_force", demo=False):
    return {"approval_mode": mode, "legal_status": status, "is_demo": demo}


def pos(*cits):
    return {"user_rights": [{"text": "للعامل أجره", "citations": list(cits)}], "user_obligations": [{"text": "على العامل العمل", "citations": list(cits)}]}


def test_unsettled_document_alone_does_not_support_the_position():
    for mode in ("auto_gazette", "auto_consolidated", "auto_ocr"):
        assert analysis._assess(FACTS, pos(cit(mode, "unverified")), []) == "unsettled_law"
    assert analysis._assess(FACTS, pos(cit("human", "unverified")), []) == "unsettled_law"


def test_settled_source_beside_it_is_enough():
    assert analysis._assess(FACTS, pos(cit("auto_gazette", "unverified"), cit()), []) == "supported"
    assert analysis._assess(FACTS, pos(cit()), []) == "supported"


def test_points_from_an_unsettled_text_are_not_called_statute():
    good, bad = analysis._strengths_weaknesses(pos(cit("auto_gazette", "unverified")), FACTS, [])
    for x in good + bad:
        assert x["basis"] == "نص غير محسوم النفاذ" and "لا يكفي وحده" in x["text"]
    good, _ = analysis._strengths_weaknesses(pos(cit()), FACTS, [])
    assert good[0]["basis"] == "نص نظامي"


def test_whole_analysis_on_unsettled_documents_says_so(client, user):
    """مسار كامل: وثائق المجال نفسها، مرة محسومة ومرة غير محسومة."""
    h, _ = user
    before = rows(q("SELECT id, approval_mode, legal_status, is_demo FROM documents"))
    text = "فصلني صاحب العمل من عملي ولم يدفع أجري ومكافأة نهاية الخدمة"

    def analyze(mode, status):
        with tx() as c:
            c.execute("UPDATE documents SET approval_mode=?, legal_status=?, is_demo=0", (mode, status))
        library._INDEX.invalidate()
        cid = new_case(client, h, text, "labor", {"role": "worker"})
        return analyze_case(client, h, cid)

    try:
        res = analyze("auto_consolidated", "unverified")
        assert res["status"] == "answered" and res["parties"]["user_rights"], "الوثيقة تبقى ظاهرة مع التنبيه"
        assert res["sole_unsettled_basis"] and res["assessment"]["code"] == "unsettled_law"
        assert "غير محسومة" in res["unverified_status_notice"] and "لا نثبت بها وحدها" in res["summary"]
        assert all("لا يثبت وحده" in r["support_ar"] for r in res["parties"]["user_rights"])
        res = analyze("auto_official", "in_force")
        assert "sole_unsettled_basis" not in res and res["assessment"]["code"] != "unsettled_law"
    finally:
        with tx() as c:
            for d in before:
                c.execute("UPDATE documents SET approval_mode=?, legal_status=?, is_demo=? WHERE id=?", (d["approval_mode"], d["legal_status"], d["is_demo"], d["id"]))
        library._INDEX.invalidate()
