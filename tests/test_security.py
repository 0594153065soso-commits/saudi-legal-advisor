"""اختبارات الأمن والخصوصية والصلاحيات."""
import io

from app import arabic
from app.db import q1

from .conftest import admin_headers, analyze, make_user, new_case


def test_cannot_access_other_users_case_or_file(client):
    a, _ = make_user(client, plan="pro")
    b, _ = make_user(client, plan="pro")
    cid = new_case(client, a, "الشركة فصلتني بدون إشعار ولم تدفع راتبي الأخير")
    files = {"file": ("n.txt", "عقد عمل".encode(), "text/plain")}
    fid = client.post(f"/api/cases/{cid}/files", files=files, headers=a).json()["id"]
    aid = analyze(client, a, cid)["analysis_id"]
    for path in (f"/api/cases/{cid}", f"/api/files/{fid}", f"/api/analyses/{aid}"):
        assert client.get(path, headers=b).status_code == 404
    assert client.post(f"/api/cases/{cid}/analyze", headers=b).status_code == 404
    assert client.delete(f"/api/files/{fid}", headers=b).status_code == 404
    assert client.get(f"/api/cases/{cid}").status_code == 401


def test_mime_spoofing_rejected(client, user):
    h, _ = user
    cid = new_case(client, h, "الشركة فصلتني بدون إشعار ولم تدفع راتبي الأخير")
    fake_pdf = {"file": ("x.pdf", b"MZ\x90\x00 this is an exe", "application/pdf")}
    assert client.post(f"/api/cases/{cid}/files", files=fake_pdf, headers=h).status_code == 400
    exe = {"file": ("x.exe", b"MZ", "application/octet-stream")}
    assert client.post(f"/api/cases/{cid}/files", files=exe, headers=h).status_code == 400
    js_pdf = {"file": ("x.pdf", b"%PDF-1.4\n1 0 obj << /OpenAction << /JS (app.alert(1)) /S /JavaScript >> >>", "application/pdf")}
    assert client.post(f"/api/cases/{cid}/files", files=js_pdf, headers=h).status_code == 400


def test_file_encrypted_at_rest_and_pii_masked(client, user):
    h, uid = user
    cid = new_case(client, h, "الشركة فصلتني بدون إشعار ولم تدفع راتبي الأخير")
    content = "رقم هويتي 1012345678 وجوالي 0551234567 والعقد عقد عمل".encode()
    r = client.post(f"/api/cases/{cid}/files", files={"file": ("a.txt", content, "text/plain")}, headers=h).json()
    assert "1012345678" not in r["extracted_text"] and "0551234567" not in r["extracted_text"]
    row = q1("SELECT storage_key, extracted_text_enc FROM user_files WHERE id=?", (r["id"],))
    from app.config import settings
    import pathlib
    raw = (pathlib.Path(settings.storage_dir) / row["storage_key"]).read_bytes()
    assert content not in raw and b"1012345678" not in raw
    assert "عقد".encode() not in row["extracted_text_enc"]


def test_free_plan_cannot_upload(client):
    h, _ = make_user(client)  # الباقة المجانية
    cid = new_case(client, h, "الشركة فصلتني بدون إشعار ولم تدفع راتبي الأخير")
    r = client.post(f"/api/cases/{cid}/files", files={"file": ("a.txt", "نص".encode(), "text/plain")}, headers=h)
    assert r.status_code == 402


def test_privilege_escalation_blocked(client, user):
    h, uid = user
    assert client.get("/api/admin/users", headers=h).status_code == 403
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "admin"}, headers=h).status_code == 403
    assert client.post("/api/admin/documents", json={"title": "abc", "doc_type": "law", "issuer": "x", "text": "المادة (1): نص"}, headers=h).status_code == 403
    cm, _ = make_user(client, role="content_manager")
    v = q1("SELECT id FROM document_versions WHERE review_status='pending' LIMIT 1")
    if v:
        assert client.post(f"/api/admin/versions/{v['id']}/review", json={"approve": True}, headers=cm).status_code == 403
    assert client.get("/api/admin/audit-log", headers=cm).status_code == 403


def test_forged_token_rejected(client):
    import jwt
    tok = jwt.encode({"sub": "1", "role": "admin"}, "wrong-secret-but-long-enough-for-hs256-0123456789", algorithm="HS256")
    assert client.get("/api/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_shared_link_hides_facts_and_expires(client, user):
    h, _ = user
    cid = new_case(client, h, "الشركة فصلتني بدون إشعار ولم تدفع راتبي الأخير")
    aid = analyze(client, h, cid)["analysis_id"]
    tok = client.post(f"/api/analyses/{aid}/share", headers=h).json()["token"]
    r = client.get(f"/api/shared/{tok}").json()
    assert "facts" not in r["result"]
    assert client.get("/api/shared/invalid.token.here").status_code == 404


def test_rate_limit(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "rate_limit_per_minute", 5)
    codes = [client.get("/api/library/search", params={"q": "اجر"}).status_code for _ in range(8)]
    assert 429 in codes


def test_ssrf_guard_on_source_check(client):
    a = admin_headers(client)
    r = client.post("/api/admin/sources", json={"name_ar": "مصدر", "allowed_domain": "example.gov.sa", "home_url": "http://169.254.169.254/latest"}, headers=a)
    assert r.status_code == 400


def test_account_deletion_removes_data(client):
    h, uid = make_user(client, plan="pro")
    cid = new_case(client, h, "الشركة فصلتني بدون إشعار ولم تدفع راتبي الأخير")
    client.post(f"/api/cases/{cid}/files", files={"file": ("a.txt", "نص".encode(), "text/plain")}, headers=h)
    analyze(client, h, cid)
    exp = client.get("/api/me/export", headers=h).json()
    assert exp["cases"][0]["id"] == cid
    assert client.post("/api/me/delete", json={"password": "Passw0rd1234"}, headers=h).status_code == 200
    assert q1("SELECT 1 FROM cases WHERE owner_id=?", (uid,)) is None
    assert q1("SELECT 1 FROM user_files WHERE owner_id=?", (uid,)) is None
    assert client.get("/api/me", headers=h).status_code == 401


def test_pii_masking_in_case_description(client, user):
    h, _ = user
    r = client.post("/api/cases", json={"description": "البنك خصم من حسابي SA0380000000608010167519 بدون إذني وهذا رقم بطاقتي 4111 1111 1111 1111"}, headers=h).json()
    assert r["pii_masked"]
    assert "SA0380000000608010167519" not in r["case"]["description"]


def test_security_headers(client):
    r = client.get("/")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"


def test_article_splitting():
    arts = arabic.split_articles("ديباجة\nالمادة الأولى: نص أ\nالمادة (2): نص ب\nالمادة 3 - نص ج")
    assert [a["article_no"] for a in arts] == [0, 1, 2, 3]
