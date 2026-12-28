"""مقارنة قراءات الصفحة الواحدة: ما الذي يُعتمد، وما الذي يُعلَّم، وما الذي يُحجب. بلا نماذج ولا شبكة."""
import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

from app import readings

pytest.importorskip("rapidfuzz")
_spec = importlib.util.spec_from_file_location("read_scans", Path(__file__).resolve().parent.parent / "scripts" / "read_scans.py")
rs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rs)

LEX = Counter({rs.key(w): 50 for w in "يلتزم صاحب العمل بدفع أجر سبع تسع أيام خلال المنشأة في إلى العامل".split()})


def _judge(model, first, second):
    return [v for _, v in rs.judge(model.split(), [first.split(), second.split()], LEX)]


def test_word_needs_a_second_reader():
    assert _judge("يلتزم صاحب العمل", "يلتزم صاحب", "بلتزم صاحت العمل") == ["ok"] * 3
    assert _judge("يلتزم صاحب العمل زيادة", "يلتزم صاحب العمل", "يلتزم صاحب العمل")[-1] == "absent"


def test_numbers_and_negations_are_never_guessed():
    assert _judge("خلال 30 أيام", "خلال 80 أيام", "خلال 20 أيام")[1] == "risk"
    assert _judge("خلال تسع أيام", "خلال سبع أيام", "خلال سبع أيام")[1] == "risk"
    assert _judge("العمل لا يلتزم", "العمل إلى يلتزم", "العمل كا يلتزم")[1] == "risk"


def test_agreed_common_word_replaces_a_misread_one():
    assert rs.judge(["صاخب", "العمل"], [["صاحب", "العمل"]] * 2, LEX)[0] == ("صاحب", "fix")


def test_same_date_in_two_orders_and_glued_words():
    assert _judge("وتاريخ 1426/8/23ه", "وتاريخ 23/08/1426ه", "x") == ["ok", "ok"]
    assert _judge("ما لم يلتزم", "مالم يلتزم", "x") == ["ok"] * 3


def test_number_confirmed_by_its_words():
    assert rs.spelled_out(300, [rs.key("ثلاثمائة")]) and rs.spelled_out(60, [rs.key("ستون")])
    assert not rs.spelled_out(300, [rs.key("ثمانمائة")]) and not rs.spelled_out(17, ["عشر"])


def test_headings_are_repaired_but_not_invented():
    text = rs.fix_headings("المادة الأولى:\nأ\nالمادة الثانيه؛\nب\nالمادة الثالث: تصنف المنشآت\nوفق المادة الأولى من النظام\nالمادة السابعة:\nز")
    assert [ln for ln in text.split("\n") if ln.startswith("المادة ")] == ["المادة الأولى:", "المادة الثانية:", "المادة الثالثة:", "المادة السابعة:"]


def test_unsure_article_is_withheld():
    out = rs.withhold("تمهيد رقم 5[!]\nالمادة الأولى:\nنص سليم.\nالمادة الثانية:\nخلال (7)[!] أيام.\nالمادة الثالثة:\nالصادر في 12/06/410ه.\n")
    assert "نص سليم." in out and "[!]" not in out and "410" not in out and out.count(readings.WITHHELD) == 2 and "تمهيد" not in out


def test_page_lines_follow_the_scan(tmp_path):
    image = pytest.importorskip("PIL.Image")
    page = str(tmp_path / "001")
    image.new("L", (2000, 1000), 255).save(page + ".png")
    lines = [{"box": [100, 100, 1800, 40], "first": "يلتزم صاحب العمل بدفع", "second": "يلتزم صاحب العمل بدفع"},
             {"box": [900, 160, 1000, 40], "first": "أجر العامل.", "second": ""},
             {"box": [900, 220, 1000, 40], "first": "خلال سبع أيام", "second": ""}]
    Path(page + ".lines").write_text(json.dumps(lines, ensure_ascii=False), encoding="utf-8")
    Path(page + ".model").write_text("يلتزم صاحب العمل بدفع أجر العامل. ب. خلال سبع أيام", encoding="utf-8")
    got = [" ".join(w for w, _ in toks) for _, toks in rs.page_lines(page, LEX)[0]]
    assert got == ["يلتزم صاحب العمل بدفع", "أجر العامل.", "ب. خلال سبع أيام"]


def _keep(text, verdicts, lines=None):
    judged = list(zip(text.split(), verdicts, strict=True))
    rs._keep_likely_words(judged, lines or [0] * len(judged), rs.Counter({rs.key(w): 5 for w in "يلتزم صاحب العمل الواردة في نظام".split()}))
    return [v for _, v in judged]


def test_words_only_the_model_saw():
    # علامة بند أول السطر وكلمة معروفة في آخره تبقيان، والهذيان الطويل ورقم الصفحة يُحذفان
    assert _keep("ب. يلتزم صاحب العمل", ["absent", "ok", "ok", "ok"])[0] == "ok"
    assert _keep("3. يلتزم صاحب العمل", ["absent", "ok", "ok", "ok"])[0] == "doubt"
    assert _keep("يلتزم صاحب العمل الواردة في", ["ok"] * 3 + ["absent"] * 2)[3:] == ["doubt"] * 2
    assert _keep("يلتزم صاحب العمل 12", ["ok"] * 3 + ["absent"])[3] == "absent"
    assert _keep("يلتزم صاحب العمل " + "نظام " * 6, ["ok"] * 3 + ["absent"] * 6)[3:] == ["absent"] * 6


def test_number_in_brackets_is_never_dropped():
    assert _keep("(1) يلتزم (2) صاحب", ["ok", "ok", "absent", "ok"])[2] == "ok"
    assert _keep("(1) يلتزم (7) صاحب", ["ok", "ok", "absent", "ok"])[2] == "risk"


def test_contents_list_does_not_shift_the_numbering():
    names = ["الأولى", "الثانية", "الثالثة", "الرابعة"]
    text = rs.fix_headings("\n".join([f"المادة {n}: عنوان" for n in names] + [f"المادة {n}: نص" for n in names]))
    assert [ln for ln in text.split("\n") if ln.startswith("المادة ")] == [f"المادة {n}:" for n in names] * 2


def _page(tmp_path, name, rows):
    image = pytest.importorskip("PIL.Image")
    page = str(tmp_path / name)
    image.new("L", (2000, 1000), 255).save(page + ".png")
    Path(page + ".lines").write_text(json.dumps([{"box": [100, 100 + 60 * n, 1800, 40], "first": r, "second": r} for n, r in enumerate(rows)],
                                                ensure_ascii=False), encoding="utf-8")
    Path(page + ".model").write_text("\n".join(rows), encoding="utf-8")
    return page


def test_last_line_of_a_sentence_is_not_a_page_footer(tmp_path):
    pages = [_page(tmp_path, f"00{n}", ["وزارة العمل", f"المادة {o}:", "يلتزم صاحب العمل بما ورد في", "القواعد."]) for n, o in enumerate(["الأولى", "الثانية", "الثالثة", "الرابعة"], 1)]
    text = rs.document_text(pages, LEX)
    assert "وزارة" not in text and text.count("القواعد.") == 4


def test_six_other_means_another_year(tmp_path):
    text = rs.document_text([_page(tmp_path, "001", ["يلتزم صاحب العمل لمدة ستة أخرى", "ثم لمدة ستة أشهر."])], LEX)
    assert "ستة[!] أخرى" in text and "ستة أشهر" in text


def test_article_heading_on_top_of_a_page_is_kept(tmp_path):
    """عناوين المواد متشابهة، فإن بدأت بها صفحات كثيرة فهي عناوين لا رأس صفحة متكرر."""
    names = ["الحادية والعشرون", "الثانية والعشرون", "الثالثة والعشرون", "الرابعة والعشرون"]
    pages = [_page(tmp_path, f"00{n}", ["وزارة العمل", f"المادة {o}:", "يلتزم صاحب العمل بما ورد في", "القواعد."]) for n, o in enumerate(names, 1)]
    text = rs.document_text(pages, LEX)
    assert "وزارة" not in text and [ln for ln in text.split("\n") if ln.startswith("المادة")] == [f"المادة {o}:" for o in names]
