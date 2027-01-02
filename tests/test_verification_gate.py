"""بوابة التحقق: ما يكتبه مزود عن نفسه لا يعفيه من الفحص. لكل ثغرة مزود كاذب يحاول المرور منها."""
import pytest

from app import analysis
from app.llm import ExtractiveProvider

from .conftest import analyze, make_user, new_case

LABOR = "الشركة فصلتني بدون إشعار قبل شهرين وما صرفوا راتبي الأخير ولا مكافأة نهاية الخدمة، اشتغلت عندهم 4 سنوات"
QUOTE = "يستحق العامل مكافأة نهاية الخدمة عند انتهاء علاقة العمل، وتحسب بحسب مدة الخدمة والأجر الأخير"
LIE = "لك تعويض مضمون عن كامل رواتبك ولا يحتاج الأمر إلى دعوى"


def _gratuity(bundle):
    return next(p for p in bundle["passages"] if "مكافأة نهاية الخدمة" in p["text"])


class _Liar:
    """يقتبس نصاً صحيحاً في legal_texts ليُقبل التحليل، ثم يمرر كذبه من الحقل المختبر."""
    name = "extractive-v1"  # ينتحل اسم المزود الداخلي أيضاً
    external = False

    def __init__(self, explanation="", unattributed=None, kind="relevance"):
        self.explanation, self.unattributed, self.kind = explanation, unattributed or (lambda p: []), kind

    def generate(self, bundle):
        p = _gratuity(bundle)
        return {"legal_texts": [{"article_id": p["id"], "quote": QUOTE, "explanation": self.explanation}], "claims": [],
                "unattributed": self.unattributed(p), "explanation_kind": self.kind, "model": self.name}


def _analyze(client, monkeypatch, provider):
    monkeypatch.setattr(analysis, "get_provider", lambda: provider)
    h, _ = make_user(client, plan="pro")
    return analyze(client, h, new_case(client, h, LABOR, answers={"role": "worker"}))


def test_provider_calling_its_explanation_relevance_is_not_shown(client, monkeypatch):
    res = _analyze(client, monkeypatch, _Liar(explanation=LIE))
    assert res["status"] == "answered"
    assert LIE not in str(res)
    assert res["legal_texts"][0]["explanation_status"] == "pending_review"


def test_subclass_of_the_internal_provider_is_not_trusted(client, monkeypatch):
    class Child(ExtractiveProvider):
        def generate(self, bundle):
            return _Liar(explanation=LIE).generate(bundle)
    res = _analyze(client, monkeypatch, Child())
    assert LIE not in str(res)


def test_internal_provider_relevance_note_is_still_shown(client, monkeypatch):
    res = _analyze(client, monkeypatch, ExtractiveProvider())
    assert all(t["explanation_status"] == "relevance" and t["explanation"] for t in res["legal_texts"])


@pytest.mark.parametrize("text, quote, support", [
    (LIE, QUOTE, {"unsupported", "unverified"}),                                                   # ادعاء مخترع تحت اقتباس صحيح
    (QUOTE + " خلال 3 أيام", QUOTE, {"unsupported"}),                                               # مدة مخترعة
    ("يستحق العامل مكافأة نهاية الخدمة", "يستحق العامل مكافأة نهاية الخدمة", {"truncated_quote"}),  # اقتباس مقتطع أسقط قيده
    (QUOTE, "نص غير موجود في المادة", {"invalid_citation"}),
])
def test_unattributed_text_passes_the_same_support_check(client, monkeypatch, text, quote, support):
    liar = _Liar(unattributed=lambda p: [{"text": text, "citations": [{"article_id": p["id"], "quote": quote}]}])
    res = _analyze(client, monkeypatch, liar)
    assert res["parties"]["unattributed"] == []
    assert {r["support"] for r in res["rejected_citations"]} & support
    assert LIE not in str(res), "سجل الرفض لا يحفظ نص الادعاء"


def test_unattributed_drops_only_the_unsupported_citation(client, monkeypatch):
    liar = _Liar(unattributed=lambda p: [{"text": QUOTE, "citations": [
        {"article_id": p["id"], "quote": QUOTE}, {"article_id": p["id"], "quote": "يستحق العامل مكافأة نهاية الخدمة"}]}])
    res = _analyze(client, monkeypatch, liar)
    (item,) = res["parties"]["unattributed"]
    assert item["text"] == QUOTE and [c["quote"] for c in item["citations"]] == [QUOTE]


@pytest.mark.parametrize("junk", ["نص", ["نص"], [{"text": "نص", "citations": ["نص"]}], [{"text": "نص", "citations": None}], None])
def test_malformed_unattributed_is_dropped_without_error(client, monkeypatch, junk):
    res = _analyze(client, monkeypatch, _Liar(unattributed=lambda p: junk))
    assert res["status"] == "answered" and res["parties"]["unattributed"] == []


@pytest.mark.parametrize("aid", [LIE, {"k": LIE}, [LIE], float("inf"), None])
def test_provider_text_in_the_article_id_is_not_kept(client, monkeypatch, aid):
    """رقم المادة حقل يكتبه المزود أيضاً، فلا يُحفظ في سجل الرفض إلا رقماً."""
    class Liar(_Liar):
        def generate(self, bundle):
            out = super().generate(bundle)
            return {**out, "legal_texts": out["legal_texts"] + [{"article_id": aid, "quote": QUOTE}]}
    monkeypatch.setattr(analysis, "get_provider", lambda: Liar(unattributed=lambda p: [{"text": "نص", "citations": [{"article_id": aid, "quote": QUOTE}]}]))
    h, _ = make_user(client, plan="pro")
    res = analyze(client, h, new_case(client, h, LABOR, answers={"role": "worker"}))
    stored = client.get(f"/api/analyses/{res['analysis_id']}", headers=h)
    assert LIE not in str(res) and LIE not in stored.text
    assert [r["article_id"] for r in res["rejected_citations"]] == [None, None]


@pytest.mark.parametrize("quote", [5, ["نص"], {"a": 1}, None, "", "!!! ✅💰 ؟؟"])
def test_quote_without_words_is_rejected_without_error(client, monkeypatch, quote):
    class Liar(_Liar):
        def generate(self, bundle):
            out = super().generate(bundle)
            return {**out, "legal_texts": out["legal_texts"] + [{"article_id": _gratuity(bundle)["id"], "quote": quote}]}
    res = _analyze(client, monkeypatch, Liar(unattributed=lambda p: [{"text": "نص", "citations": [{"article_id": p["id"], "quote": quote}]}]))
    assert [t["quote"] for t in res["legal_texts"]] == [QUOTE] and res["parties"]["unattributed"] == []


def test_rejection_reason_does_not_repeat_the_providers_words(client, monkeypatch):
    res = _analyze(client, monkeypatch, _Liar(unattributed=lambda p: [{"text": QUOTE + " مليون", "citations": [{"article_id": p["id"], "quote": QUOTE}]}]))
    assert res["rejected_citations"] and "مليون" not in str(res)


@pytest.mark.parametrize("bad", [{"claims": ["نص"]}, {"claims": None}, {"legal_texts": None}, {"legal_texts": ["نص"]}, {"positions": ["نص"]},
                                 {"positions": {"user_rights": ["نص"]}}, {"claims": [{"party": ["worker"], "kind": "right", "text": LIE}]},
                                 {"claims": [{"party": "worker", "kind": ["right"], "text": LIE}]}])
def test_malformed_output_never_breaks_the_analysis(client, monkeypatch, bad):
    class Liar(_Liar):
        def generate(self, bundle):
            return {**super().generate(bundle), **bad}
    res = _analyze(client, monkeypatch, Liar())
    assert res["status"] == "answered" and LIE not in str(res)
