"""الحصر المرحلي ومسار الجمع: لا يُسجل شيء «مستورداً» دون تنزيل فعلي، ولا اعتماد آلي، وكل فشل مسجل بسببه.
الشبكة مستبدلة بجالب اصطناعي؛ المحتوى اصطناعي وليس نصاً رسمياً."""
import hashlib

import pytest

from app import collector, legal_registry as reg, library
from app.db import q, q1, tx
from tests.conftest import admin_headers, make_user

BOE = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/"
SYNTH_HTML = ("<html><head><script>evil()</script></head><body><nav>قائمة</nav><h1>نظام اصطناعي للاختبار</h1>"
              "<p>المادة الأولى: يقصد بالعبارات الآتية المعاني المبينة أمامها.</p>"
              "<p>المادة الثانية: يسري هذا النظام على جميع العقود الاصطناعية.</p></body></html>").encode()


def fake(routes: dict):
    calls = []

    def f(url):
        calls.append(url)
        r = routes.get(url, routes.get("*"))
        if isinstance(r, Exception):
            raise r
        if r is None:
            return collector.Resp(404, b"", "text/plain")
        return r
    f.calls = calls
    return f


def add_target(title, url, sector="civil", doc_type="law", cls="binding_law"):
    with tx() as c:
        cur = c.execute("""INSERT INTO collection_targets(title, sector_code, expected_class, expected_doc_type, source_domain, official_url, origin, status)
                           VALUES (?,?,?,?,?,?,'test','pending')""", (title, sector, cls, doc_type, "laws.boe.gov.sa", url))
        return cur.lastrowid


def test_registry_seeded_and_idempotent(client):
    n_targets = q1("SELECT COUNT(*) n FROM collection_targets WHERE origin!='test'")["n"]
    n_sources = q1("SELECT COUNT(*) n FROM sources")["n"]
    assert n_targets == len(reg.TARGETS)
    assert q1("SELECT COUNT(*) n FROM legal_sectors")["n"] == len(reg.SECTORS)
    assert collector.sync_registry() == {"sectors": 0, "sources": 0, "targets": 0, "urls_filled": 0}, "إعادة المزامنة لا تكرر شيئاً"
    assert q1("SELECT COUNT(*) n FROM sources")["n"] == n_sources
    # لا رابط مخمَّن: كل رابط من هيئة الخبراء مصدره ملف التأسيس أو بحث مقيد بنطاقها أو فهرسها، وكل رابط آخر على نطاق جهته
    from urllib.parse import urlparse
    known = {reg.URL_ETRANS, reg.URL_ECOM, reg.URL_PDPL, *reg.BOE_DISCOVERED.values(),
             *(f"{reg._BOE}{guid}/1" for laws in reg.CATALOG.values() for _, guid in laws)}
    for r in q("SELECT official_url u, source_domain d FROM collection_targets WHERE official_url IS NOT NULL AND origin!='test'"):
        host = urlparse(r["u"]).hostname
        assert r["u"] in known if host == "laws.boe.gov.sa" else (host == "www.uqn.gov.sa" or host == r["d"] or host.endswith("." + r["d"])), r["u"]
    used = [t["official_url"] for t in reg.TARGETS if t["official_url"]]
    assert len(used) == len(set(used)), "رابط واحد لوثيقتين"
    assert all(u.startswith("https://laws.boe.gov.sa/") for u in reg.BOE_DISCOVERED.values())
    assert q1("SELECT COUNT(*) n FROM collection_targets WHERE official_url IS NULL AND status!='url_unknown' AND origin!='test'")["n"] == 0


def test_registry_never_creates_documents(client):
    """تسجيل اسم جهة أو هدف ليس دليلاً على الجمع: لا وثيقة رسمية تنشأ من المزامنة."""
    before = q1("SELECT COUNT(*) n FROM documents WHERE is_demo=0")["n"]
    collector.sync_registry()
    assert q1("SELECT COUNT(*) n FROM documents WHERE is_demo=0")["n"] == before


def test_demo_documents_get_a_class(client):
    assert q1("SELECT COUNT(*) n FROM documents WHERE is_demo=1 AND doc_type!='draft' AND doc_class='unclassified'")["n"] == 0


def test_successful_download_is_pending_and_unverified(client):
    url = BOE + "synthetic-ok/1"
    tid = add_target("نظام اصطناعي للاختبار 1", url)
    f = fake({"https://laws.boe.gov.sa/robots.txt": collector.Resp(200, b"User-agent: *\nDisallow: /private/\n", "text/plain"),
              url: collector.Resp(200, SYNTH_HTML, "text/html; charset=utf-8", {"final_host": "laws.boe.gov.sa"})})
    res = collector.fetch_target(tid, f)
    assert res["status"] == "downloaded", res
    assert res["sha256"] == hashlib.sha256(SYNTH_HTML).hexdigest()
    d = q1("SELECT * FROM documents WHERE id=?", (res["document_id"],))
    assert d["is_demo"] == 0 and d["legal_status"] == "unverified" and d["doc_class"] == "binding_law"
    assert d["sector_code"] == "civil" and d["collection_target_id"] == tid and d["official_url"] == url
    v = q1("SELECT * FROM document_versions WHERE id=?", (res["version_id"],))
    assert v["review_status"] == "pending", "لا اعتماد آلي"
    assert v["original_sha256"] == res["sha256"] and v["extraction_method"] == "html"
    assert "evil()" not in v["full_text"] and "قائمة" not in v["full_text"]
    assert q1("SELECT COUNT(*) n FROM articles WHERE version_id=? AND article_no>0", (v["id"],))["n"] == 2
    meta, data = library.read_original(v["id"])
    assert data == SYNTH_HTML, "الأصل محفوظ دون تعديل"
    # غير صالحة للإنتاج حتى المراجعة
    hits = library.search_articles("العقود الاصطناعية")
    assert all(h.get("document_id") != d["id"] for h in hits)


def test_rerun_same_bytes_does_not_duplicate(client):
    url1, url2 = BOE + "synthetic-dup-a/1", BOE + "synthetic-dup-b/1"
    body = SYNTH_HTML.replace("1".encode(), b"7")
    routes = {"https://laws.boe.gov.sa/robots.txt": collector.Resp(404, b""), url1: collector.Resp(200, body, "text/html"), url2: collector.Resp(200, body, "text/html")}
    a = collector.fetch_target(add_target("هدف مكرر أ", url1), fake(routes))
    n = q1("SELECT COUNT(*) n FROM documents")["n"]
    b = collector.fetch_target(add_target("هدف مكرر ب", url2), fake(routes))
    assert a["status"] == "downloaded" and b["status"] == "duplicate" and b["document_id"] == a["document_id"]
    assert q1("SELECT COUNT(*) n FROM documents")["n"] == n
    again = collector.fetch_target(q1("SELECT id FROM collection_targets WHERE title='هدف مكرر أ'")["id"], fake(routes))
    assert again["note"] == "جُمع سابقاً"


def test_network_block_is_recorded_not_imported(client):
    url = BOE + "synthetic-blocked/1"
    tid = add_target("هدف محجوب بالشبكة", url)
    n = q1("SELECT COUNT(*) n FROM documents")["n"]
    f = fake({"*": collector.FetchError("blocked_by_network", "proxy 403")})
    res = collector.fetch_target(tid, f)
    assert res["status"] == "failed"
    t = q1("SELECT * FROM collection_targets WHERE id=?", (tid,))
    assert t["status"] == "failed" and t["document_id"] is None and "blocked_by_network" in t["last_error"] and t["attempts"] == 1
    assert q1("SELECT COUNT(*) n FROM documents")["n"] == n
    assert q1("SELECT outcome FROM collection_attempts WHERE target_id=? ORDER BY id DESC", (tid,))["outcome"] == "blocked_by_network"


def test_robots_disallow_prevents_download(client):
    url = BOE + "synthetic-robots/1"
    tid = add_target("هدف يمنعه robots", url)
    f = fake({"https://laws.boe.gov.sa/robots.txt": collector.Resp(200, b"User-agent: *\nDisallow: /BoeLaws/\n"), url: collector.Resp(200, SYNTH_HTML, "text/html")})
    res = collector.fetch_target(tid, f)
    assert res["status"] == "failed" and url not in f.calls, "لا تنزيل إذا منعه robots.txt"
    assert q1("SELECT status FROM collection_targets WHERE id=?", (tid,))["status"] == "skipped_terms"


def test_unregistered_domain_and_redirect_rejected(client):
    tid = add_target("هدف بنطاق غير مسجل", "https://evil-laws.example.com/law/1")
    f = fake({"*": collector.Resp(200, SYNTH_HTML, "text/html")})
    assert collector.fetch_target(tid, f)["reason"] == "not_allowed_domain" and not f.calls
    tid2 = add_target("هدف لنطاق مشابه", "https://evilboe.gov.sa/law/1")
    assert collector.fetch_target(tid2, f)["reason"] == "not_allowed_domain"
    url = BOE + "synthetic-redirect/1"
    tid3 = add_target("هدف يحوَّل خارج النطاق", url)
    f3 = fake({"https://laws.boe.gov.sa/robots.txt": collector.Resp(404, b""), url: collector.Resp(200, SYNTH_HTML, "text/html", {"final_host": "attacker.example"})})
    assert collector.fetch_target(tid3, f3)["reason"] == "redirect_outside_domain"
    assert q1("SELECT document_id FROM collection_targets WHERE id=?", (tid3,))["document_id"] is None


def test_scanned_pdf_kept_with_poor_extraction(client):
    url = BOE + "synthetic-scan/1"
    pdf = b"%PDF-1.4\n%synthetic scanned file without text layer\n%%EOF\n"
    tid = add_target("وثيقة مصورة اصطناعية", url)
    f = fake({"https://laws.boe.gov.sa/robots.txt": collector.Resp(404, b""), url: collector.Resp(200, pdf, "application/pdf")})
    res = collector.fetch_target(tid, f)
    assert res["status"] == "downloaded" and res["extract_error"]
    v = q1("SELECT * FROM document_versions WHERE id=?", (res["version_id"],))
    assert v["extraction_quality"] == "poor" and v["original_sha256"] == hashlib.sha256(pdf).hexdigest()
    assert q1("SELECT COUNT(*) n FROM collection_attempts WHERE target_id=? AND kind='extract' AND outcome='extract_failed'", (tid,))["n"] == 1
    # لا يمكن اعتماد نص مستخرج بجودة غير «جيدة»
    rid = q1("SELECT id FROM users WHERE role='admin'")["id"]
    with pytest.raises(ValueError):
        library.review_version(res["version_id"], rid, True, "محاولة")


def test_target_without_url_is_marked_unknown(client):
    with tx() as c:
        tid = c.execute("""INSERT INTO collection_targets(title, sector_code, source_domain, origin) VALUES ('هدف بلا رابط','civil','laws.boe.gov.sa','test')""").lastrowid
    f = fake({})
    assert collector.fetch_target(tid, f)["status"] == "url_unknown" and not f.calls


def test_check_sources_records_each_result(client):
    def f(url):
        if "boe" in url:
            return collector.Resp(200, b"ok", "text/html")
        raise collector.FetchError("blocked_by_network", "proxy 403")
    res = collector.check_sources(f)
    total = q1("SELECT COUNT(*) n FROM sources")["n"]
    assert sum(res["by_result"].values()) == total
    assert q1("SELECT last_check_result r FROM sources WHERE allowed_domain='laws.boe.gov.sa'")["r"] == "reachable"
    assert q1("SELECT COUNT(*) n FROM sources WHERE last_check_result='blocked_by_network'")["n"] == total - q1(
        "SELECT COUNT(*) n FROM sources WHERE home_url LIKE '%boe%'")["n"]
    assert q1("SELECT COUNT(*) n FROM sources WHERE status='active'")["n"] == 0, "الوصول لا يغير حالة اعتماد الجهة"


def test_status_report_and_admin_endpoint(client):
    rep = collector.status_report()
    t = rep["totals"]
    assert rep["label"] == "حصر مرحلي"
    assert t["targets_downloaded"] == q1("SELECT COUNT(*) n FROM collection_targets WHERE status IN ('downloaded','duplicate')")["n"]
    assert t["official_approved"] == q1("""SELECT COUNT(*) n FROM documents d JOIN document_versions v ON v.id=d.current_version_id
                                            WHERE d.is_demo=0 AND v.review_status='approved'""")["n"]
    # ما جُمع واعتُمد يكون اعتماداً آلياً موسوماً فقط (قرار D1)، لا اعتماداً بشرياً مدعى
    collected = q1("SELECT COUNT(*) n FROM documents d JOIN document_versions v ON v.id=d.current_version_id "
                   "WHERE d.collection_target_id IS NOT NULL AND v.review_status='approved' AND d.approval_mode!='auto_official'")["n"]
    assert collected == 0, "لا شيء مما جُمع معتمد اعتماداً غير آلي"
    assert {s["code"] for s in rep["by_sector"]} == {s[0] for s in reg.SECTORS}
    a = admin_headers(client)
    r = client.get("/api/admin/collection-status", headers=a)
    assert r.status_code == 200 and r.json()["totals"]["targets"] == t["targets"]
    assert client.get("/api/admin/collection-attempts?limit=5", headers=a).status_code == 200
    h, _ = make_user(client)
    assert client.get("/api/admin/collection-status", headers=h).status_code == 403
    assert client.post("/api/admin/collection/check-sources", headers=h).status_code == 403


def test_html_to_text_keeps_article_structure():
    t = collector.html_to_text("<div><p>المادة (1): نص.</p><p>المادة (2): نص&nbsp;آخر.</p></div><style>x{}</style>".encode())
    assert "المادة (1): نص." in t and "المادة (2): نص آخر." in t and "x{}" not in t
