"""أرقام المواد بعد العشرين كانت تُقرأ من الكلمة الأولى فقط («الحادية والعشرون» = 1)، فيُنسب النص إلى مادة أخرى."""
import pytest

from app import arabic


@pytest.mark.parametrize("phrase,n", [
    ("الأولى", 1), ("العاشرة", 10), ("الحادية عشرة", 11), ("التاسعة عشرة", 19), ("العشرون", 20), ("الحادية والعشرون", 21),
    ("الخامسة والسبعون", 75), ("السابعة والسبعين", 77), ("المائة", 100), ("الأولى بعد المائة", 101),
    ("الثانية عشرة بعد المائة", 112), ("الثلاثون بعد المائة", 130), ("السادسة والأربعون بعد المائتين", 246),
    ("الواحدة بعد المئة", 101), ("مئة", 100), ("الثامنة والعشرون المائتين", 228),
    ("الحادية والعشرون بعد السبعمائة", 721), ("الخمسون بعد الثلاثمئة", 350), ("الثانية بعد الثمانمائة", 802),
])
def test_ordinal_phrases(phrase, n):
    assert arabic._ordinal_to_int(phrase) == n
    assert arabic.split_articles(f"المادة {phrase}:\nنص المادة")[0]["article_no"] == n
    assert arabic.parse_article_ref(f"المادة {phrase} من نظام العمل")["article_no"] == n


def test_unknown_phrase_is_not_guessed():
    assert arabic._ordinal_to_int("الحادية والأخيرة") is None


def test_headings_glued_to_previous_sentence():
    t = "المادة الأولى:الخطبة طلب الزواج.المادة الثانية:لكل طرف العدول.المادة الثالثة:1- مع مراعاة المادة (الثانية)، يعد هدية."
    arts = arabic.split_articles(t)
    assert [a["article_no"] for a in arts] == [1, 2, 3]
    assert arts[1]["text"] == "لكل طرف العدول."


def test_reference_inside_text_is_not_a_heading():
    t = "المادة الأولى:\nتطبق الأحكام.\nالمادة الخامسة من النظام تسري هنا، وفق المادة الثالثة والعشرين منه.\nالمادة الثانية:\nنص"
    assert [a["article_no"] for a in arabic.split_articles(t)] == [1, 2]


def test_heading_glued_to_chapter_title():
    t = "المادة الأولى:\nنص.الفصل الثانيالتراخيصالمادة الثانية:1- يصنف المجلس، والمادة الثالثة: لا تعد عنواناً هنا."
    assert [a["article_no"] for a in arabic.split_articles(t)] == [1, 2]
