"""استخراج PDF بحسب التخطيط، ونسخة الوزارة الموحدة التي تُستخدم مع تنبيه. النصوص اصطناعية."""
import pytest

from app import arabic, auto_approval, collector, legal_registry as reg, library, pdf_layout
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


def test_real_pdf_round_trip():
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((72, 72), "Body line one of the synthetic page", fontsize=12)
    pg.insert_text((72, 700), "tiny footnote", fontsize=7)
    pg.insert_text((290, 820), "12", fontsize=12)
    assert pdf_layout.extract(doc.tobytes()) == "Body line one of the synthetic page"
