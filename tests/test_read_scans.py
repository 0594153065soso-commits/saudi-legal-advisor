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
