"""تعديل رسمي صدر ولم يدخل نص المكتبة: ينبه إليه بجانب المادة، ولا يغير نصها ولا حالة نفاذها."""
import pytest

from app import analysis, boe, newer
from app.db import q1, tx
from tests.test_adoption import collect
from tests.test_boe import item

LAW = "نظام اصطناعي للمناطيد الفيروزية"
URL = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/00000000-0000-0000-0000-0000000000bd/1"
OLD = "يعاقب من يطلق المنطاد الفيروزي دون ترخيص بغرامة مئة ريال."
NEW = "يعاقب من يطلق المنطاد الفيروزي دون ترخيص بغرامة لا تتجاوز ألف ريال."


def entry(**change):
    return {"law": LAW, "url": URL, "label": "المادة (2)", "change": "text", "new_text": NEW, "instrument": "مرسوم ملكي رقم م/7",
            "published": "2026-12-04", "effective_on": "2026-12-04", "source": "https://www.uqn.gov.sa/decisions-and-regulations/1", **change}


@pytest.fixture(scope="module")
def doc(client):
    doc_id = collect(LAW, URL, [item("المادة الأولى", "يسري هذا النظام على المناطيد الفيروزية."), item("المادة الثانية", OLD)])
    with tx() as c:
        c.execute("UPDATE documents SET legal_status='in_force' WHERE id=?", (doc_id,))  # لا يُستشهد إلا بما ثبتت حالته
    return doc_id


@pytest.fixture
def known(monkeypatch):
    def use(*entries):
        monkeypatch.setattr(newer, "ENTRIES", list(entries))
    return use


def test_the_article_page_shows_the_official_amendment_beside_the_old_text(client, doc, known):
    known(entry())
    before = tuple(q1("SELECT legal_status, current_version_id FROM documents WHERE id=?", (doc,)))
    d = client.get(f"/api/library/documents/{doc}").json()
    n = d["newer"]["المادة (2)"]
    assert (n["new_text"], n["instrument"], n["source"]) == (NEW, "مرسوم ملكي رقم م/7", entry()["source"])
    assert "المادة (1)" not in d["newer"]
    assert next(a["text"] for a in d["articles"] if a["label"] == "المادة (2)").strip() == OLD
    assert before == tuple(q1("SELECT legal_status, current_version_id FROM documents WHERE id=?", (doc,)))


def test_no_notice_once_the_library_holds_the_new_text(client, doc, known):
    known(entry(new_text=OLD))
    assert client.get(f"/api/library/documents/{doc}").json()["newer"] == {}


def test_a_later_start_date_is_stated(known, doc):
    known(entry(effective_on="2999-01-01"))
    assert newer.of(URL, "المادة (2)", OLD)["started"] is False
    known(entry())
    assert newer.of(URL, "المادة (2)", OLD)["started"] is True


def test_a_whole_document_replaced_by_a_newer_one(client, doc, known):
    known(entry(label=None, change="replaced", new_text=None))
    d = client.get(f"/api/library/documents/{doc}").json()
    assert d["newer_document"]["change"] == "replaced" and d["newer"] == {}
    assert newer.of(URL, "المادة (1)", "أي نص")["change"] == "replaced"


def test_a_deleted_phrase_is_merged_once_the_phrase_is_gone(known, doc):
    known(entry(change="paragraph", new_text="حذف عبارة «دون ترخيص» من المادة", gone="دون ترخيص"))
    assert newer.of(URL, "المادة (2)", OLD)
    assert newer.of(URL, "المادة (2)", "يعاقب من يطلق المنطاد الفيروزي بغرامة مئة ريال.") is None
    assert newer.of(URL, "المادة (2)", boe.UNMERGED)  # النص محجوب، فلا يُعرف أن العبارة حُذفت


def test_two_amendments_of_one_article_are_both_shown(known, doc):
    known(entry(), entry(new_text="فقرة أسبق.", published="2026-10-01"))
    n = newer.of(URL, "المادة (2)", OLD)
    assert n["new_text"] == NEW and [x["new_text"] for x in n["also"]] == ["فقرة أسبق."]


def test_a_computed_start_date_is_never_stated_as_a_fact(known, doc):
    for day in ("2999-01-01", "2026-12-10"):  # قبل التاريخ المحسوب وبعده
        known(entry(label=None, change="replaced", effective_on=day, start_source=None))
        n = newer.of(URL, "المادة (1)", "نص")
        assert n["started"] is None and n["what"].startswith("صدر نص")
        text = newer.notice([{"document_title": LAW, "article_label": "المادة (1)", "newer": n}])
        assert day in text and "لم نتحقق" in text and "المعمول به" not in text


def test_the_shipped_replacements_are_all_marked_unverified():
    ahead = [e for e in newer.load() if e["effective_on"] and e["effective_on"] != e["published"]]
    assert len(ahead) == 10 and all("start_source" in e and e["start_source"] is None for e in ahead)


def test_a_law_to_be_replaced_later_is_announced_with_its_date(known, doc):
    known(entry(label=None, change="replaced", effective_on="2999-01-01"))
    n = newer.of(URL, "المادة (1)", "نص")
    assert "سيحل" in n["what"]
    text = newer.notice([{"document_title": LAW, "article_label": "المادة (1)", "newer": n}])
    assert "2999-01-01" in text and "سيحل" in text


def test_search_results_carry_the_notice(client, doc, known):
    known(entry())
    r = client.get("/api/library/search", params={"q": "عقوبة إطلاق المنطاد الفيروزي دون ترخيص"}).json()["results"]
    hit = next(x for x in r if x["title"] == LAW and x["label"] == "المادة (2)")
    assert hit["newer"]["new_text"] == NEW


def test_a_citation_carries_the_notice(client, doc, known):
    known(entry())
    aid = q1("SELECT a.id FROM articles a JOIN documents d ON d.current_version_id=a.version_id WHERE d.id=? AND a.label='المادة (2)'", (doc,))["id"]
    v, why = analysis.verify_citation({"article_id": aid, "quote": OLD}, {aid: {}})
    assert why is None and v["newer"]["new_text"] == NEW
    text = newer.notice([v])
    assert LAW in text and "المادة (2)" in text
    assert newer.notice([{**v, "newer": None}]) is None


def test_the_shipped_register_is_well_formed():
    seen = set()
    for e in newer.load():
        assert e["law"] and e["instrument"] and e["change"] in newer.CHANGES
        assert e["url"].startswith("https://") and e["source"].startswith("https://www.uqn.gov.sa/")
        assert len(e["published"]) == 10 and (e["effective_on"] is None or len(e["effective_on"]) == 10)
        assert (e["label"] is None) == (e["change"] == "replaced")
        assert e["change"] in ("replaced", "removed") or e["new_text"]
        assert (e["url"], e["label"], e["source"]) not in seen
        seen.add((e["url"], e["label"], e["source"]))
