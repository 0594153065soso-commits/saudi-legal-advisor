"""استخراج PDF بحسب التخطيط، ونسخة الوزارة الموحدة التي تُستخدم مع تنبيه. النصوص اصطناعية."""
import pytest

from app import arabic, auto_approval, collector, legal_registry as reg, library, pdf_articles, pdf_layout
from app.db import q1, tx
from tests.test_collection import fake

LONG = "يجب على الطرف الافتراضي الأول أن يدفع للطرف الافتراضي الثاني مقابلاً"


def test_number_inside_a_line_keeps_its_place_and_wrapped_lines_join():
    frags = [(34, 520, 73, LONG + " يعادل "), (503, 523, 85, "(50%)"), (34, 503, 84.5, " من المقابل الأصلي في هذا النص الاصطناعي المعد للاختبار فقط لا غير،"),
             (300, 523, 98, "وتبين اللائحة ذلك."), (300, 541, 110, "2. فقرة ثانية."), (550, 565, 807, "32 ")]
    assert pdf_layout.lines_from_fragments(frags, 842) == [
        LONG + " يعادل (50%) من المقابل الأصلي في هذا النص الاصطناعي المعد للاختبار فقط لا غير، وتبين اللائحة ذلك.", "2. فقرة ثانية."]


def test_digits_are_dropped_only_in_the_footer():
    assert pdf_layout.lines_from_fragments([(500, 520, 400, "50"), (500, 520, 810, "50")], 842) == ["50"]


def test_full_line_is_not_joined_to_next_numbered_paragraph():
    assert len(pdf_layout.lines_from_fragments([(34, 520, 73, LONG), (34, 520, 85, "3. " + LONG)], 842)) == 2


def test_brackets_fixed_only_when_the_file_mirrors_them():
    assert pdf_layout.fix_brackets("الفقرة )1( والمدة )ستون( يوماً )م/1(") == "الفقرة (1) والمدة (ستون) يوماً (م/1)"
    assert pdf_layout.fix_brackets("الفقرة (1) والمدة (ستون)") == "الفقرة (1) والمدة (ستون)"


def test_bis_article_and_trailing_heading():
    arts = arabic.split_articles("المادة الأولى: نص أول.\nالمادة الثانية: نص ثان.\nالمادة الثانية مكرر:\nنص مكرر.\nالباب الثاني\nأحكام أخرى\n"
                                 "المادة الثالثة: نص ثالث يحيل إلى\nالفصل الثاني من هذا النظام.")
    assert [(a["label"], a["text"]) for a in arts] == [
        ("المادة (1)", "نص أول."), ("المادة (2)", "نص ثان."), ("المادة (2) مكرر", "نص مكرر."),
        ("المادة (3)", "نص ثالث يحيل إلى\nالفصل الثاني من هذا النظام.")]


def _collect(monkeypatch, n, method, listed=True, domain="www.hrsd.gov.sa"):
    url = f"https://{domain}/synthetic-{n}.pdf"
    text = f"نظام اصطناعي رقم {n}\n" + "\n".join(f"المادة ({i}): " + LONG + f" في الحالة الاصطناعية رقم {i} من هذا الاختبار." for i in range(1, 6))
    monkeypatch.setattr(collector, "extract", lambda *a: (text, method, None))
    if listed:
        monkeypatch.setitem(reg.CONSOLIDATED_WITH_WARNING, url, "نسخة اصطناعية")
    with tx() as c:
        tid = c.execute("""INSERT INTO collection_targets(title, sector_code, expected_class, expected_doc_type, source_domain, official_url, origin, status)
                           VALUES (?,'labor','binding_law','law','hrsd.gov.sa',?,'test','pending')""", (f"نظام وزارة اصطناعي {n}", url)).lastrowid
    f = fake({f"https://{domain}/robots.txt": collector.Resp(200, b"User-agent: *\n", "text/plain"),
              url: collector.Resp(200, b"%PDF-1.4 synthetic " + str(n).encode(), "application/pdf", {"final_host": domain})})
    res = collector.fetch_target(tid, f)
    return res, dict(q1("SELECT * FROM documents WHERE id=?", (res["document_id"],)))


def test_listed_ministry_copy_is_used_with_warning(client, monkeypatch):
    res, d = _collect(monkeypatch, 1, "pdf-layout")
    try:
        assert res["auto_approved"], res["auto_reasons"]
        assert (d["approval_mode"], d["legal_status"], d["status_verified_at"]) == ("auto_consolidated", "unverified", None)
        assert "لم نتحقق" in auto_approval.label(d["approval_mode"])
        sql = f"SELECT 1 FROM documents d LEFT JOIN sources s ON s.id=d.source_id WHERE d.id=? AND {library.eligibility_clause(strict=True)}"
        assert q1(sql, (d["id"],)), "تُستخدم في الإجابات حتى في الوضع الصارم"
    finally:
        with tx() as c:
            c.execute("UPDATE document_versions SET review_status='rejected' WHERE document_id=?", (d["id"],))


def test_unlisted_or_badly_extracted_pdf_stays_pending(client, monkeypatch):
    res, _ = _collect(monkeypatch, 2, "pdf-layout", listed=False)
    assert not res["auto_approved"]
    res, _ = _collect(monkeypatch, 3, "pypdf")
    assert not res["auto_approved"] and any("مستخرج التخطيط" in r for r in res["auto_reasons"])


def _row(text, x=500.0, y=700.0, size=10.0, font="F", step=6.0):
    """سطر عربي مرسوم من اليمين. «|» يفصل الأشكال المدموجة، والمسافة فراغ بلا شكل."""
    out = []
    for ch in text.split("|") if "|" in text else text:
        if ch == " ":
            x -= 3
            continue
        out.append(pdf_layout.Glyph(ch, x - step, x, y, size, font))
        x -= step
    return out


def test_line_is_read_from_glyph_positions():
    # الأرقام تُرسم من اليسار: «120» أقصى يسارها الرقم 1
    assert pdf_layout.line_text(_row("خلال 021 يوما")) == "خلال 120 يوما"
    assert pdf_layout.line_text(_row("في 32/8/6241ه")) == "في 23/8/1426ه"
    assert pdf_layout.line_text(_row("نظام wal dna eluR ملزم")) == "نظام Rule and law ملزم"


def test_misplaced_space_character_does_not_split_a_word():
    row = _row("أن يمتنع") + [pdf_layout.Glyph(" ", 480, 480, 700, 0)]
    assert pdf_layout.line_text(row) == "أن يمتنع"


def test_elongated_word_is_not_split():
    a, b = _row("تصـ"), _row("رف", x=500 - 18 - 1.5)
    assert pdf_layout.line_text(a + b) == "تصرف"


def test_reversed_ligatures_are_fixed_per_font():
    good, bad = _row("ا|لم|ا|د|ة", font="A"), _row("ا|مل|ا|د|ة", font="B")
    rev = pdf_layout.reversed_fonts(good + bad)
    assert rev == {"B"}
    assert pdf_layout.line_text(good, rev) == pdf_layout.line_text(bad, rev) == "المادة"


def test_english_column_footnotes_and_contents_lines_are_left_out():
    page = []
    for i in range(12):
        page += _row("نص عربي اصطناعي", x=500, y=700 - 20 * i) + _row("txet hsilgne", x=250, y=700 - 20 * i)
    page += _row("حاشية", y=300, size=6) + _row("المادة الأولى.......... 3", y=280)
    lines = pdf_layout.lines_from_glyphs(page, 600, 842, 10, set())
    assert set(" ".join(lines).split()) == {"نص", "عربي", "اصطناعي"}


def _articles(text):
    return [(a["label"], a["text"]) for a in arabic.split_articles(text) if a["article_no"]]


BODY = "\n".join(f"المادة {w}: عنوان\nنص المادة رقم {i} في الاختبار." for i, w in enumerate(["الأولى", "الثانية", "الثالثة", "الرابعة"], 1))


def test_contents_wrapped_references_and_annexes_are_not_articles():
    toc = "لائحة اصطناعية\nجدول المحتويات\nالمادة الأولى: عنوان 1\nالمادة الثانية: عنوان 2\nالمادة الثالثة: عنوان 2\nالمادة الرابعة: عنوان 3\n"
    body = BODY.replace("نص المادة رقم 3 في الاختبار.", "نص يحيل إلى\nالمادة الأولى\nوإلى غيرها.")
    out = pdf_articles.in_order(toc + body + "\nما طرأ على اللائحة التنفيذية من تعديلات\nالمادة الثانية\nالنص القديم")
    arts = _articles(out)
    assert [a[0] for a in arts] == [f"المادة ({i})" for i in range(1, 5)]
    assert "يحيل إلى المادة الأولى" in arts[2][1] and "القديم" not in out and pdf_articles.ANNEX_NOTE in out


def test_missing_article_is_never_merged_into_the_previous_one():
    gap = BODY + "\nالمادة السادسة: عنوان\nنص المادة السادسة."
    assert pdf_articles.in_order(gap) == gap  # يبقى النقص ظاهراً لفحص التسلسل


def test_side_cell_and_split_headings():
    text = ("المادة تحدد هذه الوثيقة الحد الأدنى\nالأولى للتأمين في الاختبار.\nالمادة\nالتعريفات\nالثانية\nيقصد بالكلمات ما يأتي.\n"
            "المادة الثال ثة: عنوان\nنص ثالث.\nالمادة (3 مكرر)\nنص مكرر.")
    arts = _articles(pdf_articles.in_order(text))
    assert [a[0] for a in arts] == ["المادة (1)", "المادة (2)", "المادة (3)", "المادة (3) مكرر"]
    assert arts[0][1] == "تحدد هذه الوثيقة الحد الأدنى\nللتأمين في الاختبار." and arts[1][1].startswith("التعريفات")


def test_quoted_parent_law_is_dropped_from_the_regulation():
    text = "لائحة\n" + "\n".join(f"المادة {w}:\nنص النظام المنقول.\nالمادة ({i})\nحكم اللائحة رقم {i}." for i, w in enumerate(["السادسة", "الثامنة", "العاشرة"], 1))
    out = pdf_articles.in_order(text, quotes_parent_law=True)
    assert "المنقول" not in out and [a[1] for a in _articles(out)] == [f"حكم اللائحة رقم {i}." for i in (1, 2, 3)]


def test_real_pdf_round_trip():
    pytest.importorskip("pypdfium2")
    stream = b"BT /F1 12 Tf 72 770 Td (Body line one of the synthetic page) Tj ET BT /F1 7 Tf 72 140 Td (tiny footnote) Tj ET BT /F1 12 Tf 290 20 Td (12) Tj ET"
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    pdf, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(pdf))
        pdf += b"%d 0 obj%s endobj\n" % (n, o)
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offs) + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref
    assert pdf_layout.extract(pdf) == "Body line one of the synthetic page"
