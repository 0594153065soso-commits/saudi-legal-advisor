"""المواد المعدلة غير المدمجة: تُعرض بنصها القديم ونص تعديلها، ولا يصل نصها القديم إلى الإجابات أبداً."""
from app import amended, analysis, boe, collector, library
from app.db import q, q1, tx
from tests.test_boe import item
from tests.test_collection import add_target, fake

OLD = "يعاقب بغرامة قدرها مئة ريال كل من أوقف مركبة قرب مدرسة زرقاء."
NOTE = "عُدلت الفقرة (1) والفقرة (3) من هذه المادة بموجب المرسوم الملكي رقم (م/1) وتاريخ 1440/1/1هـ."
URL = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/00000000-0000-0000-0000-0000000000a9/1"


def page():
    parts = [item("المادة الأولى", "يسري هذا النظام الاصطناعي على المركبات."), item("المادة الثانية", OLD, NOTE)]
    return ("<html><body><h1>نظام اصطناعي للمواقف</h1>" + "".join(parts) + "</body></html>").encode()


def collected():
    row = q1("SELECT document_id FROM collection_targets WHERE official_url=?", (URL,))
    if not row:
        tid = add_target("نظام اصطناعي للمواقف", URL)
        collector.fetch_target(tid, fake({URL: collector.Resp(200, page(), "text/html"), "*": collector.Resp(404, b"", "text/plain")}))
        row = q1("SELECT document_id FROM collection_targets WHERE id=?", (tid,))
    return q1("SELECT id FROM document_versions WHERE document_id=?", (row["document_id"],))["id"]


def test_amended_pairs_old_text_with_its_amendment():
    assert boe.amended(page()) == [{"label": "المادة (2)", "old_text": OLD, "notes": [NOTE]}]


def test_import_keeps_old_text_out_of_articles_and_search(client):
    vid = collected()
    assert amended.of_version(vid)["المادة (2)"]["old_text"] == OLD
    assert not q("SELECT id FROM articles WHERE text LIKE ?", ("%مدرسة زرقاء%",))
    assert not any("زرقاء" in r["text"] for r in library.search_articles("غرامة مركبة قرب مدرسة زرقاء", limit=50))
    assert not any("زرقاء" in r["text"] for r in analysis.search_page("غرامة مركبة قرب مدرسة زرقاء"))


def test_related_is_separate_and_limited_to_the_named_law(client):
    vid = collected()
    with tx() as c:
        c.execute("UPDATE documents SET current_version_id=?, is_enabled=1 WHERE id=(SELECT document_id FROM document_versions WHERE id=?)", (vid, vid))
    found = amended.related("كم غرامة إيقاف مركبة قرب مدرسة زرقاء", {"نظام اصطناعي للمواقف"})
    assert [r["label"] for r in found] == ["المادة (2)"] and found[0]["notes"] == [NOTE]
    assert amended.related("كم غرامة إيقاف مركبة قرب مدرسة زرقاء", {"نظام العمل"}) == []
    assert amended.related("متى موعد الراتب", {"نظام اصطناعي للمواقف"}) == []
    assert "amended" in client.get("/api/library/search", params={"q": "غرامة إيقاف مركبة"}).json()


def test_fill_uses_only_the_file_with_the_same_fingerprint(client, tmp_path):
    vid = collected()
    sha = q1("SELECT original_sha256 s FROM document_versions WHERE id=?", (vid,))["s"]
    (tmp_path / "files").mkdir()
    with tx() as c:
        c.execute("DELETE FROM amended_articles WHERE version_id=?", (vid,))
    (tmp_path / "files" / sha).write_bytes(b"other")

    def unreadable(_):
        raise RuntimeError("مفتاح آخر")
    assert "نظام اصطناعي للمواقف" in amended.fill([tmp_path], unreadable)["no_original"] and not amended.of_version(vid)
    (tmp_path / "files" / sha).write_bytes(page())
    amended.fill([tmp_path], unreadable)
    assert amended.of_version(vid)["المادة (2)"]["old_text"] == OLD
