"""مراجعة الإصدار الرابع: ادعاء يشبه النص لفظياً لكنه يغير الشرط أو الطرف أو الواقعة لا يُقبل «مدعوماً» أبداً."""
import pytest

from app import analysis

from .conftest import analyze, new_case

LABOR = "الشركة فصلتني بدون إشعار قبل شهرين وما صرفوا راتبي الأخير ولا مكافأة نهاية الخدمة، اشتغلت عندهم 4 سنوات"
RENT_Q = "يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره كتابة"


# الحالات الثلاث في التقرير بنصها، ثم حالة لكل نوع تغيير
@pytest.mark.parametrize("claim,quote,domain,why", [
    ("يحق للمؤجر طلب الإخلاء إذا تأخر المؤجر عن دفع الأجرة بعد إشعاره كتابة", RENT_Q, "real_estate", "طرف"),      # تغيير طرف الشرط مع بقاء طرف الحق
    ("يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره شفهياً", RENT_Q, "real_estate", "شفهيا"),  # تغيير وسيلة الإشعار
    ("يلتزم صاحب العمل بدفع أجر صاحب العمل في موعده", "يلتزم صاحب العمل بدفع أجر العامل في موعده", "labor", "طرف"),  # تغيير الشخص داخل الحكم
    ("يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره", RENT_Q, "real_estate", "كتابه"),         # حذف قيد الكتابة
    ("وعلى صاحب العمل أن يشعر العامل قبل الإنهاء بمدة قصيرة", "وعلى صاحب العمل أن يشعر العامل كتابة قبل الإنهاء بمدة معقولة", "labor", ""),  # تغيير المدة
    ("لا يجوز للمؤجر إخلاء المستأجر قبل انتهاء مدة العقد", "لا يجوز للمؤجر إخلاء المستأجر قبل انتهاء مدة العقد إلا في الحالات التي ينص عليها العقد أو النظام", "real_estate", "شرط"),  # حذف الاستثناء
    ("يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره كتابة ودون مهلة", RENT_Q, "real_estate", "دون"),  # إضافة واقعة
    ("يحق للمؤجر طلب الإخلاء بعد إشعاره كتابة إذا تأخر المستأجر عن دفع الأجرة", RENT_Q, "real_estate", "ترتيب"),  # إعادة ترتيب
    ("يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة خلال إشعاره كتابة", RENT_Q, "real_estate", ""),       # تبديل أداة القيد (بعد→خلال)
])
def test_changed_meaning_never_supported(claim, quote, domain, why):
    level, reason = analysis.claim_support(claim, quote, domain)
    assert level != "supported", f"قُبل ادعاء غيّر المعنى: {claim}"
    if why:
        assert why in reason or why in analysis.arabic.normalize(reason)


def test_verbatim_whole_ruling_is_the_only_supported_form():
    assert analysis.claim_support(RENT_Q, RENT_Q, "real_estate")[0] == "supported"
    assert analysis.claim_support("و" + RENT_Q + ".", RENT_Q, "real_estate")[0] == "supported"  # واو العطف والترقيم لا يغيران المعنى


def test_paraphrase_is_unverified_not_supported():
    q = "يحق للعامل عند إنهاء العقد دون سبب مشروع المطالبة بالتعويض عن الضرر الذي لحقه"
    level, reason = analysis.claim_support("يحق للعامل المطالبة بالتعويض عن الضرر الذي لحقه عند إنهاء العقد دون سبب مشروع", q, "labor")
    assert level == "unverified" and "ترتيب" in reason


def test_truncated_quote_dropping_condition_rejected():
    full = "يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره كتابة ومنحه مهلة للسداد."
    assert analysis.quote_is_whole_ruling(full, full)
    assert not analysis.quote_is_whole_ruling("يحق للمؤجر طلب الإخلاء", full)
    assert not analysis.quote_is_whole_ruling("يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة", full)


def test_provider_with_changed_condition_shows_nothing_as_supported(client, user, monkeypatch):
    """مزود يقتبس المادة حرفياً لكنه يكتب ادعاءً غيّر طرف الشرط ووسيلة الإشعار، ومقتطفاً يُسقط الشرط: لا يظهر شيء منها."""
    class Twister:
        name = "twister"
        external = False

        def generate(self, bundle):
            p = next(x for x in bundle["passages"] if "يحق للمؤجر طلب الإخلاء" in x["text"])
            full = "يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره كتابة ومنحه مهلة للسداد"
            cite = [{"article_id": p["id"], "quote": full}]
            return {"legal_texts": [{"article_id": p["id"], "quote": full, "explanation": ""}], "claims": [
                {"party": "landlord", "kind": "right", "citations": cite,
                 "text": "يحق للمؤجر طلب الإخلاء إذا تأخر المؤجر عن دفع الأجرة بعد إشعاره كتابة ومنحه مهلة للسداد"},
                {"party": "landlord", "kind": "right", "citations": cite,
                 "text": "يحق للمؤجر طلب الإخلاء إذا تأخر المستأجر عن دفع الأجرة بعد إشعاره شفهياً ومنحه مهلة للسداد"},
                {"party": "landlord", "kind": "right", "text": "يحق للمؤجر طلب الإخلاء",
                 "citations": [{"article_id": p["id"], "quote": "يحق للمؤجر طلب الإخلاء"}]},
            ]}
    monkeypatch.setattr(analysis, "get_provider", lambda: Twister())
    h, _ = user
    res = analyze(client, h, new_case(client, h, "المؤجر يبي يطلعني لأني تأخرت في الإيجار", domain="real_estate", answers={"role": "tenant"}))
    assert res["parties"]["other_rights"] == [] and res["parties"]["user_rights"] == []
    kinds = {r["support"] for r in res["rejected_citations"]}
    assert {"unsupported", "unverified", "truncated_quote"} <= kinds


def test_analysis_records_role_and_warns_after_change(client, user):
    h, _ = user
    cid = new_case(client, h, LABOR, answers={"role": "worker"})
    aid = client.post(f"/api/cases/{cid}/analyze", headers=h).json()["analysis_id"]
    a = client.get(f"/api/analyses/{aid}", headers=h).json()
    assert a["role_label"] == "العامل / الموظف" and a["role_changed_since"] is False
    client.post(f"/api/cases/{cid}/role", json={"role": "employer"}, headers=h)
    a = client.get(f"/api/analyses/{aid}", headers=h).json()
    assert a["role_changed_since"] is True and a["current_role_label"] == "صاحب العمل" and a["role_label"] == "العامل / الموظف"
    lst = client.get(f"/api/cases/{cid}", headers=h).json()["analyses"]
    assert lst[0]["role_label"] == "العامل / الموظف" and "result_json" not in lst[0]
