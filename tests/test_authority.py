"""قراءة صفحات الجهات (app/authority.py) والفحوص التي أضيفت معها. النصوص اصطناعية."""
import json

from app import analysis, arabic, authority, auto_approval as aa, collector, legal_registry as reg, pdf_articles, pdf_layout

BODY = "يجب على الطرف الافتراضي الأول أن يدفع للطرف الافتراضي الثاني مقابلاً في هذا النص الاصطناعي."
MOJ = authority.moj_data_url("AbC-1")


def _arts(text):
    return [(a["label"], a["text"]) for a in arabic.split_articles(text)]


def _moj(items, status="ساري"):
    return json.dumps({"model": {"name": "نظام اصطناعي", "legalStatueName": status, "statuteStructure": items}}).encode()


def test_moj_data_gives_status_articles_and_cancellations():
    tree = [{"type": 0, "sequence": "الباب الأول", "items": [
        {"type": 1, "sequence": "المادة الأولى", "text": f"<p>{BODY}</p>"},
        {"type": 1, "sequence": "المادة الثانية", "text": "نص قديم", "isCancelled": True, "decree": "المرسوم الملكي (م/9)"}]},
        {"type": 0, "sequence": "الباب الثاني", "isCancelled": True, "items": [{"type": 1, "sequence": "المادة الثالثة", "text": "نص قديم"}]},
        {"type": 1, "sequence": "المادة الرابعة", "text": BODY}]
    r = authority.read(MOJ, _moj(tree))
    arts = _arts(r.text)
    assert [a[0] for a in arts] == [f"المادة ({i})" for i in (1, 2, 3, 4)]
    assert arts[0][1] == BODY and "المرسوم الملكي (م/9)" in arts[1][1] and "نص قديم" not in r.text
    assert aa.parse_official_status(r.page_text)[0] == "in_force"
    assert aa.parse_official_status(authority.read(MOJ, _moj(tree, "ملغي")).page_text)[0] == "repealed"
    assert authority.page_url(MOJ) == "https://laws.moj.gov.sa/ar/legislation/AbC-1"
    assert authority.read(MOJ, b"<html>maintenance</html>") is None


def test_regulation_numbered_on_its_law_is_grouped_by_article():
    r = authority.read(MOJ, _moj([{"type": 1, "sequence": s, "text": f"فقرة {s}"} for s in ("١/١", "٢/١", "١/٣")]))
    assert _arts(r.text) == [("المادة (1)", "1/1: فقرة ١/١\n2/1: فقرة ٢/١"), ("المادة (3)", "1/3: فقرة ١/٣")]


def test_commerce_page_reads_embedded_data_and_skips_old_versions():
    arts = [{"nameAr": f"المادة {n}", "itemOrder": i, "isLastVersion": i != 9, "articleContent": {"arabicText": f"{BODY} {n}"}}
            for i, n in ((2, "الثانية"), (1, "الأولى"), (3, "الثالثة"), (9, "الرابعة"))]
    page = "<script>x = {lawData: " + json.dumps({"value": {"articles": arts}}) + "}</script>"
    r = authority.read("https://mc.gov.sa/ar/x", page.encode())
    assert [a[0] for a in _arts(r.text)] == ["المادة (1)", "المادة (2)", "المادة (3)"]
    assert authority.read("https://mc.gov.sa/ar/x", b"<p>lawData</p>") is None


def test_page_index_is_not_read_as_articles_and_footer_is_cut():
    names = ["المادة الأولى", "المادة الثانية", "المادة الرابعة"]
    html = ("".join(f"<li>{n}</li>" for n in names) + "".join(f"<h3>{n}</h3><p>{BODY}</p>" for n in names) + "<div>المقترحات والتعليقات</div><p>تذييل</p>").encode()
    r = authority.read("https://tga.gov.sa/x", html)
    assert r.method == "html-indexed" and [a[0] for a in _arts(r.text)] == ["المادة (1)", "المادة (2)", "المادة (4)"] and "تذييل" not in r.text
    # المادة 3 غائبة عن فهرس الموقع نفسه، فلا تُعد عنواناً فاتنا؛ وفي طريقة أخرى تمنع الاعتماد
    assert aa.quality_checks(r.text, "regulation", r.method, None)["articles"]["ok"]
    assert not aa.quality_checks(r.text, "regulation", "html-body", None)["articles"]["ok"]
    assert authority.read("https://laws.boe.gov.sa/x", html) is None


def test_impossible_years_block_a_pdf():
    text = "\n".join(f"المادة ({i}):\n{BODY} وتاريخ {d}." for i, d in ((1, "2/6/1424"), (2, "2003/7/31"), (3, "1/1/1445")))
    assert aa.quality_checks(text, "regulation", "pdf-layout", None)["digits"]["ok"]
    assert not aa.quality_checks(text.replace("1424", "4121"), "regulation", "pdf-layout", None)["digits"]["ok"]


def test_pdf_headings_and_annexes():
    text = f"المادة الأولى:\n{BODY}\n•المادة الثانية:\n{BODY}\nلمادة الثالثة:\n{BODY} انتهت. مادة (4):\n{BODY}\n" + "ملحق (1)\n" + "جدول اصطناعي\n" * 400
    out = pdf_articles.in_order(text)
    arts = [a for a in arabic.split_articles(out) if a["article_no"]]
    assert [a["article_no"] for a in arts] == [1, 2, 3, 4] and "جدول اصطناعي" not in out and pdf_articles.ANNEX_NOTE in out


def test_ordinals_without_taa_and_bis_on_its_own_line():
    assert _arts("المادة الحادية عشر:\nنص.\nالمادة الحادية عشرة مكرر\nنص آخر.") == [("المادة (11)", "نص."), ("المادة (11) مكرر", "نص آخر.")]
    assert _arts("القاعدة (1):\nأ\nالقاعدة (2) مكرر:\nب") == [("القاعدة (1)", "أ"), ("القاعدة (2) مكرر", "ب")]


def test_misread_ligature_is_fixed_only_in_known_words():
    fix = lambda s: pdf_layout._BAD_TR.sub(r"\1تر", s)
    assert fix("المنصة الإلكبخونية والاعبخاض ويشبخط خلال فبخة") == "المنصة الإلكترونية والاعتراض ويشترط خلال فترة"
    assert fix("بخصوص بخلاف بخطة") == "بخصوص بخلاف بخطة"


def test_market_authority_old_domain_may_redirect_only_to_its_own_new_one(client):
    from tests.test_collection import add_target, fake
    url = "https://cma.org.sa/synthetic.pdf"
    tid = add_target("لائحة سوق اصطناعية", url)

    def run(host):
        return collector.fetch_target(tid, fake({"https://cma.org.sa/robots.txt": collector.Resp(404, b""),
                                                 url: collector.Resp(200, b"%PDF-1.4 x", "application/pdf", {"final_host": host})}))
    assert run("boe.gov.sa")["reason"] == "redirect_outside_domain"
    assert run("cma.gov.sa").get("reason") != "redirect_outside_domain"


def test_side_documents_do_not_crowd_out_the_lease_rules():
    table = "جدول مخالفات الأحكام النظامية الخاصة بضبط العلاقة بين المؤجر والمستأجر"
    assert not analysis.in_scope("المستأجر لم يدفع الإيجار", table) and analysis.in_scope("كم غرامة المؤجر المخالف", table)
    assert set(analysis._SIDE_DOCUMENTS) <= {t["title"] for t in reg.TARGETS}


def test_catalog_replaces_older_copies_and_warns_where_status_is_unknown():
    by_title = {t["title"]: t for t in reg.TARGETS}
    assert len(by_title) == len(reg.TARGETS)
    assert by_title["نظام الإثبات"]["official_url"].startswith("https://" + authority.MOJ_HOST)
    from app.authority_catalog import PAGES
    for title, _, _, url, note in PAGES:
        assert (url in reg.CONSOLIDATED_WITH_WARNING) == bool(note), title
