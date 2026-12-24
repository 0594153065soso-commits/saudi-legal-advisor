"""وصول الكلام العادي إلى نظامه. المكتبة التجريبية صغيرة، فالقياس الفعلي في scripts/eval_search.py على المكتبة الحقيقية."""
import json
from pathlib import Path

from app import analysis, arabic, legal_registry as reg, library, plain_speech, saudi_lexicon

QUESTIONS = json.loads((Path(__file__).parent.parent / "eval" / "search_questions.json").read_text(encoding="utf-8"))


def _laws(text):
    return {law for t in plain_speech.topics(text) for law in t.laws}


def test_every_law_named_in_topics_is_in_the_library_list():
    # «نظام حقوق المؤلف» اسمه في الجريدة الرسمية، وفي قائمة الجمع باسمه القديم
    known = {t["title"] for t in reg.TARGETS} | {"نظام حقوق المؤلف"}
    assert {law for t in plain_speech.TOPICS for law in t.laws} <= known
    assert {law for laws in saudi_lexicon.LAWS.values() for law in laws} <= known


def test_everyday_questions_reach_their_topic():
    assert "نظام التكاليف القضائية" in _laws("كم رسوم رفع دعوى تجارية")
    assert "نظام التجارة الإلكترونية" in _laws("أريد فتح متجر إلكتروني")
    assert "نظام مكافحة الاحتيال المالي وخيانة الأمانة" in _laws("واحد نصب علي بالواتساب")
    assert "نظام الأحوال الشخصية" in _laws("زوجي ما يصرف علي")


def test_questions_outside_the_law_get_no_source(client):
    assert not [s for s in QUESTIONS["off_topic"] if analysis.retrieve(s, [])]


def test_topic_sets_the_domain_even_when_a_word_points_elsewhere(client):
    assert analysis.classify("شركة التوصيل أضاعت طلبي")[0]["code"] == "transport"


def test_governing_law_passes_the_relevance_gate_only_with_its_own_terms():
    q = "واحد نصب علي بالواتساب"
    topics = plain_speech.topics(q)
    art = {"title": "نظام مكافحة الاحتيال المالي وخيانة الأمانة", "domain_code": "criminal", "text": "يعاقب كل من استولى على مال للغير بطريق الكذب أو الخداع أو الاحتيال."}
    assert analysis.topically_relevant(q, art, topics) and not analysis.topically_relevant(q, art)
    assert not analysis.topically_relevant(q, {**art, "text": "تنشر هذه الأحكام في الجريدة الرسمية."}, topics)
    assert not analysis.topically_relevant(q, {**art, "title": "نظام اصطناعي"}, topics)


def test_rare_title_word_names_the_law_and_common_words_do_not():
    titles = {f"نظام العمل رقم {w}" for w in ("أحمر", "أزرق", "أخضر")} | {f"لائحة اصطناعية {i} لنظام العمل" for i in range(60)} | {"نظام الطيران المدني"}
    share, named = library.title_match("هل الطيران ممنوع في مكاتب العمل", titles)
    assert named == {"نظام الطيران المدني"} and share["نظام الطيران المدني"] == max(share.values())


def test_filler_is_dropped_from_the_question_only():
    assert "واحد" not in arabic.tokens("واحد عندي شيك", expand=True) and "واحد" in arabic.tokens("طرف واحد")


def test_search_result_does_not_carry_the_index_text(client):
    found = library.search_articles("فصل العامل وأجره", include_unapproved=True)
    assert found and all("norm_text" not in r for r in found)
