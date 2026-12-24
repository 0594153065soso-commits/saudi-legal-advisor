"""فهم الكلام العامي داخل التطبيق: الإملاء، والتصريف، والقاموس، وأقرب المواقف، والامتناع. بلا شبكة."""
import socket
import sys
from collections import Counter
from pathlib import Path

import pytest

from app import analysis, meaning, plain_speech, understand
from app.understand import Speller, forms

SPELLER = Speller(Counter())


def read(text):
    return understand.read(text, SPELLER)


@pytest.mark.parametrize("text, law", [
    ("كفيلي ما عطاني راتبي", "نظام العمل"),
    ("فنشوني من الدوام", "نظام العمل"),
    ("شغالتنا هجت من البيت", "ضوابط تحسين العلاقة التعاقدية للعمالة المنزلية"),
    ("طليقي ما يدفع مصروف العيال", "نظام الأحوال الشخصية"),
    ("هكروا سنابي ويهددوني", "نظام مكافحة جرائم المعلوماتية"),
    ("السمسار ياخذ سعي مرتين", "نظام الوساطة العقارية"),
    ("موتري انصدم والتامين رفض", "الوثيقة الموحدة للتأمين الإلزامي على المركبات"),
    ("واحد يستعمل ماركتي", "نظام العلامات التجارية"),
])
def test_saudi_words_point_to_their_law(text, law):
    assert law in read(text).laws


@pytest.mark.parametrize("wrong, right", [
    ("ضريبهه", "ضريبه"), ("محاممممي", "محامي"), ("بظاعه", "بضاعه"), ("قضيية", "قضيه"), ("مستئجر", "مستاجر"), ("الايجاار", "الايجار"), ("تعوييض", "تعويض"), ("مكافئه", "مكافاه"),
])
def test_common_misspellings_are_read_as_the_intended_word(wrong, right):
    assert read(wrong).text == right


def test_correct_everyday_words_are_left_alone():
    said = "الشغاله هربت من بيتي وصديقي رجع السياره بعد شهرين"
    assert read(said).text == said and not read(said).corrections


def test_a_word_known_to_the_library_is_never_corrected():
    assert Speller(Counter({"الاسناد": 5})).fix("الاسناد") == "الاسناد"


def test_conjugated_verbs_return_to_their_root():
    assert "فصل" in [core for _, core, _ in forms("بيفصلوني")] and "شركه" in [core for _, core, _ in forms("شركتي")]


def test_situation_is_recognised_without_any_legal_word():
    assert "نظام المعاملات المدنية" in read("اعرت صديقي سيارتي وما رجعها").laws


def test_one_shared_word_is_not_a_situation():
    assert not read("متى رمضان").laws


@pytest.mark.parametrize("text", ["قانون العمل المصري وش يقول عن الاجازات", "كم ضريبة الدخل في بريطانيا", "اكتب لي قصيدة", "وصفة كبسة"])
def test_other_countries_and_other_subjects_have_no_source(client, text):
    assert analysis.retrieve(text, []) == []


def test_saudi_question_that_mentions_a_nationality_is_answered():
    assert not read("زوجتي مصرية كيف اضيفها بسجل العائلة").outside
    assert not read("نظام الاستثمار للمستثمر الكويتي في السعودية").outside


def test_a_long_case_that_mentions_another_country_is_still_read():
    case = "اشتغلت عند شركة ثلاث سنوات ثم سافرت اجازة ورجعت لقيتهم فصلوني من العمل بدون سبب وما عطوني مكافاة نهاية الخدمة وكنت في مصر"
    assert not read(case).outside and "نظام العمل" in read(case).laws


def test_understanding_a_question_opens_no_connection(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("اتصال خارجي")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert read("فصلوني من الشغل").laws


def test_two_laws_share_the_results():
    rows = [{"document_id": 1, "id": i} for i in range(9)] + [{"document_id": 2, "id": 9}]
    assert {r["document_id"] for r in analysis._varied(rows)} == {1, 2} and len(analysis._varied(rows)) == 8


# ---------------------------------------------------------------- نموذج المعنى المحلي (اختياري)
def test_search_works_without_the_model(client):
    assert meaning.model() is None and meaning.other_subject("كيف الجو") == 0.0
    assert meaning.Library([(1, "نظام", "نص")]).ask("سؤال") == ({}, {})
    assert analysis.retrieve("فصلوني من الشغل بدون سبب", ["labor"])


def test_model_evidence_adds_a_law_the_words_did_not_name():
    said = lambda text: ({"نظام اصطناعي": 9.0}, {7: 0.9})
    got = understand.read("كلام السائل عن الموضوع", SPELLER, said, lambda text: -0.05)
    assert "نظام اصطناعي" in got.laws and got.closeness == {7: 0.9} and not got.outside


def test_a_question_closer_to_other_subjects_gets_no_source():
    said = lambda text: ({"نظام اصطناعي": 9.0}, {7: 0.9})
    assert understand.read("ابي هديه حلوه", SPELLER, said, lambda text: 0.05).outside


def test_close_article_is_accepted_only_from_a_law_that_governs_the_topic():
    art = {"title": "نظام اصطناعي", "domain_code": None, "text": "نص بألفاظ أخرى تماماً", "closeness": 0.9}
    topic = plain_speech.Topic(None, None, ("لفظ",), ("نظام اصطناعي",), 0.8)
    assert analysis.topically_relevant("كلام السائل", art, [topic])
    assert not analysis.topically_relevant("كلام السائل", art, []) and not analysis.topically_relevant("كلام السائل", {**art, "closeness": 0.3}, [topic])


def test_the_app_never_downloads_the_model():
    source = (Path(understand.__file__).parent / "meaning.py").read_text(encoding="utf-8")
    assert not any(word in source for word in ("httpx", "requests", "urllib", "from_pretrained"))


def test_search_works_when_the_optional_libraries_are_not_installed(client, monkeypatch):
    for name in ("numpy", "onnxruntime", "tokenizers"):
        monkeypatch.setitem(sys.modules, name, None)
    assert meaning.Library([(1, "نظام", "نص")]).ask("سؤال") == ({}, {})
    assert analysis.retrieve("فصلوني من الشغل بدون سبب", ["labor"])
