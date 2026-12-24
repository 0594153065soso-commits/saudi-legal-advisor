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
    assert text == "المادة (1):\nنص أول.\nالمادة (2):\nنص جديد"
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
    assert text == "المادة (6):\n1- أولاً.\n2- ثانياً."


def test_quote_spanning_several_amendments_is_not_merged():
    note = 'تعدل المادة لتكون بالنص الآتي: "نص." ب- تعديل الفقرة (1) لتكون بالنص الآتي: "جزء".'
    assert run(item("المادة السابعة", "نص قديم.", note))[1]["unmerged"] == 1


def test_article_headings_written_in_other_forms():
    text, stats = run(item("مادة (1) تعريفات:", "أ."), item("مادة2", "ب."), item("مادة (2 مكرر)", "ج."), item("( الثانية مكرر )", "ج2."), item("الثالثة", "د."), item("خاتمة", "هـ."))
    assert [(a["article_no"], a["label"]) for a in arabic.split_articles(text)] == [
        (1, "المادة (1)"), (2, "المادة (2)"), (2, "المادة (2) مكرر"), (2, "المادة (2) مكرر"), (3, "المادة (3)")]
    assert stats["unnamed"] == 1


def test_heading_repeated_inside_replacement():
    text, _ = run(item("المادة الثالثة عشرة", "قديم.", 'عُدلت هذه المادة وتاريخ 1440/1/9هـ لتصبح بالنص الآتي: "المادة (الثالثة عشرة): نص جديد".'))
    assert text == "المادة (13):\nنص جديد"


LIST = "نص تمهيدي:<br>1- الأول.<br>2- الثاني.<br>3- الثالث."


def test_paragraph_replacement_changes_only_that_paragraph():
    text, stats = run(item("المادة الثانية", LIST, 'عُدلت الفقرة (2) من هذه المادة وذلك بموجب مرسوم وتاريخ 1444/1/1هـ، لتكون بالنص الآتي: "الثاني الجديد."'))
    assert stats["merged"] == 1
    assert "1- الأول.\n2- الثاني الجديد.\n3- الثالث." in text and "2- الثاني.\n" not in text


def test_unclear_paragraph_replacement_stays_hidden():
    amend = 'عُدلت الفقرة (%s) من هذه المادة وذلك بموجب مرسوم وتاريخ 1444/1/1هـ، لتكون بالنص الآتي: "%s"'
    twice = "1- الأول:<br>أ- فرع.<br>ب- فرع.<br>2- الثاني:<br>أ- فرع.<br>ب- فرع."
    tail = "1- الأول.<br>2- الثاني.<br>وحكم عام بعد القائمة."
    for body, note in ((twice, amend % ("أ", "جديد")), (tail, amend % ("2", "جديد")), (LIST, amend % ("7", "جديد")),
                       (LIST, amend % ("2", "3- رقم مختلف"))):
        text, stats = run(item("المادة الثانية", body, note))
        assert stats["unmerged"] == 1 and boe.UNMERGED in text, note


def test_phrase_replacement_needs_exactly_one_occurrence():
    note = 'إحلال عبارة "كل شخص" محل عبارة "كل موظف" ، وذلك بموجب المرسوم وتاريخ 1443/4/27هـ.'
    text, _ = run(item("المادة الخامسة", "كلُّ موظف أخذ وعداً يعاقب.", note))
    assert text.endswith("كل شخص أخذ وعداً يعاقب.")
    for body in ("كل موظف وكل موظف.", "لا ذكر للعبارة."):
        assert boe.UNMERGED in run(item("المادة الخامسة", body, note))[0]


def test_amendments_apply_in_order_and_an_unknown_one_poisons_the_rest():
    full = 'عدلت هذه المادة وتاريخ 1440/1/1هـ لتكون بالنص الآتي: "%s"'
    part = 'عُدلت الفقرة (1) من هذه المادة وذلك بموجب مرسوم وتاريخ 1444/1/1هـ، لتكون بالنص الآتي: "أول أحدث."'
    text, _ = run(item("المادة الأولى", "قديم.", full % "1- أول.<br>2- ثان.", part))
    assert text.endswith("1- أول أحدث.\n2- ثان.")
    assert boe.UNMERGED in run(item("المادة الأولى", LIST, "عُدلت هذه المادة وتاريخ 1440/1/1هـ.", part))[0]


def test_article_deleted_with_its_chapter():
    text, stats = run(item("المادة السادسة", "قديم.", "- حُذفت هذه المادة وذلك بموجب مرسوم وتاريخ 1442/11/14هـ، الذي نص على حذف (الفصل الثالث) من النظام."))
    assert stats["deleted"] == 1 and text.endswith(boe.DELETED)


def test_more_heading_forms_found_on_official_pages():
    for title, label in (("المادة الثانية عشر", "المادة (12)"), ("المادة الخامسة الثلاثون", "المادة (35)"),
                         ("المادة الحادية و الستون : حق المصلحة", "المادة (61): حق المصلحة"), ("المادة رقم (3)", "المادة (3)"),
                         ("التعريفات المادة الأولى:", "المادة (1)"), ("المحافظ وموظفو البنك ( المادة الثالثة عشرة )", "المادة (13)"),
                         ('" المادة التاسعة والأربعون - مكرر"', "المادة (49) مكرر"), ("المادة الخمسون بعد المائة: دعاوى", "المادة (150): دعاوى")):
        assert boe._heading([title]) == label, title


def test_replacement_that_repeats_its_own_heading():
    note = 'عُدلت هذه المادة وتاريخ 1446/11/7هـ، لتكون بالنص الآتي: "المادة %s: نص جديد"'
    text, stats = run(item("المادة الخامسة", "قديم.", note % "الخامسة"))
    assert text == "المادة (5):\nنص جديد" and stats["merged"] == 1
    assert boe.UNMERGED in run(item("المادة الخامسة", "قديم.", note % "السادسة"))[0]


def test_swapped_articles_are_put_in_order_only_when_numbering_is_complete():
    first, second, third = item("المادة الأولى", "أ."), item("المادة الثانية", "ب."), item("المادة الثالثة", "ج.")
    assert [a["article_no"] for a in arabic.split_articles(run(first, third, second)[0])] == [1, 2, 3]
    assert [a["article_no"] for a in arabic.split_articles(run(third, first)[0])] == [3, 1]


def test_article_printed_twice_with_the_same_text_is_kept_once():
    again = item("المادة الأولى", "أ.")
    assert [a["article_no"] for a in arabic.split_articles(run(again, again, item("المادة الثانية", "ب."))[0])] == [1, 2]
    assert len(arabic.split_articles(run(again, item("المادة الأولى", "نص آخر."))[0])) == 2, "اختلاف النص يبقى ظاهراً ليوقف الاعتماد"


def test_document_page_notice_matches_the_hidden_text():
    from pathlib import Path
    phrase = "ولم يُدمج تعديلها آلياً"
    assert phrase in boe.UNMERGED and phrase in (Path(__file__).parent.parent / "static" / "app.js").read_text(encoding="utf-8")


def test_next_article_pasted_into_the_previous_one_is_removed_only_when_identical():
    nxt = item("المادة الثانية", "ب.")
    text, _ = run(item("المادة الأولى", "أ.<br>المادة الثانية:<br>ب."), nxt)
    assert text == "المادة (1):\nأ.\nالمادة (2):\nب."
    assert "نص مختلف" in run(item("المادة الأولى", "أ.<br>المادة الثانية:<br>نص مختلف."), nxt)[0]


def _clause_page(tail=""):
    return ("ضوابط إيقاف الخدمات\n\nقرار مجلس الوزراء\n\nأولاً: الموافقة على الضوابط.\n\nثانياً: التنفيذ.\n\nضوابط إيقاف الخدمات\n\n"
            "أولاً: التعريفات\n\nالمركز: مركز المعلومات الوطني.\n\nثانياً: ضوابط عامة\n\nيكون الإيقاف بناءً على سند نظامي.\n\n"
            "البند الثالث :\n\nتنشر الضوابط، ويعمل بها بعد (180) يوماً.\n\n" + tail + "\n تم إضافة البلاغ بنجاح. شكرا")


def test_document_divided_into_clauses():
    from app import arabic, boe
    text, stats = boe.clauses(_clause_page())
    arts = arabic.split_articles(text)
    assert [a["label"] for a in arts] == ["البند (1)", "البند (2)", "البند (3)"], "بنود قرار الموافقة ليست من الضوابط"
    assert arts[1]["text"].startswith("ضوابط عامة") and "المركز: مركز" in arts[0]["text"]
    # بند عُدل: نصه القديم لا يُعرض، وعنوانه المكرر داخل نافذة التعديل لا يصبح بنداً
    text, stats = boe.clauses(_clause_page(" تعديلات المادة\n\nثالثاً:\n\nتعديل المدة إلى (360) يوماً."))
    assert stats["unmerged"] == 1 and "تنشر الضوابط" not in text and boe.UNMERGED in text
    # وثيقة ذات مواد لا تُقرأ بنوداً
    assert boe.clauses("نظام\n\nنظام\n\nأولاً:\n\nأ\n\nثانياً:\n\nب\n\nالمادة الأولى:\n\nج") is None
    assert [boe._clause_number(w, t) for w, t in [("أولا", 0), ("ثانيًا", 0), ("الحادي", 1)]][:2] == [1, 2]
    assert boe._clause_number("حادي", True) == 11 and boe._clause_number("رابع", True) == 14 and boe._clause_number("الخدمات", False) is None


def test_misspelled_forty_fourth_article():
    from app import boe
    assert boe._number("الأربعة والأربعون") == 44


def test_stretched_and_misspelled_headings_in_gazette_text():
    from app import arabic
    text = "المـــادة (1):\nأ\nالمـادة الثانية:\nب\nالمادة الثالثة:\nج\nالمادة التاسعة الثلاثون:\nد"
    assert [a["article_no"] for a in arabic.split_articles(text)] == [1, 2, 3, 39]
