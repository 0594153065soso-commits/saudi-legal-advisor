"""اختبارات تقرير المراجعة الثالث: صفة المستخدم في النزاع، إسناد الحقوق لكل طرف، وعدم الاكتفاء بالتشابه اللفظي."""
import pytest

from app import analysis
from app.knowledge import detect_stated_role
from app.llm import attributions, clauses

from .conftest import analyze, new_case

LABOR = "الشركة فصلتني بدون إشعار قبل شهرين وما صرفوا راتبي الأخير ولا مكافأة نهاية الخدمة، اشتغلت عندهم 4 سنوات"
RENT = "عندي خلاف على عقد الإيجار، الطرف الثاني ما التزم بالسداد والعقد موثق في الرياض"


# ---------------------------------------------------------------- 1. صفة المستخدم
def test_role_is_asked_first_with_options(client, user):
    h, _ = user
    r = client.post("/api/cases", json={"description": LABOR}, headers=h).json()
    nq = r["next_question"]
    assert nq["key"] == "role"
    codes = {o["code"] for o in nq["options"]}
    assert {"worker", "employer", "unknown"} <= codes
    assert r["case"]["user_role"] is None, "لا تُفترض الصفة من صيغة الكلام"


def test_role_not_assumed_when_skipped(client, user):
    """«فصلتني» توحي بأنه عامل، لكن لا نفترض: بلا صفة لا ننسب حقوقاً للمستخدم."""
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR))
    p = res["parties"]
    assert p["role_known"] is False and p["role"] is None
    assert p["user_rights"] == [] and p["user_obligations"] == [] and p["other_rights"] == []
    assert p["role_notice"]
    assert res["assessment"]["code"] == "role_unknown"
    assert not any(s["basis"] == "نص نظامي" for s in res["strengths"] + res["weaknesses"])
    # حقوق كل طرف تُعرض محايدة باسم الطرف
    labels = {g["label"] for g in p["groups"]}
    assert labels == {"العامل / الموظف", "صاحب العمل"}
    assert all(g["is_user"] is None for g in p["groups"])
    assert any(g["rights"] or g["obligations"] for g in p["groups"])
    assert any("صفتك" in u for u in res["unknowns"])


def test_same_facts_opposite_roles_swap_positions(client, user):
    """القضية نفسها بصفتين مختلفتين: حقوق العامل تظهر حقوقاً للمستخدم إن كان عاملاً، وللطرف الآخر إن كان صاحب العمل."""
    h, _ = user
    as_worker = analyze(client, h, new_case(client, h, LABOR, answers={"role": "worker"}))["parties"]
    as_employer = analyze(client, h, new_case(client, h, LABOR, answers={"role": "employer"}))["parties"]
    assert as_worker["user_label"] == "العامل / الموظف" and as_employer["user_label"] == "صاحب العمل"
    w_user = {c["text"] for c in as_worker["user_rights"]}
    e_other = {c["text"] for c in as_employer["other_rights"]}
    assert w_user and w_user == e_other
    assert {c["text"] for c in as_worker["other_obligations"]} == {c["text"] for c in as_employer["user_obligations"]}
    assert all(c["party"] == "worker" for c in as_worker["user_rights"])
    assert all(c["party"] == "employer" for c in as_employer["user_rights"])


def test_real_estate_landlord_gets_landlord_rights(client, user):
    h, _ = user
    res = analyze(client, h, new_case(client, h, RENT, domain="real_estate", answers={"role": "landlord"}))
    p = res["parties"]
    assert p["user_label"] == "المؤجر (المالك)" and p["other_label"] == "المستأجر"
    assert all("للمؤجر" in c["text"] or "المؤجر" in c["text"] for c in p["user_rights"])
    assert not any("للمستأجر" in c["text"] for c in p["user_rights"])


def test_explicit_first_person_role_detected_and_changeable(client, user):
    h, _ = user
    r = client.post("/api/cases", json={"description": "أنا المؤجر والمستأجر متأخر عن دفع الأجرة ثلاثة أشهر في الرياض", "domain": "real_estate"}, headers=h).json()
    cid = r["case"]["id"]
    assert r["case"]["user_role"] == "landlord" and r["case"]["user_role_source"] == "stated"
    assert r["next_question"]["key"] != "role"
    ch = client.post(f"/api/cases/{cid}/role", json={"role": "tenant"}, headers=h)
    assert ch.status_code == 200 and ch.json()["user_role"] == "tenant"
    assert client.post(f"/api/cases/{cid}/role", json={"role": "worker"}, headers=h).status_code == 400
    assert client.get(f"/api/cases/{cid}", headers=h).json()["user_role_label"] == "المستأجر"


@pytest.mark.parametrize("text,domain,expected", [
    ("أنا عامل في شركة وفصلوني", "labor", "worker"),
    ("بصفتي صاحب العمل عندي عامل غائب", "labor", "employer"),
    ("انا مستأجر والمالك يبي يطلعني", "real_estate", "tenant"),
    ("الشركة فصلتني وما عطوني راتبي", "labor", None),          # إيحاء لا تصريح
    ("أنا عامل وأنا صاحب العمل في نفس الوقت", "labor", None),  # متعارض
])
def test_detect_stated_role(text, domain, expected):
    assert detect_stated_role(text, domain) == expected


def test_skip_all_sets_role_unknown_not_guess(client, user):
    h, _ = user
    cid = client.post("/api/cases", json={"description": LABOR}, headers=h).json()["case"]["id"]
    assert client.post(f"/api/cases/{cid}/skip-questions", headers=h).status_code == 200
    c = client.get(f"/api/cases/{cid}", headers=h).json()
    assert c["user_role"] == "unknown" and c["user_role_label"] is None
    assert c["next_question"] is None


def test_questions_are_neutral_about_role():
    from app.knowledge import DOMAIN_QUESTIONS
    for qd in DOMAIN_QUESTIONS["labor"] + DOMAIN_QUESTIONS["banking"]:
        assert "خدمتك" not in qd["q"] and "بينك وبين صاحب العمل" not in qd["q"] and "وقّعت" not in qd["q"]


# ---------------------------------------------------------------- 2. إسناد الحقوق والالتزامات
@pytest.mark.parametrize("text,domain,expected", [
    ("يلتزم صاحب العمل بدفع أجر العامل في موعده", "labor", [("employer", "obligation")]),   # العامل مذكور لكنه ليس الملتزم
    ("ويستحق العامل أجره كاملاً", "labor", [("worker", "right")]),
    ("لا يجوز لصاحب العمل إنهاء عقد العمل دون سبب مشروع", "labor", [("employer", "obligation")]),  # الحظر قيد لا حق
    ("للعامل الحق في إجازة سنوية", "labor", [("worker", "right")]),                       # الطرف قبل لفظ الحق
    ("إذا استقال العامل فعليه أن يشعر صاحب العمل كتابة", "labor", [("worker", "obligation")]),
    ("يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن الدفع", "real_estate", [("landlord", "right")]),
    ("ويحق له طلب فسخ العقد", "real_estate", []),                                          # ضمير بلا طرف صريح: لا إسناد
    ("يلتزم كل متعاقد بتنفيذ العقد", "commerce", []),
])
def test_attributions_explicit_only(text, domain, expected):
    assert attributions(text, domain) == expected


def test_clauses_split_so_each_has_one_party():
    s = "يلتزم صاحب العمل بدفع أجر العامل في موعده المتفق عليه، ويستحق العامل أجره كاملاً عن مدة عمله."
    parts = clauses(s)
    assert len(parts) == 2
    assert attributions(parts[0], "labor") == [("employer", "obligation")]
    assert attributions(parts[1], "labor") == [("worker", "right")]


def test_unattributed_clauses_are_listed_not_assigned(client, user):
    h, _ = user
    res = analyze(client, h, new_case(client, h, "استقلت من العمل وأبي مستحقاتي وأجري المتبقي حسب مدة الخدمة", answers={"role": "worker"}))
    p = res["parties"]
    all_claims = [c["text"] for k in ("user_rights", "user_obligations", "other_rights", "other_obligations") for c in p[k]]
    for u in p["unattributed"]:
        assert u["text"] not in all_claims
        assert u["citations"]


def test_provider_misattributing_party_is_rejected(client, user, monkeypatch):
    """مزود يقتبس نصاً صحيحاً حرفياً لكنه ينسب حق العامل إلى صاحب العمل: يُرفض."""
    class Misattributor:
        name = "misattributor"
        external = False

        def generate(self, bundle):
            p = next(x for x in bundle["passages"] if "يستحق العامل مكافأة نهاية الخدمة" in x["text"])
            quote = "يستحق العامل مكافأة نهاية الخدمة عند انتهاء علاقة العمل، وتحسب بحسب مدة الخدمة والأجر الأخير"
            return {"legal_texts": [{"article_id": p["id"], "quote": quote, "explanation": ""}],
                    "claims": [{"party": "employer", "kind": "right", "text": quote, "citations": [{"article_id": p["id"], "quote": quote}]},
                               {"party": "worker", "kind": "obligation", "text": quote, "citations": [{"article_id": p["id"], "quote": quote}]},
                               {"party": "worker", "kind": "right", "text": quote, "citations": [{"article_id": p["id"], "quote": quote}]}]}
    monkeypatch.setattr(analysis, "get_provider", lambda: Misattributor())
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR, answers={"role": "employer"}))
    p = res["parties"]
    assert p["user_rights"] == [] and p["other_obligations"] == []
    assert len(p["other_rights"]) == 1 and p["other_rights"][0]["party"] == "worker"
    assert sum(1 for r in res["rejected_citations"] if r["support"] == "party_mismatch") == 2


def test_legacy_positions_without_role_are_not_assigned(client, user, monkeypatch):
    class Legacy:
        name = "legacy"
        external = False

        def generate(self, bundle):
            p = next(x for x in bundle["passages"] if "يستحق العامل مكافأة" in x["text"])
            q = "يستحق العامل مكافأة نهاية الخدمة عند انتهاء علاقة العمل، وتحسب بحسب مدة الخدمة والأجر الأخير"
            return {"legal_texts": [{"article_id": p["id"], "quote": q, "explanation": ""}],
                    "positions": {"user_rights": [{"text": q, "citations": [{"article_id": p["id"], "quote": q}]}]}}
    monkeypatch.setattr(analysis, "get_provider", lambda: Legacy())
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR))
    assert res["parties"]["user_rights"] == []
    assert any(r["support"] == "role_unknown" for r in res["rejected_citations"])


# ---------------------------------------------------------------- 3. التشابه اللفظي لا يكفي
def test_similar_words_but_dropped_condition_rejected():
    quote = "يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره كتابة ومنحه مهلة للسداد"
    claim = "يحق للمؤجر طلب الإخلاء للمستأجر عن دفع الأجرة كتابة ومنحه مهلة للسداد"  # تغطية لفظية عالية مع إسقاط «إذا/بعد»
    level, reason = analysis.claim_support(claim, quote, "real_estate")
    assert level == "unsupported" and "شرط" in reason


def test_similar_words_but_swapped_party_rejected():
    quote = "يحق للمستأجر المطالبة بإصلاح العيوب التي تمنع الانتفاع بالعين"
    claim = "يحق للمؤجر المطالبة بإصلاح العيوب التي تمنع الانتفاع بالعين"   # كل الكلمات تقريباً متطابقة
    level, reason = analysis.claim_support(claim, quote, "real_estate")
    assert level == "unsupported" and "طرف" in reason


def test_similar_words_but_right_turned_into_obligation_rejected():
    quote = "يحق للعامل الحصول على إجازة سنوية مدفوعة الأجر"
    claim = "يلتزم العامل الحصول على إجازة سنوية مدفوعة الأجر"
    level, _ = analysis.claim_support(claim, quote, "labor")
    assert level == "unsupported"


def test_faithful_claim_still_supported():
    quote = "يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره كتابة"
    level, _ = analysis.claim_support(quote, quote, "real_estate")
    assert level == "supported"


def test_support_label_disclaims_legal_review(client, user):
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR, answers={"role": "worker"}))
    items = [c for g in res["parties"]["groups"] for c in g["rights"] + g["obligations"]]
    assert items and all("ليس رأياً قانونياً" in c["support_ar"] for c in items)
    assert all("ليست تفسيراً قانونياً" in lt["explanation_note"] for lt in res["legal_texts"])


def test_unknown_answer_is_not_treated_as_denial(client, user):
    """خلل وُجد في الفحص البصري: «لا أعرف» كانت تُعامل كأنها «لا يوجد عقد» وتظهر نقطة ضعف وافتراضاً."""
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR, answers={"role": "worker"}))
    blob = str(res["weaknesses"]) + str(res["facts"]["assumptions"])
    assert "نقص في الإثبات" not in blob and "نفترض عدم وجود عقد" not in blob
    res2 = analyze(client, h, new_case(client, h, LABOR, answers={"role": "worker", "contract": "لا يوجد عقد"}))
    assert any("نقص في الإثبات" in w["text"] for w in res2["weaknesses"])
