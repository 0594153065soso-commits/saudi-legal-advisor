"""دين بين أفراد ليس معاملة بنكية: لا يُنسب إلى مجال البنوك لأن المبلغ حُوّل من حساب بنكي، ولا يُسأل صاحبه هل هو بنك."""
import pytest

from app import analysis


def codes(text):
    return [d["code"] for d in analysis.classify(text)]


@pytest.mark.parametrize("text", [
    "سلفت صاحبي عشرين الف ريال بتحويل بنكي قبل سنة ويرفض يرجعها",
    "اقرضت قريبي مبلغا بعقد مكتوب وامتنع عن السداد",
    "عندي مبلغ عند زميلي بالعمل اخذه سلفة وما رد",
    "جاري استلف مني فلوس وينكر الدين",
])
def test_debt_between_people_is_not_banking_or_trade(client, text):
    assert not {"banking", "commerce"} & set(codes(text))


@pytest.mark.parametrize("text", [
    "البنك رفض يعطيني مخالصة بعد سداد القرض",
    "استلفت من بنك وتعثرت بالسداد",
    "اخذت سلفة من شركة تمويل ورفعوا الرسوم",
    "سلفة على بطاقة ائتمان وحسبوا علي فوائد",
])
def test_lender_institution_stays_banking(client, text):
    assert "banking" in codes(text)
