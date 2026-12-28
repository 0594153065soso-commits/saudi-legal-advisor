"""القراءات المحفوظة للملفات المصورة: لا تُستعمل إلا مع ملفها، ويظهر معها تنبيه، ولا يُبنى جواب على مادة حُجبت."""
import hashlib
import json

import pytest

from app import arabic, auto_approval, collector, legal_registry as reg, readings
from app.db import q, q1, tx
from tests.test_collection import add_target, fake

URL = "https://www.hrsd.gov.sa/sites/default/files/synthetic-scan.pdf"
TEXT = ("المادة الأولى:\nيقصد بالحاضنة الاصطناعية كل منشأة ترعى بيض النعام المستأنس في أحواض مخصصة لذلك.\n"
        "المادة الثانية:\nيلتزم صاحب الحاضنة الاصطناعية بفحص بيض النعام المستأنس وتدوين[؟] نتيجته في السجل وإبلاغ الجهة المختصة بها.\n"
        f"المادة الثالثة:\n{readings.WITHHELD}\n"
        "المادة الرابعة:\nيعاقب من يخالف أحكام الحاضنة الاصطناعية بالإنذار، وتنشر القواعد التنفيذية في موقع الجهة المختصة، "
        "ويعمل بها من تاريخ نشرها في الجريدة الرسمية بعد استكمال ما يلزم من إجراءات التسجيل والترخيص والمتابعة الدورية.\n")


@pytest.fixture
def scan(tmp_path, monkeypatch):
    pdf = b"%PDF-1.4 synthetic scan"
    sha = hashlib.sha256(pdf).hexdigest()
    entry = {"title": "ضوابط اصطناعية لحاضنات النعام", "sector": "labor", "doc_type": "exec_reg", "url": URL, "note": "نسخة اصطناعية مصورة", "text": TEXT}
    monkeypatch.setattr(readings, "DIR", tmp_path)
    (tmp_path / f"{sha}.json").write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
    readings.catalog.cache_clear()
    yield pdf
    readings.catalog.cache_clear()
    with tx() as c:
        c.execute("UPDATE documents SET is_enabled=0 WHERE official_url=?", (URL,))


def _collect(pdf, title):
    tid = add_target(title, URL)
    return collector.fetch_target(tid, fake({"*": collector.Resp(404, b"", "text/plain"), URL: collector.Resp(200, pdf, "application/pdf")}))


def test_reading_is_used_with_a_warning(client, scan):
    res = _collect(scan, "ضوابط اصطناعية لحاضنات النعام أ")
    assert res["auto_approved"], res["auto_reasons"]
    d = q1("SELECT approval_mode, legal_status, status_evidence FROM documents WHERE id=?", (res["document_id"],))
    assert (d["approval_mode"], d["legal_status"], d["status_evidence"]) == ("auto_ocr", "unverified", "نسخة اصطناعية مصورة")
    assert "صورة" in auto_approval.label("auto_ocr")
    assert len(q("SELECT id FROM articles WHERE version_id=?", (res["version_id"],))) == 4
    found = client.get("/api/library/search", params={"q": "فحص بيض النعام المستأنس في الحاضنة الاصطناعية"}).json()["results"]
    mine = [r for r in found if r["document_id"] == res["document_id"]]
    assert mine and mine[0]["approval_mode"] == "auto_ocr"


def test_reading_belongs_to_one_file_only(client, scan):
    assert readings.read(URL, hashlib.sha256(scan).hexdigest()) and not readings.read(URL + "?v=2", hashlib.sha256(scan).hexdigest())
    changed = _collect(scan + b"\n%changed", "ضوابط اصطناعية لحاضنات النعام ب")
    assert not changed["auto_approved"] and changed["extraction"] != readings.METHOD


def test_weak_reading_is_not_approved():
    assert readings.check(TEXT)[0]
    assert not readings.check(TEXT.replace(" ", " [؟]", 12))[0]
    assert not readings.check(TEXT.replace("يعاقب", readings.WITHHELD).replace("يلتزم", readings.WITHHELD))[0]


def test_shipped_readings_are_complete():
    readings.catalog.cache_clear()
    for sha, r in readings.catalog().items():
        text = readings.read(r["url"], sha)["text"]
        assert len(sha) == 64 and r["note"] and collector.source_for_url(r["url"]) and r["url"] in {t["official_url"] for t in reg.TARGETS}
        assert "[!]" not in text and "[-]" not in text and "\ue000" not in text
        checks = auto_approval.quality_checks(text, reg.DOC_TYPE_TO_CLASS[r["doc_type"]], readings.METHOD, None)
        assert all(c["ok"] for c in checks.values()), (r["title"], checks)


def test_penalties_table_keeps_every_item_with_its_penalty():
    """جدول مخالفات المساهمات العقارية: 26 بنداً، ومع كل بند عقوبته لكل فئة، وحاشية الجدول التي تلزم المخالف بالتصحيح."""
    sha = next(k for k, r in readings.catalog().items() if r["title"].startswith("جدول تصنيف المخالفات"))
    items = arabic.split_articles(readings.read(readings.catalog()[sha]["url"], sha)["text"])
    assert [a["article_no"] for a in items] == list(range(1, 27))
    for a in items:
        assert "العقوبة" in a["text"] and "عشرة أيام عمل" in a["text"]
        sizes = [w in a["text"] for w in ("المساهمات الكبيرة:", "المساهمات المتوسطة:", "المساهمات الصغيرة:")]
        assert all(sizes) or not any(sizes) and "(المساهمات الكبيرة والمتوسطة والصغيرة)" in a["text"], a["label"]


def test_no_article_is_missing_from_the_shipped_readings():
    for sha, r in readings.catalog().items():
        numbers = [a["article_no"] for a in arabic.split_articles(readings.read(r["url"], sha)["text"]) if a["article_no"]]
        assert numbers == list(range(1, len(numbers) + 1)), (r["title"], numbers)
