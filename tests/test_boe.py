"""صفحات هيئة الخبراء: لا يظهر النص القديم لمادة معدلة على أنه الحالي. النصوص اصطناعية."""
from app import arabic, boe


def item(title, body, *amendments):
    popups = "".join(f'<div class="article_item_popup"><h3>{title}</h3><div class="HTMLContainer"><p>{a}</p></div></div>' for a in amendments)
    changed = " changed-article" if amendments else ""
    return (f'<div class="article_item no_alternate{changed}"><h3 class="center">{title} :</h3>'
            f'<div style="display:none" class="popup-list">{popups}</div><p><div class="HTMLContainer">{body}</div></p></div>')


def run(*items):
    return boe.extract(("<html><body>" + "".join(items) + "</body></html>").encode())


def test_unchanged_and_full_replacement():
    text, stats = run(item("المادة الأولى", "نص أول."),
                      item("المادة الثانية", "نص قديم.", 'عُدلت هذه المادة بموجب مرسوم وتاريخ 1436/1/1هـ، لتكون بالنص الآتي: "نص أوسط".',
                           'وعدلت هذه المادة بتاريخ 1446/2/8هـ لتكون بالنص الآتي: "نص جديد".'))
    assert text == "المادة الأولى:\nنص أول.\nالمادة الثانية:\nنص جديد"
    assert stats == {"original": 1, "merged": 1, "deleted": 0, "unmerged": 0, "unnamed": 0}


def test_partial_or_textless_amendment_hides_the_old_text():
    for note in ('عُدلت الفقرة (2) من هذه المادة لتكون بالنص الآتي: "جزء".', "عُدلت هذه المادة بموجب مرسوم وتاريخ 1441/1/1هـ.",
                 'عدلت هذه المادة وذلك بإضافة فقرة على النحو الآتي: "زيادة".'):
        text, stats = run(item("المادة الثالثة", "نص قديم.", note))
        assert "نص قديم" not in text and boe.UNMERGED in text and stats["unmerged"] == 1, note


def test_older_full_text_is_not_used_after_a_later_partial_amendment():
    text, _ = run(item("المادة الرابعة", "نص قديم.", 'تم تعديل هذه المادة وتاريخ 1436/1/1هـ لتكون بالنص الآتي: "نص 1436".',
                       "عُدلت هذه المادة وتاريخ 1441/1/1هـ."))
    assert "نص 1436" not in text and boe.UNMERGED in text


def test_deleted_article():
    text, stats = run(item("المادة الخامسة", "نص قديم.", "- أُلغيت هذه المادة وذلك بموجب مرسوم وتاريخ 1444/1/1هـ."))
    assert text.endswith(boe.DELETED) and stats["deleted"] == 1


def test_other_pages_are_left_alone():
    assert boe.extract("<html><body><p>المادة الأولى: نص.</p></body></html>".encode()) is None


def test_list_numbers_are_kept():
    text, _ = run(item("المادة السادسة", "<ol><li>أولاً.</li><li>ثانياً.</li></ol>"))
    assert text == "المادة السادسة:\n1- أولاً.\n2- ثانياً."


def test_quote_spanning_several_amendments_is_not_merged():
    note = 'تعدل المادة لتكون بالنص الآتي: "نص." ب- تعديل الفقرة (1) لتكون بالنص الآتي: "جزء".'
    assert run(item("المادة السابعة", "نص قديم.", note))[1]["unmerged"] == 1


def test_article_headings_written_in_other_forms():
    text, stats = run(item("مادة (1) تعريفات:", "أ."), item("مادة2", "ب."), item("مادة (2 مكرر)", "ج."), item("( الثانية مكرر )", "ج."), item("الثالثة", "د."), item("خاتمة", "هـ."))
    assert [(a["article_no"], a["label"]) for a in arabic.split_articles(text)] == [
        (1, "المادة (1)"), (2, "المادة (2)"), (2, "المادة (2) مكرر"), (2, "المادة (2) مكرر"), (3, "المادة (3)")]
    assert stats["unnamed"] == 1


def test_heading_repeated_inside_replacement():
    text, _ = run(item("المادة الثالثة عشرة", "قديم.", 'عُدلت هذه المادة وتاريخ 1440/1/9هـ لتصبح بالنص الآتي: "المادة (الثالثة عشرة): نص جديد".'))
    assert text == "المادة الثالثة عشرة:\nنص جديد"
