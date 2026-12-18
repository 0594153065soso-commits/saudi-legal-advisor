"""اختبارات الاستشهاد: كل استشهاد يجب أن يكون لمادة موجودة، معتمدة، ونصها مطابق، ومن المكتبة فقط."""
from app import analysis, arabic, library
from app.db import q, q1

from .conftest import admin_headers, analyze, make_user, new_case

LABOR = "الشركة فصلتني بدون إشعار قبل شهرين وما صرفوا راتبي الأخير ولا مكافأة نهاية الخدمة، اشتغلت عندهم 4 سنوات"


def test_every_citation_exists_and_quote_matches(client, user):
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR, answers={"contract": "نعم", "goal": "تعويض"}))
    assert res["status"] == "answered"
    assert res["legal_texts"], "يجب أن توجد نصوص"
    cits = list(res["legal_texts"])
    for k in ("user_rights", "user_obligations", "other_rights", "other_obligations"):
        for item in res["parties"][k]:
            assert item["citations"], "كل ادعاء قانوني يجب أن يحمل استشهاداً"
            cits.extend(item["citations"])
    for c in cits:
        a = q1("SELECT a.text, a.label, a.version_id, d.current_version_id, v.review_status FROM articles a JOIN documents d ON d.id=a.document_id JOIN document_versions v ON v.id=a.version_id WHERE a.id=?", (c["article_id"],))
        assert a is not None, "المادة المذكورة يجب أن تكون موجودة"
        assert arabic.normalize(c["quote"]) in arabic.normalize(a["text"]), "النص المنقول يطابق الوثيقة"
        assert a["label"] == c["article_label"]
        assert a["review_status"] == "approved" and a["version_id"] == a["current_version_id"]
        assert c["legal_status_ar"], "حالة الوثيقة موضحة"
        assert "document_title" in c and "issuer" in c


def test_labor_case_cites_labor_domain_only(client, user):
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR))
    doms = {q1("SELECT domain_code FROM documents WHERE id=?", (lt["document_id"],))["domain_code"] for lt in res["legal_texts"]}
    assert doms == {"labor"}


def test_fabricated_citation_rejected():
    allowed = {1: {}}
    v, why = analysis.verify_citation({"article_id": 1, "quote": "نص مختلق لا يوجد في أي مادة"}, allowed)
    assert v is None and "الاقتباس" in why
    v, why = analysis.verify_citation({"article_id": 999999, "quote": "x"}, allowed)
    assert v is None


def test_citation_outside_retrieved_set_rejected():
    a = q1("SELECT a.id, a.text FROM articles a JOIN documents d ON d.current_version_id=a.version_id WHERE d.is_demo=1 AND d.doc_type!='draft' LIMIT 1")
    v, why = analysis.verify_citation({"article_id": a["id"], "quote": a["text"][:20]}, allowed={})
    assert v is None and "المسترجعة" in why


def test_draft_never_cited_as_in_force():
    d = q1("SELECT id FROM documents WHERE doc_type='draft'")
    assert d, "يوجد مشروع تجريبي"
    res = library.search_articles("اعاده مبلغ التامين للمستاجر بعد انتهاء عقد الايجار", limit=20)
    assert all(r["document_id"] != d["id"] for r in res), "المشروع لا يُسترجع للإجابة"
    a = q1("SELECT id, text FROM articles WHERE document_id=?", (d["id"],))
    v, why = analysis.verify_citation({"article_id": a["id"], "quote": a["text"][:15]}, {a["id"]: {}})
    assert v is None


def test_pending_document_not_used_until_approved(client):
    a = admin_headers(client)
    r = client.post("/api/admin/documents", json={"title": "وثيقة اختبار قيد المراجعة", "doc_type": "law", "issuer": "اختبار", "domain_code": "labor",
                                                    "text": "المادة (1): يستحق العامل بدل الزرافة الفضائية عند العمل الليلي."}, headers=a)
    assert r.status_code == 200
    did = r.json()["document_id"]
    assert all(x["document_id"] != did for x in library.search_articles("بدل الزرافه الفضائيه"))
    # المراجع الذي قدّم لا يعتمد بنفسه
    rr = client.post(f"/api/admin/versions/{r.json()['version_id']}/review", json={"approve": True}, headers=a)
    assert rr.status_code == 403
    rev, _ = make_user(client, role="reviewer")
    assert client.post(f"/api/admin/versions/{r.json()['version_id']}/review", json={"approve": True}, headers=rev).status_code == 200
    assert library.search_articles("بدل الزرافه الفضائيه")[0]["document_id"] == did


def test_disabled_document_excluded(client):
    a = admin_headers(client)
    d = q1("SELECT id FROM documents WHERE domain_code='banking' AND is_demo=1")
    client.patch(f"/api/admin/documents/{d['id']}", json={"is_enabled": 0}, headers=a)
    assert all(r["document_id"] != d["id"] for r in library.search_articles("السداد المبكر للتمويل"))
    client.patch(f"/api/admin/documents/{d['id']}", json={"is_enabled": 1}, headers=a)
    assert any(r["document_id"] == d["id"] for r in library.search_articles("السداد المبكر للتمويل"))


def test_in_force_requires_evidence(client):
    a = admin_headers(client)
    d = q1("SELECT id FROM documents WHERE is_demo=1 LIMIT 1")
    r = client.patch(f"/api/admin/documents/{d['id']}", json={"legal_status": "in_force"}, headers=a)
    assert r.status_code == 400
    r = client.post("/api/admin/documents", json={"title": "x" * 5, "doc_type": "law", "issuer": "y", "legal_status": "in_force", "text": "المادة (1): نص للاختبار فقط."}, headers=a)
    assert q1("SELECT legal_status FROM documents WHERE id=?", (r.json()["document_id"],))["legal_status"] == "unverified"


def test_official_url_must_match_source_domain(client):
    a = admin_headers(client)
    s = q1("SELECT id FROM sources WHERE allowed_domain='laws.boe.gov.sa'")
    bad = client.post("/api/admin/documents", json={"title": "نظام", "doc_type": "law", "issuer": "هيئة", "source_id": s["id"], "official_url": "https://evil.example.com/x", "text": "المادة (1): نص."}, headers=a)
    assert bad.status_code == 400
    ok = client.post("/api/admin/documents", json={"title": "نظام", "doc_type": "law", "issuer": "هيئة", "source_id": s["id"], "official_url": "https://laws.boe.gov.sa/x", "text": "المادة (1): نص آخر."}, headers=a)
    assert ok.status_code == 200


def test_answer_audit_records_sources_and_model(client, user):
    h, uid = user
    analyze(client, h, new_case(client, h, LABOR))
    row = q1("SELECT * FROM answer_audit WHERE user_id=? ORDER BY id DESC", (uid,))
    import json
    assert json.loads(row["retrieved"]) and json.loads(row["cited"]) and row["model"]
    assert LABOR not in (row["retrieved"] + row["cited"]), "لا يُخزن نص القضية في سجل التدقيق"


def test_hallucinating_provider_is_filtered(client, user, monkeypatch):
    """مزود يختلق مواد واقتباسات: يجب أن تُستبعد كلها، وإن لم يبق شيء نصرّح بعدم كفاية السند."""
    class Liar:
        name = "fake-llm"

        def generate(self, bundle):
            pid = bundle["passages"][0]["id"]
            return {"legal_texts": [{"article_id": pid, "quote": "المادة 77 تمنح العامل راتب سنتين تعويضاً", "explanation": "x"},
                                    {"article_id": 999999, "quote": "نص من الإنترنت", "explanation": "x"}],
                    "positions": {"user_rights": [{"text": "لك تعويض مضمون", "citations": [{"article_id": 999999, "quote": "x"}]}]}}
    monkeypatch.setattr(analysis, "get_provider", lambda: Liar())
    h, _ = user
    res = analyze(client, h, new_case(client, h, LABOR))
    assert res["status"] == "insufficient_sources"
    assert res["legal_texts"] == []
