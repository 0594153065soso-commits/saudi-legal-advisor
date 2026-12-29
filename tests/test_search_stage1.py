"""المرحلة الأولى من معالجة البحث (docs/25-search-stage1.md): اختبار لكل سبب من أسباب الإخفاق الستة.

الصياغات هنا غير صياغات مجموعات القياس. نجاحها يثبت أن السلوك باقٍ، ولا يثبت جودة البحث: الجودة تقاس بـ scripts/eval_quality.py.
"""
from collections import Counter

import pytest

from app import arabic, article_guide, competence, library, understand
from app.guide_situations import SITUATIONS
from app.understand import Speller

SPELLER = Speller(Counter())


def read(text):
    return understand.read(text, SPELLER)


def first_law(text):
    laws = read(text).laws
    return max(laws, key=laws.get) if laws else None


# 1: الكلمة العامية الصحيحة لا تُصحح
@pytest.mark.parametrize("word", ["اروح", "نحتاج", "يستاجر", "وجهه", "ودي", "يخلوني", "ابغاه"])
def test_correct_dialect_words_are_left_alone(word):
    word = arabic.normalize(word)
    assert SPELLER.fix(word) == word


# 2: كلمة المكان أو الطرف لا تسحب السؤال عن موضوعه
@pytest.mark.parametrize("text, law", [
    ("شركة الشحن ضيعت كرتون ارسلته لاهلي", "نظام البريد"),
    ("مدير الشركة شريك يصرف من حساب الشركة على سفراته", "نظام الشركات"),
    ("زوجي ما يعطيني مصروف وراتبه زين", "نظام الأحوال الشخصية"),
])
def test_setting_word_does_not_outrank_the_subject(text, law):
    assert first_law(text) == law


def test_setting_word_still_counts_when_it_is_all_there_is():
    assert "نظام العمل" in read("مشكلة مع مديري").laws


# 3: الموقف مربوط بمادته
@pytest.mark.parametrize("text, law", [
    ("المطور تاخر سنتين ما سلم الفيلا", "تنظيم البيع على الخارطة"),
    ("خالي عجوز وولده ماخذ فلوسه", "نظام حقوق كبير السن ورعايته"),
])
def test_situations_reach_their_law(text, law):
    assert any(name.startswith(law) for name, _ in article_guide.wanted(text))


def test_every_situation_line_is_well_formed():
    for line in SITUATIONS.strip().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        said, law, signs = (p.strip() for p in line.split("|"))
        assert said and law and signs
        assert all(len(arabic.normalize(s).split()) >= 3 for s in signs.split("؛")), line
        assert "عدلت هذه المادة" not in arabic.normalize(signs)


# 4: السؤال عن الجهة يقصد مادة الاختصاص
@pytest.mark.parametrize("text, sign", [
    ("اي محكمة تنظر حضانة بنتي", "تختص محاكم الاحوال الشخصيه"),
    ("وين اشتكي مستحقات نهاية الخدمة", "تختص المحاكم العماليه"),
])
def test_question_about_the_competent_body_wants_the_jurisdiction_article(text, sign):
    law, phrase = competence.forum(text)
    assert law == "نظام المرافعات الشرعية" and arabic.normalize(phrase).startswith(sign)


@pytest.mark.parametrize("text, law", [
    ("الجامعة طوت قيدي بقرار وين اتظلم", "نظام ديوان المظالم"), ("خلاف مع مورد اي محكمة تنظر فيه", "نظام المحاكم التجارية"), ("المستأجر كسر باب شقتي وين اشتكي", "نظام المرافعات الشرعية"),
    ("مستوصف حقني غلط لمين اشتكي", "نظام مزاولة المهن الصحية"),
])
def test_forum_follows_the_subject(text, law):
    assert competence.forum(text)[0] == law


@pytest.mark.parametrize("text", ["وين اروح اتمشى بالدمام", "كم مدة الاستئناف", "البنك سحب مني رسوم وين اشتكي"])
def test_no_forum_is_guessed(text):
    assert competence.forum(text) is None


# 5: دولة أخرى
@pytest.mark.parametrize("text", [
    "وش عقوبة التزوير بالقانون القطري", "صاحب الشغل بالكويت ما عطاني راتبي", "كم مهلة الاستئناف في محاكم مصر",
    "شقتي في اسطنبول والمستأجر رافض يطلع", "ابي فيزا بريطانيا وش المطلوب", "نظام العمل الفرنسي كم ساعة",
])
def test_other_countries_are_refused(text):
    meant = read(text)
    assert meant.outside and meant.foreign and not meant.laws


@pytest.mark.parametrize("text", [
    "انا مقيم مصري ابي اشتري شقة", "زوجي يشتغل في الكويت وما يصرف على عياله", "انا سعودي تزوجت في المغرب كيف اوثق زواجي",
    "عقوبة تشغيل عامل يمني بدون اقامة", "طلبت من متجر في الصين بضاعة وشحنتها هنا", "كفيلي في الرياض وانا في الهند",
])
def test_a_foreign_link_alone_is_not_a_foreign_question(text):
    assert not read(text).foreign


def test_foreign_question_gets_a_clear_reason(client):
    r = client.get("/api/library/search", params={"q": "كم مهلة الاستئناف في محاكم مصر"}).json()
    assert r["results"] == [] and "دولة أخرى" in r["message"]


# 6: التعاريف لا تتقدم على الحكم
def test_formal_articles_are_recognised():
    n = arabic.normalize
    for text in ("يقصد بالألفاظ والعبارات الآتية المعاني المبينة أمامها", "تدل العبارات والمصطلحات الآتية على المعاني", "يهدف النظام إلى حماية المستهلك",
                 "يعمل بهذا النظام بعد تسعين يوماً", "يصدر الوزير اللائحة التنفيذية لهذا النظام"):
        assert library._formal(n(text)), text
    for text in ("يقصد بجريمة التحرش كل قول أو فعل أو إشارة", "يصدر القاضي حكمه خلال عشرين يوماً", "ينتهي عقد العمل في أي من الأحوال الآتية"):
        assert not library._formal(n(text)), text


@pytest.mark.parametrize("text, asks", [("وش تعريف العامل المنزلي", True), ("وش يعني تصفية", True), ("وش هي حقوق العامل", False), ("كم غرامة التدخين", False)])
def test_definition_questions_are_recognised(text, asks):
    assert bool(library._ASKS_MEANING_RX.search(arabic.normalize(text))) is asks


# حالة التحقق
def test_unsettled_status_is_never_called_in_force():
    assert "غير محسومة" in library.LEGAL_STATUS["unverified"]
    row = {"text": "نص", "legal_status": "unverified"}
    reasons = " ".join(library._match_reasons(row, [], False, None, False, False, None))
    assert "غير محسومة" in reasons and "حالتها نافذة" not in reasons
