"""اعتماد المواد المعدلة: لا يُكتب إلا ما ورد حرفياً في المصدر، والنص السابق يبقى، وأي اختلاف يوقف العملية قبل الكتابة."""
import copy

import pytest

from app import adoption, amended, boe, collector, legal_registry, library
from app.db import q, q1, tx
from tests.test_boe import item
from tests.test_collection import add_target, fake

OLD, NEW = "يعاقب من يعطل الطاحونة البنفسجية بمئة ريال.", "يعاقب من يعطل الطاحونة البنفسجية أو يتلفها بألف ريال."
NOTE = "عُدلت هذه المادة وذلك بموجب المرسوم الملكي رقم (م/9) وتاريخ 1445/1/1هـ. النص بعد التعديل محل مراجعة: " + NEW
HEAD_OLD = "يدير الطاحونة البنفسجية مشرف متفرغ."
HEAD_NOTE = "عُدل العنوان الفرعي بموجب قرار مجلس الوزراء رقم (9) وتاريخ 1445/1/1هـ ليكون: المشرف ومساعدوه"
OTHER_NOTE = "عُدلت الفقرة (1) والفقرة (3) من هذه المادة بموجب المرسوم الملكي رقم (م/1) وتاريخ 1440/1/1هـ."
LAW, GONE = "نظام اصطناعي للطواحين", "نظام اصطناعي للمراكب الشراعية"
URL = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/00000000-0000-0000-0000-0000000000ad/1"
URL2 = URL.replace("ad/1", "ae/1")


def collect(title, url, items):
    page = f"<html><body><h1>{title}</h1><p>الحالة</p><p>ساري</p>{''.join(items)}</body></html>".encode()
    tid = add_target(title, url)
    collector.fetch_target(tid, fake({url: collector.Resp(200, page, "text/html"), "*": collector.Resp(404, b"", "text/plain")}))
    doc = q1("SELECT document_id d FROM collection_targets WHERE id=?", (tid,))["d"]
    with tx() as c:
        v = c.execute("SELECT id FROM document_versions WHERE document_id=?", (doc,)).fetchone()[0]
        c.execute("UPDATE document_versions SET review_status='approved' WHERE id=?", (v,))
        c.execute("UPDATE documents SET current_version_id=?, is_enabled=1, approval_mode='auto_official' WHERE id=?", (v, doc))  # كحال كل ما جُمع واعتُمد
    return doc


def entry(label, old, new, change="text", amendment=None):
    return {"law": LAW, "url": URL, "label": label, "change": change, "old_text": old, "new_text": new, "amendment": amendment,
            "instrument": "مرسوم ملكي رقم م/9", "published": "2023-08-01", "effective_on": "2023-08-01", "effective": "من تاريخ النشر (مستنتج)",
            "sources": [{"name": "أ", "url": URL, "sha256": "0"}, {"name": "ب", "url": URL, "sha256": "1"}], "note": None}


BATCH = {"batch": "تجربة", "report": "r", "approved_on": "2026-01-01", "approval": "موافقة.",
         "articles": [entry("المادة (2)", OLD, NEW), entry("المادة (3)", HEAD_OLD, HEAD_OLD, "heading_only", "المشرف ومساعدوه")],
         "replaced": [{"law": GONE, "url": URL2, "replaced_on": "2026-01-01", "evidence": "حل محله نظام أحدث.", "start_source": URL, "sources": []}]}


@pytest.fixture(scope="module")
def docs(client):
    return (collect(LAW, URL, [item("المادة الأولى", "يسري هذا النظام على الطواحين."), item("المادة الثانية", OLD, NOTE),
                               item("المادة الثالثة", HEAD_OLD, HEAD_NOTE), item("المادة الرابعة", "نص قديم رابع للطاحونة.", OTHER_NOTE)]),
            collect(GONE, URL2, [item("المادة الأولى", "يحظر إبحار المركب القرمزي ليلاً.")]))


def broken(**change):
    b = copy.deepcopy(BATCH)
    b["articles"][0].update(change)
    return b


@pytest.mark.parametrize("change", [{"new_text": NEW + " ويسجن."}, {"old_text": OLD + " زيادة"}, {"effective_on": "2999-01-01"},
                                    {"label": "المادة (1)"}, {"law": "نظام آخر"}])
def test_any_difference_stops_everything_before_writing(docs, monkeypatch, change):
    monkeypatch.setattr(adoption, "load", lambda _: broken(**change))
    before = [tuple(r) for r in q("SELECT id, current_version_id, legal_status FROM documents")], q1("SELECT COUNT(*) n FROM document_versions")["n"]
    with pytest.raises(adoption.Mismatch):
        adoption.run("x", apply=True)
    assert before == ([tuple(r) for r in q("SELECT id, current_version_id, legal_status FROM documents")], q1("SELECT COUNT(*) n FROM document_versions")["n"])


def test_adoption_keeps_the_old_version_and_the_review_record(client, docs, monkeypatch):
    law, gone = docs
    monkeypatch.setattr(adoption, "load", lambda _: BATCH)
    old_vid = q1("SELECT current_version_id v FROM documents WHERE id=?", (law,))["v"]
    old_text = q1("SELECT full_text t FROM document_versions WHERE id=?", (old_vid,))["t"]
    assert any("القرمزي" in r["text"] for r in library.search_articles("إبحار المركب القرمزي", limit=50))
    assert adoption.run("x")["applied"] is False and q1("SELECT current_version_id v FROM documents WHERE id=?", (law,))["v"] == old_vid

    done = adoption.run("x", apply=True)
    assert done["applied"] and (adoption.Path(adoption.settings.db_path).parent / done["backup"]).is_file()
    vid = q1("SELECT current_version_id v FROM documents WHERE id=?", (law,))["v"]
    text = {a["label"]: a["text"] for a in q("SELECT label, text FROM articles WHERE version_id=?", (vid,))}
    assert text["المادة (2)"] == NEW and text["المادة (3)"] == HEAD_OLD and text["المادة (4)"] == boe.UNMERGED
    # السابق محفوظ كما كان، وما لم يُعتمد يبقى محجوباً بجانب تعديله
    assert q1("SELECT full_text t FROM document_versions WHERE id=?", (old_vid,))["t"] == old_text
    assert amended.of_version(old_vid)["المادة (2)"]["old_text"] == OLD and set(amended.of_version(vid)) == {"المادة (4)"}
    assert library.read_original(vid)[1] == library.read_original(old_vid)[1]
    shown = client.get(f"/api/library/documents/{law}").json()
    assert shown["adopted"]["المادة (2)"]["old_text"] == OLD and "مستنتج" in shown["adopted"]["المادة (2)"]["effective"]
    # الإجابات ترى النص المعتمد وحده، والنظام الذي حل محله غيره يخرج منها ويبقى في المكتبة
    found = [r["text"] for r in library.search_articles("عقوبة تعطيل الطاحونة البنفسجية", limit=50)]
    assert NEW in found and OLD not in found
    assert not any("القرمزي" in r["text"] for r in library.search_articles("إبحار المركب القرمزي", limit=50))
    assert client.get(f"/api/library/documents/{gone}").json()["legal_status"] == "repealed"

    again = adoption.run("x", apply=True)
    assert not again["applied"] and len(again["done_before"]) == 3


def test_real_batch_is_what_the_owner_approved():
    b = adoption.load("batch1")
    assert sorted((a["law"], a["label"]) for a in b["articles"]) == sorted([
        ("نظام الأسلحة والذخائر", "المادة (12)"), ("نظام الأسلحة والذخائر", "المادة (25)"), ("نظام البنك المركزي السعودي", "المادة (13)"),
        ("نظام الجمارك الموحد ولائحته", "المادة (72)"), ("نظام الجمارك الموحد ولائحته", "المادة (102)"),
        ("نظام رسوم الأراضي البيضاء", "المادة (1)"), ("نظام مقدمي خدمة حجاج الخارج", "المادة (17)")])
    assert [r["law"] for r in b["replaced"]] == ["نظام العمل التطوعي"]
    assert all(len(a["sources"]) >= 2 and a["effective_on"] <= b["approved_on"] and "مستنتج" in a["effective"] for a in b["articles"])
    assert all(legal_registry.REPLACED_FROM[r["url"]] == r["replaced_on"] for r in b["replaced"])
    new = b["replaced"][0]["by_url"]  # النظام الذي حل محله: هدف جمع، ويُعرض بتنبيه حالته لا على أنه نافذ
    assert new in legal_registry.GAZETTE_WITH_WARNING and any(t["official_url"] == new for t in legal_registry.TARGETS)


def test_a_visible_article_is_replaced_only_by_the_words_of_the_register(client, monkeypatch):
    from app import newer
    title, url = "نظام اصطناعي للمناطيد", URL.replace("ad/1", "af/1")
    old, new = "يقود المنطاد الفيروزي ربان واحد.", "يقود المنطاد الفيروزي ربانان اثنان."
    doc = collect(title, url, [item("المادة الأولى", "يسري هذا النظام على المناطيد."), item("المادة الثانية", old)])
    one = {**entry("المادة (2)", old, new), "law": title, "url": url, "in_place": True}
    batch = {**BATCH, "articles": [one], "replaced": []}
    monkeypatch.setattr(adoption, "load", lambda _: batch)
    monkeypatch.setattr(newer, "ENTRIES", [])
    with pytest.raises(adoption.Mismatch):  # لا يرد نصه في سجل أم القرى
        adoption.run("x")
    monkeypatch.setattr(newer, "ENTRIES", [{**one, "source": "u"}])
    monkeypatch.setattr(adoption, "load", lambda _: {**batch, "approved_on": None})
    waiting = adoption.run("x", apply=True)
    assert waiting["applied"] is False and waiting["waiting_for_owner"] and waiting["articles"] == [f"{title}، المادة (2)"]
    text = lambda: client.get(f"/api/library/documents/{doc}").json()["articles"][1]["text"]
    assert text() == old
    monkeypatch.setattr(adoption, "load", lambda _: batch)
    assert adoption.run("x", apply=True)["applied"] and text() == new


def test_second_batch_waits_for_the_owner_and_copies_the_register():
    from app import newer
    b = adoption.load("batch2")
    assert all(any(e["url"] == a["url"] and e["label"] == a["label"] and e["new_text"] == a["new_text"] and e["change"] == "text" for e in newer.ENTRIES)
               for a in b["articles"]) and b["articles"]
    whole = {e["url"]: e["effective_on"] for e in newer.ENTRIES if e["change"] == "replaced"}
    assert {s["url"]: s["on"] for s in b["swaps"]} == whole
    urls = {t["official_url"] for t in legal_registry.TARGETS}
    assert all(u in urls for s in b["swaps"] for u in s["by_urls"])
    # لا يخرج نظام من الإجابات ولا يدخلها بديله قبل إثبات تاريخ نفاذ البديل من مصدر رسمي
    assert all(s["start_source"] is None for s in b["swaps"])
    assert not any(s["url"] in legal_registry.REPLACED_FROM for s in b["swaps"])
    assert not any(u in legal_registry.GAZETTE_WITH_WARNING or u in legal_registry.GAZETTE_STARTS for s in b["swaps"] for u in s["by_urls"])


def test_swaps_take_effect_only_when_approved_and_officially_dated():
    s = {"url": "old", "on": "2027-01-02", "by_urls": ["new"], "proof": "دليل", "start_source": "https://www.uqn.gov.sa/x"}
    out, starts, warned = {}, {}, set()
    legal_registry.apply_swaps({"approved_on": None, "swaps": [s]}, out, starts, warned, {})
    assert not out and not starts and not warned
    legal_registry.apply_swaps({"approved_on": "2026-12-31", "swaps": [{**s, "start_source": None}]}, out, starts, warned, {})
    assert not out and not starts and not warned  # التاريخ محسوب لا مثبت
    legal_registry.apply_swaps({"approved_on": "2026-12-31", "swaps": [s]}, out, starts, warned, {})
    assert out == {"old": "2027-01-02"} and starts == {"new": ("2027-01-02", "دليل")} and warned == {"new"}


def test_two_backups_in_one_second_keep_both(client, monkeypatch):
    monkeypatch.setattr(adoption.library, "now_iso", lambda: "2026-01-02T03:04:05Z")
    a, b = adoption.backup(), adoption.backup()
    assert a != b and a.is_file() and b.is_file()
