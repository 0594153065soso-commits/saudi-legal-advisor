"""قرار المالك D1: اعتماد آلي لما يُجمع من مصدر حكومي رسمي بشروط صارمة، ووسمه بأنه لم يراجعه محامٍ.
وحزمة الجمع القابلة للنقل. الشبكة مستبدلة بجالب اصطناعي، والنصوص اصطناعية وليست نصوصاً رسمية."""
import hashlib
import io
import json
import zipfile

import pytest

from app import auto_approval, bundle, collector, library
from app.config import settings
from app.db import q1, tx
from tests.conftest import make_user
from tests.test_collection import add_target, fake

BOE = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/"
ROBOTS = ("https://laws.boe.gov.sa/robots.txt", collector.Resp(200, b"User-agent: *\nDisallow: /private/\n", "text/plain"))
ARTS = "".join(f"<p>المادة ({i}): نص اصطناعي للاختبار يبين حكماً تنظيمياً للعقود الاصطناعية بين الطرفين رقم {i} ولا يمثل نصاً رسمياً.</p>" for i in range(1, 7))


@pytest.fixture(autouse=True)
def _isolate(client):
    """قاعدة الاختبار مشتركة بين الملفات: تُوقف الوثائق الاصطناعية المعتمدة هنا بعد كل اختبار حتى لا تؤثر في عدادات غيره."""
    yield
    with tx() as c:
        c.execute("UPDATE documents SET is_enabled=0 WHERE approval_mode='auto_official' AND title LIKE 'نظام اصطناعي%'")
    library._INDEX.invalidate()


def page(status_line="الحالة: ساري", body=ARTS, title="نظام اصطناعي"):
    return f"<html><body><h1>{title}</h1><div>{status_line}</div>{body}</body></html>".encode()


def run(title, html, sector="real_estate"):
    html = html.replace(b"<body>", f"<body><p>{title}</p>".encode(), 1)  # محتوى فريد لكل حالة حتى لا يُعد مكرراً بالبصمة
    url = BOE + hashlib.md5(title.encode()).hexdigest() + "/1"
    tid = add_target(title, url, sector=sector)
    f = fake({ROBOTS[0]: ROBOTS[1], url: collector.Resp(200, html, "text/html; charset=utf-8", {"final_host": "laws.boe.gov.sa"})})
    return url, tid, collector.fetch_target(tid, f)


def test_parse_official_status():
    assert auto_approval.parse_official_status("الاسم: نظام\nالحالة : ساري\n")[0] == "in_force"
    assert auto_approval.parse_official_status("الحالة: معدل")[0] == "amended"
    assert auto_approval.parse_official_status("الحالة: ملغى")[0] == "repealed"
    assert auto_approval.parse_official_status("هذا النص ساري")[0] is None, "كلمة «ساري» وحدها بلا تسمية الحالة لا تكفي"
    assert auto_approval.parse_official_status("الحالة: ساري ... الحالة: ملغى")[0] is None, "التعارض لا يُحسم آلياً"


def test_official_page_is_auto_approved_and_labelled(client):
    url, tid, res = run("نظام اصطناعي للاعتماد الآلي 1", page())
    assert res["status"] == "downloaded" and res["auto_approved"], res
    d = q1("SELECT * FROM documents WHERE id=?", (res["document_id"],))
    v = q1("SELECT * FROM document_versions WHERE id=?", (res["version_id"],))
    sysu = q1("SELECT * FROM users WHERE id=?", (v["reviewed_by"],))
    assert v["review_status"] == "approved" and d["current_version_id"] == v["id"]
    assert d["approval_mode"] == "auto_official" and d["acquired_via"] == "direct"
    assert d["legal_status"] == "in_force" and d["status_verified_at"] and url in d["status_evidence"]
    # لا يُسجَّل اعتماد آلي على أنه مراجعة بشرية
    assert sysu["email"] == auto_approval.SYSTEM_EMAIL and sysu["is_active"] == 0
    assert "لم يراجعه محامٍ" in v["review_notes"] and d["last_internal_review_at"] is None
    assert "لم يطابقه إنسان" in v["extraction_notes"]
    assert json.loads(v["auto_checks"])["official_status"]["ok"]
    assert "معتمدة آلياً" in q1("SELECT auto_result FROM collection_targets WHERE id=?", (tid,))["auto_result"]
    sv = q1("SELECT * FROM source_verifications WHERE document_id=?", (d["id"],))
    assert sv["checked_by"] == sysu["id"] and "لم يراجعه إنسان" in sv["notes"]


def test_system_account_cannot_log_in(client):
    auto_approval.system_user_id()
    r = client.post("/api/auth/login", json={"email": auto_approval.SYSTEM_EMAIL, "password": "anything123"})
    assert r.status_code in (400, 401, 403)


def test_auto_approved_text_is_eligible_in_strict_mode_and_cited_with_label(client, monkeypatch):
    _, _, res = run("نظام اصطناعي للاعتماد الآلي 2", page(body=ARTS.replace("العقود الاصطناعية", "عقود الزرافات الاصطناعية")))
    assert res["auto_approved"]
    monkeypatch.setattr(settings, "strict_sources", True)
    hits = library.search_articles("عقود الزرافات الاصطناعية", limit=5)
    mine = [h for h in hits if h["document_id"] == res["document_id"]]
    assert mine and mine[0]["approval_mode"] == "auto_official"
    from app.analysis import verify_citation
    a = mine[0]
    cit, err = verify_citation({"article_id": a["id"], "quote": a["text"][:40]}, {a["id"]: a})
    assert err is None and cit["approval_label"] == auto_approval.AUTO_LABEL and cit["official_url"]
    h, _ = make_user(client)
    r = client.get("/api/library/search", params={"q": "عقود الزرافات الاصطناعية"}, headers=h)
    assert r.status_code == 200, r.text
    assert any(x.get("approval_mode") == "auto_official" for x in r.json()["results"])


@pytest.mark.parametrize("label,html,reason", [
    ("بلا حالة", page(status_line=""), "لم تُقرأ حالة النفاذ"),
    ("ملغى", page(status_line="الحالة: ملغى"), "ملغاة"),
    ("قصير", page(body="<p>المادة (1): نص.</p>"), "length"),
    ("بلا مواد", page(body="<p>" + "نص اصطناعي طويل بلا مواد مرقمة " * 30 + "</p>"), "articles"),
    ("ليس عربياً", page(body="".join(f"<p>المادة ({i}): " + "synthetic english text only " * 12 + "</p>" for i in range(1, 6))), "arabic"),
])
def test_failed_checks_stay_pending_with_reason(client, label, html, reason):
    _, tid, res = run(f"نظام اصطناعي فاشل {label}", html)
    assert res["status"] == "downloaded" and not res["auto_approved"]
    assert any(reason in r for r in res["auto_reasons"]), res["auto_reasons"]
    v = q1("SELECT * FROM document_versions WHERE id=?", (res["version_id"],))
    assert v["review_status"] == "pending" and v["reviewed_by"] is None
    assert q1("SELECT auto_result FROM collection_targets WHERE id=?", (tid,))["auto_result"].startswith("قيد المراجعة")
    if label == "ملغى":
        assert q1("SELECT legal_status FROM documents WHERE id=?", (res["document_id"],))["legal_status"] == "repealed"


def test_policy_off_keeps_everything_pending(client, monkeypatch):
    monkeypatch.setattr(settings, "auto_approval_policy", "off")
    _, _, res = run("نظام اصطناعي والسياسة معطلة", page())
    assert not res["auto_approved"] and any("غير مفعلة" in r for r in res["auto_reasons"])


def test_non_official_source_kind_is_not_auto_approved(client):
    with tx() as c:
        c.execute("UPDATE sources SET source_kind='commercial' WHERE allowed_domain='laws.boe.gov.sa'")
    try:
        _, _, res = run("نظام اصطناعي من جهة غير رسمية", page())
        assert not res["auto_approved"] and any("ليس حكومياً" in r for r in res["auto_reasons"])
    finally:
        with tx() as c:
            c.execute("UPDATE sources SET source_kind='legislative' WHERE allowed_domain='laws.boe.gov.sa'")


def test_manual_entry_is_never_auto_approved(client):
    """الإدخال اليدوي لا يمر بالاعتماد الآلي حتى لو ادعى أنه من مصدر رسمي."""
    created = library.create_document({"title": "إدخال يدوي اصطناعي", "doc_type": "law", "issuer": "x", "domain_code": "real_estate",
                                       "legal_status": "in_force", "official_url": BOE + "manual/1", "is_demo": 0}, ARTS, None)
    v = q1("SELECT review_status FROM document_versions WHERE id=?", (created["version_id"],))
    d = q1("SELECT approval_mode, legal_status FROM documents WHERE id=?", (created["document_id"],))
    assert v["review_status"] == "pending" and d["approval_mode"] == "human" and d["legal_status"] == "unverified"


def test_bundle_record_then_import_runs_same_pipeline(client, tmp_path):
    html = page(title="نظام اصطناعي عبر الحزمة")
    url = BOE + "bundle-ok/1"
    inner = fake({ROBOTS[0]: ROBOTS[1], url: collector.Resp(200, html, "text/html", {"final_host": "laws.boe.gov.sa"})})
    rec = bundle.RecordingFetcher(tmp_path / "b", inner)
    assert rec(ROBOTS[0]).status == 200 and rec(url).content == html
    man = json.loads((tmp_path / "b" / "manifest.json").read_text(encoding="utf-8"))
    assert man["entries"][url]["sha256"] == hashlib.sha256(html).hexdigest()
    # الاستيراد من مجلد مضغوط
    zp = tmp_path / "b.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for p in (tmp_path / "b").rglob("*"):
            if p.is_file():
                z.write(p, "bundle/" + p.relative_to(tmp_path / "b").as_posix())
    tid = add_target("نظام اصطناعي عبر الحزمة", url)
    res = collector.fetch_target(tid, bundle.ReplayFetcher(zp), acquired_via="bundle")
    assert res["status"] == "downloaded" and res["auto_approved"], res
    d = q1("SELECT acquired_via, approval_mode FROM documents WHERE id=?", (res["document_id"],))
    assert d["acquired_via"] == "bundle" and d["approval_mode"] == "auto_official"
    att = q1("SELECT detail FROM collection_attempts WHERE target_id=? AND kind='download'", (tid,))
    assert "حزمة جمع" in att["detail"]


def test_bundle_rejects_tampered_file_and_unknown_urls(client, tmp_path):
    url = BOE + "bundle-tamper/1"
    inner = fake({url: collector.Resp(200, page(), "text/html", {"final_host": "laws.boe.gov.sa"})})
    rec = bundle.RecordingFetcher(tmp_path, inner)
    rec(url)
    sha = rec.manifest["entries"][url]["sha256"]
    (tmp_path / "files" / sha).write_bytes(page(status_line="الحالة: ساري", title="نص معدَّل بعد التسجيل"))
    rp = bundle.ReplayFetcher(tmp_path)
    with pytest.raises(collector.FetchError) as e:
        rp(url)
    assert e.value.outcome == "bundle_integrity"
    with pytest.raises(collector.FetchError) as e:
        rp(BOE + "not-recorded/1")
    assert e.value.outcome == "not_in_bundle"


def test_bundle_zip_rejects_unexpected_paths(tmp_path):
    zp = tmp_path / "evil.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({"format": bundle.FORMAT, "entries": {}}))
        z.writestr("../../etc/x", "x")
    with pytest.raises(ValueError):
        bundle.ReplayFetcher(zp)


def test_bundle_zip_ignores_its_index_files(tmp_path):
    zp = tmp_path / "b.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({"format": bundle.FORMAT, "entries": {}}))
        for name in bundle.INDEX_FILES:
            z.writestr(name, "{}")
    assert bundle.ReplayFetcher(zp)


def test_record_urls_follows_own_pdfs_only_and_resumes(client, tmp_path):
    base = "https://mc.gov.sa/ar/"
    body = ('<html><body><a href="/files/a b.pdf">1</a><a href="https://mc.gov.sa/files/c.pdf?v=1">2</a>'
            '<a href="https://example.com/x.pdf">3</a></body></html>').encode()
    calls = []

    def inner(url):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return collector.Resp(200, b"User-agent: *\nDisallow: /private/", "text/plain", {})
        if url.endswith("/missing"):
            return collector.Resp(404, b"no", "text/html", {})
        return collector.Resp(200, b"%PDF-1.7" if ".pdf" in url else body, "text/html", {"final_host": "mc.gov.sa"})

    urls = [base + "page", base + "missing", "https://mc.gov.sa/private/x", "https://example.com/y"]
    st = bundle.record_urls(urls, tmp_path / "r", inner, delay=0)
    assert st["recorded"] == 3 and st["pdfs"] == 2 and "https://mc.gov.sa/files/a%20b.pdf" in calls
    assert {f[1] for f in st["failed"]} == {"HTTP 404", "robots", "not_allowed_domain"}
    assert not any("example.com" in c or "private/x" in c for c in calls)
    before = len(calls)
    again = bundle.record_urls(urls[:1], tmp_path / "r", inner, delay=0)  # استئناف: لا يُعاد طلب المسجل
    assert again["recorded"] == 0 and again["already"] == 3 and len(calls) == before
