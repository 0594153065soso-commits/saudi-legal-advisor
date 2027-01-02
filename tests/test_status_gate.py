"""لا تدخل الإجابات إلا وثيقة ثبتت حالتها، وما لم يثبت يبقى في البحث بتنبيه (تفويض المالك 2027-01-02، النقطة 2)."""
import json

import pytest

from app import analysis, files, library, services_route, status_proof
from app.config import settings
from app.db import q, q1, rows, tx
from tests.conftest import analyze as analyze_case, new_case

TEXT = "فصلني صاحب العمل من عملي ولم يدفع أجري ومكافأة نهاية الخدمة"
KINDS = ("auto_gazette", "auto_consolidated", "auto_ocr", "human")


@pytest.fixture()
def docs(client):
    """يجعل وثائق المكتبة العامة كلها بحالة واحدة، ثم يعيدها كما كانت."""
    cols = ("approval_mode", "legal_status", "is_demo", "official_url", "status_verified_at")
    before = rows(q(f"SELECT id, {', '.join(cols)} FROM documents"))

    def put(mode, status):
        with tx() as c:
            c.execute("UPDATE documents SET approval_mode=?, legal_status=?, is_demo=0, official_url='https://official.example.gov.sa/' || id, status_verified_at='2027-01-01T00:00:00Z'", (mode, status))
        library._INDEX.invalidate()
    yield put
    with tx() as c:
        for d in before:
            c.execute(f"UPDATE documents SET {', '.join(x + '=?' for x in cols)} WHERE id=?", (*[d[x] for x in cols], d["id"]))
    library._INDEX.invalidate()


def prove(monkeypatch, *doc_ids, **change):
    """يسجل إثبات حالة لوثائق بعينها كما في app/adoptions/status.json."""
    out = []
    for i in doc_ids:
        r = q1("SELECT d.official_url, v.sha256 FROM documents d JOIN document_versions v ON v.id=d.current_version_id WHERE d.id=?", (i,))
        out.append({"url": r["official_url"], "text_sha256": r["sha256"], "original_sha256": None, "authority": "هيئة الخبراء بمجلس الوزراء",
                    "second_url": "https://laws.boe.gov.sa/BoeLaws/Laws/Search", "checked_on": "2026-12-23", "quote": "ساري"} | change)
    monkeypatch.setattr(status_proof, "ENTRIES", {e["url"]: e for e in out})


@pytest.mark.parametrize("mode", KINDS)
@pytest.mark.parametrize("strict", (False, True))
def test_unproven_document_never_enters_an_answer(docs, monkeypatch, mode, strict):
    monkeypatch.setattr(settings, "strict_sources", strict)
    docs(mode, "unverified")
    assert analysis.retrieve(TEXT, ["labor"]) == []


def test_unproven_document_cannot_be_cited_even_if_retrieved(docs):
    docs("auto_gazette", "unverified")
    a = q1("SELECT a.id, a.text, a.document_id FROM articles a JOIN documents d ON d.current_version_id=a.version_id WHERE d.org_id IS NULL LIMIT 1")
    ok, why = analysis.verify_citation({"article_id": a["id"], "quote": a["text"][:40]}, {a["id"]: {}})
    assert ok is None and "غير مؤهلة" in why


def test_unproven_document_stays_in_search_with_its_warning(docs):
    docs("auto_gazette", "unverified")
    found = analysis.search_page("مكافأة نهاية الخدمة")
    assert found and all(r["legal_status"] == "unverified" and r["approval_mode"] == "auto_gazette" for r in found)
    assert any("غير محسومة" in m for m in found[0]["match_reasons"])


def test_second_official_source_opens_the_answers(docs, monkeypatch):
    docs("auto_consolidated", "unverified")
    found = analysis.search_page("مكافأة نهاية الخدمة")
    doc = found[0]["document_id"]
    prove(monkeypatch, doc)
    got = analysis.retrieve(TEXT, ["labor"])
    assert got and {r["document_id"] for r in got} == {doc}
    assert {r["legal_status"] for r in got} == {"in_force"} and {r["approval_mode"] for r in got} == {"status_proven"}
    cit, _ = analysis.verify_citation({"article_id": got[0]["id"], "quote": got[0]["text"][:40]}, {got[0]["id"]: got[0]})
    assert cit["legal_status"] == "in_force" and not analysis.is_unsettled(cit)
    assert "هيئة الخبراء" in cit["status_proof"]["text"] and "2026-12-23" in cit["status_proof"]["text"] and cit["status_proof"]["url"].startswith("https://laws.boe.gov.sa")


def test_proof_of_one_text_does_not_cover_another(docs, monkeypatch):
    """الإثبات يخص النص الذي قورن، فإن تغيّر النص أو الملف سقط."""
    docs("auto_consolidated", "unverified")
    doc = analysis.search_page("مكافأة نهاية الخدمة")[0]["document_id"]
    prove(monkeypatch, doc, text_sha256="0" * 64)
    assert analysis.retrieve(TEXT, ["labor"]) == []


def test_proof_never_revives_a_repealed_document(docs, monkeypatch):
    docs("auto_consolidated", "unverified")
    doc = analysis.search_page("مكافأة نهاية الخدمة")[0]["document_id"]
    prove(monkeypatch, doc)
    with tx() as c:
        c.execute("UPDATE documents SET legal_status='repealed' WHERE id=?", (doc,))
    assert analysis.retrieve(TEXT, ["labor"]) == []


def test_analysis_points_to_the_held_text_instead_of_hiding_it(client, user, docs):
    h, _ = user
    docs("auto_gazette", "unverified")
    res = analyze_case(client, h, new_case(client, h, TEXT, "labor", {"role": "worker"}))
    assert res["status"] == "insufficient_sources" and res["legal_texts"] == []
    assert res["held_sources"] and "لم نتحقق" in res["held_notice"]
    assert {"document_id", "article_id", "title", "label", "official_url"} <= res["held_sources"][0].keys()


def test_settled_answer_has_no_held_notice(client, user, docs):
    h, _ = user
    docs("auto_official", "in_force")
    res = analyze_case(client, h, new_case(client, h, TEXT, "labor", {"role": "worker"}))
    assert res["status"] == "answered" and "held_notice" not in res


def test_contract_flags_use_settled_texts_only(docs):
    clause = "يحق لصاحب العمل إنهاء العقد في أي وقت دون إشعار أو تعويض للعامل ودون مكافأة نهاية الخدمة"
    docs("auto_gazette", "unverified")
    assert all(not f["related"] for f in files.flag_clauses(clause))


def test_service_route_needs_settled_basis(docs, monkeypatch):
    docs("auto_gazette", "unverified")
    a = q1("SELECT a.article_no, a.text, d.title FROM articles a JOIN documents d ON d.current_version_id=a.version_id WHERE d.org_id IS NULL AND a.article_no>0 LIMIT 1")
    monkeypatch.setitem(services_route.REFS, "t", (a["title"], a["article_no"], a["text"][:30]))
    assert services_route.resolve("t") is None
    docs("auto_official", "in_force")
    assert services_route.resolve("t")


def test_library_pages_show_the_proof(client, user, docs, monkeypatch):
    h, _ = user
    docs("auto_consolidated", "unverified")
    doc = analysis.search_page("مكافأة نهاية الخدمة")[0]["document_id"]
    prove(monkeypatch, doc)
    d = client.get(f"/api/library/documents/{doc}", headers=h).json()
    assert d["legal_status"] == "in_force" and d["approval_mode"] == "status_proven" and "هيئة الخبراء" in d["status_proof"]["text"]
    listed = {x["id"]: x for x in client.get("/api/library/documents", headers=h).json()}
    assert listed[doc]["legal_status"] == "in_force"
    assert any(x["legal_status"] == "unverified" for x in listed.values())


def test_every_shipped_proof_names_two_official_sources():
    for url, e in status_proof.ENTRIES.items():
        assert url.startswith("https://") and e["second_url"].startswith("https://") and e["second_url"] != url
        assert e["quote"] and e["checked_on"] and e["authority"] and (e["text_sha256"] or e["original_sha256"])
        assert len(e["second_sha256"]) == 64


def test_proof_ends_on_the_day_its_replacement_starts(docs, monkeypatch):
    """لائحة حلت محلها لائحة يبدأ العمل بها في تاريخ منشور: تخرج من الإجابات في ذلك اليوم وحدها."""
    docs("auto_gazette", "unverified")
    doc = analysis.search_page("مكافأة نهاية الخدمة")[0]["document_id"]
    prove(monkeypatch, doc, valid_until="2027-03-09")
    monkeypatch.setattr(status_proof, "today", lambda: "2027-03-08")
    assert doc in status_proof.proven()
    monkeypatch.setattr(status_proof, "today", lambda: "2027-03-09")
    assert doc not in status_proof.proven()


def test_recorded_proofs_are_complete_and_independent():
    """كل إثبات برابطين رسميين من جهتين مختلفتين، وبصمتين، وتاريخ، ومن غير تكرار."""
    from urllib.parse import urlsplit
    data = json.loads((status_proof.FILE).read_text("utf-8"))["documents"]
    assert data and len({e["url"] for e in data}) == len(data)
    for e in data:
        hosts = [urlsplit(e[k]).hostname.removeprefix("www.") for k in ("url", "second_url")]
        assert hosts[0] != hosts[1] and all(h.endswith((".gov.sa", "cma.org.sa")) for h in hosts), e["url"]
        assert all(len(e[k]) == 64 for k in ("text_sha256", "second_sha256")), e["url"]
        assert e["quote"] and e["authority"] and "2026-12-01" < e["checked_on"] < "2027-12-31"


def test_saved_report_says_when_its_basis_is_no_longer_settled(docs, client, user):
    """تقرير حُفظ ثم سقط إثبات وثيقته: يُعرض بتنبيه، ولا يُنشأ له رابط مشاركة، والرابط السابق يحمل التنبيه."""
    docs("auto_consolidated", "in_force")
    h, _ = user
    aid = analyze_case(client, h, new_case(client, h, TEXT, "labor", {"role": "worker"}))["analysis_id"]
    assert "outdated_notice" not in client.get(f"/api/analyses/{aid}", headers=h).json()["result"]
    token = client.post(f"/api/analyses/{aid}/share", headers=h).json()["token"]
    docs("auto_consolidated", "unverified")
    assert "أعد التحليل" in client.get(f"/api/analyses/{aid}", headers=h).json()["result"]["outdated_notice"]
    assert "أعد التحليل" in client.get(f"/api/shared/{token}").json()["result"]["outdated_notice"]
    assert client.post(f"/api/analyses/{aid}/share", headers=h).status_code == 409


def test_organisation_policy_is_not_called_an_unused_official_text(docs):
    docs("auto_gazette", "unverified")
    doc = analysis.held_sources(TEXT, ["labor"])[0]["document_id"]
    with tx() as c:
        org = c.execute("INSERT INTO organizations(name, kind) VALUES ('شركة', 'company')").lastrowid
        c.execute("UPDATE documents SET org_id=? WHERE id=?", (org, doc))
    library._INDEX.invalidate()
    try:
        assert doc in {r["document_id"] for r in analysis.retrieve(TEXT, ["labor"], org)}
        assert doc not in {h["document_id"] for h in analysis.held_sources(TEXT, ["labor"], org)}
    finally:
        with tx() as c:
            c.execute("UPDATE documents SET org_id=NULL WHERE id=?", (doc,))
            c.execute("DELETE FROM organizations WHERE id=?", (org,))


def test_same_file_with_changed_text_loses_its_proof(docs, monkeypatch):
    docs("auto_consolidated", "unverified")
    doc = analysis.search_page("مكافأة نهاية الخدمة")[0]["document_id"]
    with tx() as c:
        c.execute("UPDATE document_versions SET original_sha256='f' WHERE id=(SELECT current_version_id FROM documents WHERE id=?)", (doc,))
    try:
        prove(monkeypatch, doc, text_sha256="0" * 64, original_sha256="f")
        assert doc not in status_proof.proven()
    finally:
        with tx() as c:
            c.execute("UPDATE document_versions SET original_sha256=NULL WHERE original_sha256='f'")
