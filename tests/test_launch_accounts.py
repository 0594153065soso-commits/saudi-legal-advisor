"""الحسابات والخصوصية قبل الإطلاق: القفل، تغيير كلمة المرور، إبطال الجلسات، حذف الحساب، المشاركة، حدود الطلبات."""
import json

import pytest

from app import files as filesvc
from app import security
from app.config import settings
from app.db import q1, tx
from tests.conftest import admin_headers, analyze, make_user, new_case

PW = "Passw0rd1234"


def _email(uid):
    return q1("SELECT email FROM users WHERE id=?", (uid,))["email"]


def _login(client, email, pw=PW):
    return client.post("/api/auth/login", json={"email": email, "password": pw})


@pytest.mark.parametrize("known", [True, False])
def test_repeated_wrong_passwords_lock_the_address_even_if_unknown(client, known):
    email = _email(make_user(client)[1]) if known else "nobody@test.local"
    for _ in range(security.MAX_LOGIN_FAILURES):
        assert _login(client, email, "wrong-pass-1").status_code == 401
    assert _login(client, email, PW).status_code == 429


def test_lock_expires_and_success_clears_failures(client, monkeypatch):
    email = _email(make_user(client)[1])
    for _ in range(security.MAX_LOGIN_FAILURES):
        _login(client, email, "wrong-pass-1")
    now = security.time.time()
    monkeypatch.setattr(security.time, "time", lambda: now + security.LOGIN_LOCK_SECONDS + 1)
    assert _login(client, email).status_code == 200
    assert _login(client, email, "wrong-pass-1").status_code == 401
    assert _login(client, email).status_code == 200


def test_unknown_address_costs_a_password_check(client, monkeypatch):
    calls = []
    real = security.verify_password
    monkeypatch.setattr("app.routers.auth.verify_password", lambda *a: calls.append(1) or real(*a))
    _login(client, "ghost@test.local")
    assert calls, "زمن الرد يجب ألا يكشف وجود البريد"


def test_change_password_ends_other_sessions(client):
    h, uid = make_user(client)
    other = {"Authorization": "Bearer " + _login(client, _email(uid)).json()["token"]}
    assert client.post("/api/me/password", json={"current_password": "wrong", "new_password": "NewPassw0rd99"}, headers=h).status_code == 401
    assert client.post("/api/me/password", json={"current_password": PW, "new_password": "short1"}, headers=h).status_code == 400
    r = client.post("/api/me/password", json={"current_password": PW, "new_password": "NewPassw0rd99"}, headers=h)
    assert r.status_code == 200
    assert client.get("/api/me", headers=other).status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Bearer " + r.json()["token"]}).status_code == 200
    assert _login(client, _email(uid)).status_code == 401
    assert _login(client, _email(uid), "NewPassw0rd99").status_code == 200


def test_logout_everywhere(client):
    h, _ = make_user(client)
    assert client.post("/api/me/logout-all", headers=h).status_code == 200
    assert client.get("/api/me", headers=h).status_code == 401


def test_admin_reset_gives_a_temporary_password_that_must_be_changed(client):
    h, uid = make_user(client)
    assert client.post(f"/api/admin/users/{uid}/reset-password", headers=h).status_code == 403
    r = client.post(f"/api/admin/users/{uid}/reset-password", headers=admin_headers(client))
    assert r.status_code == 200
    temp = r.json()["temporary_password"]
    assert temp not in json.dumps([dict(x) for x in [q1("SELECT * FROM audit_log ORDER BY id DESC LIMIT 1")]])
    assert client.get("/api/me", headers=h).status_code == 401, "الجلسات السابقة تنتهي"
    n = {"Authorization": "Bearer " + _login(client, _email(uid), temp).json()["token"]}
    assert client.get("/api/me", headers=n).json()["user"]["must_change_password"] is True
    assert client.get("/api/cases", headers=n).status_code == 403
    t = client.post("/api/me/password", json={"current_password": temp, "new_password": "Another1Pass"}, headers=n).json()["token"]
    assert client.get("/api/cases", headers={"Authorization": f"Bearer {t}"}).status_code == 200


def test_deleting_the_account_needs_the_password(client):
    h, _ = make_user(client)
    assert client.post("/api/me/delete", json={"password": "wrong"}, headers=h).status_code == 401
    assert client.post("/api/me/delete", json={"password": PW}, headers=h).status_code == 200
    assert client.get("/api/me", headers=h).status_code == 401


def test_staff_account_with_recorded_work_can_be_deleted_and_work_stays(client):
    h, uid = make_user(client, role="reviewer")
    doc = client.post("/api/admin/documents", headers=h, json={"title": "وثيقة اختبار الحذف", "doc_type": "law", "issuer": "جهة", "text": "المادة (1): نص للاختبار فقط."}).json()["document_id"]
    with tx() as c:
        c.execute("UPDATE documents SET entered_by=?, status_verified_by=? WHERE id=?", (uid, uid, doc))
        c.execute("INSERT INTO source_verifications(document_id, checked_by, matches, notes) VALUES (?,?,1,'اختبار')", (doc, uid))
    assert client.post("/api/me/delete", json={"password": PW}, headers=h).status_code == 200
    assert q1("SELECT entered_by FROM documents WHERE id=?", (doc,))["entered_by"] is None


def test_last_admin_cannot_delete_itself(client):
    r = client.post("/api/me/delete", json={"password": "AdminPass123"}, headers=admin_headers(client))
    assert r.status_code == 409


def test_files_survive_when_account_deletion_fails(client, user, monkeypatch):
    h, uid = user
    cid = new_case(client, h, "صاحب العمل لم يدفع راتبي منذ شهرين كاملين")
    client.post(f"/api/cases/{cid}/files", headers=h, files={"file": ("a.txt", "نص المستند".encode())})
    removed = []
    monkeypatch.setattr(filesvc, "delete_user_dir", lambda u: removed.append(u))
    with tx() as c:
        c.execute("CREATE TEMP TRIGGER stop_delete BEFORE DELETE ON users BEGIN SELECT RAISE(ABORT, 'x'); END")
    try:
        with pytest.raises(Exception):
            client.post("/api/me/delete", json={"password": PW}, headers=h)
    finally:
        with tx() as c:
            c.execute("DROP TRIGGER stop_delete")
    assert not removed and client.get(f"/api/cases/{cid}", headers=h).json()["files"]


SECRET = "ناصر العتيبي"


def test_shared_report_has_nothing_the_user_wrote(client, user):
    h, _ = user
    cid = new_case(client, h, f"صاحب العمل {SECRET} فصلني من العمل دون سبب ولم يدفع راتبي", "labor",
                   {k: SECRET for k in ("contract", "contract_type", "duration", "evidence", "docs", "dates", "date", "notice")})
    aid = analyze(client, h, cid)["analysis_id"]
    assert SECRET in client.get(f"/api/analyses/{aid}", headers=h).text
    tok = client.post(f"/api/analyses/{aid}/share", headers=h).json()["token"]
    r = client.get(f"/api/shared/{tok}")
    assert r.status_code == 200 and r.json()["result"]["legal_texts"]
    assert SECRET not in r.text
    assert not {"facts", "strengths", "weaknesses", "unknowns", "unknowns_detail"} & set(r.json()["result"])


def test_share_links_can_be_revoked(client, user):
    h, _ = user
    aid = analyze(client, h, new_case(client, h, "صاحب العمل لم يدفع راتبي منذ شهرين كاملين", "labor"))["analysis_id"]
    tok = client.post(f"/api/analyses/{aid}/share", headers=h).json()["token"]
    other, _ = make_user(client)
    assert client.delete(f"/api/analyses/{aid}/share", headers=other).status_code == 404
    assert client.delete(f"/api/analyses/{aid}/share", headers=h).status_code == 200
    assert client.get(f"/api/shared/{tok}").status_code == 404
    new = client.post(f"/api/analyses/{aid}/share", headers=h).json()["token"]
    assert client.get(f"/api/shared/{new}").status_code == 200


def test_case_title_hides_personal_numbers(client, user):
    h, _ = user
    r = client.post("/api/cases", headers=h, json={"description": "صاحب العمل لم يدفع راتبي منذ شهرين", "title": "قضية 0551234567"})
    assert "0551234567" not in r.text


def test_private_document_versions_are_not_comparable_by_others(client):
    a = admin_headers(client)
    org = client.post("/api/admin/organizations", json={"name": "شركة", "kind": "company"}, headers=a).json()["id"]
    r = client.post("/api/admin/documents", headers=a, json={"title": "لائحة داخلية سرية", "doc_type": "law", "issuer": "شركة", "text": "المادة (1): سر داخلي."}).json()
    with tx() as c:
        c.execute("UPDATE documents SET org_id=?, current_version_id=? WHERE id=?", (org, r["version_id"], r["document_id"]))
        c.execute("UPDATE document_versions SET review_status='approved' WHERE id=?", (r["version_id"],))
    url = f"/api/library/documents/{r['document_id']}/diff?old={r['version_id']}&new={r['version_id']}"
    assert client.get(url).status_code == 404
    h, uid = make_user(client)
    assert client.get(url, headers=h).status_code == 404
    client.patch(f"/api/admin/users/{uid}", json={"org_id": org}, headers=a)
    assert client.get(url, headers=h).status_code == 200


def test_only_approvers_change_legal_status_or_record_repeal(client):
    m, _ = make_user(client, role="content_manager")
    rv, _ = make_user(client, role="reviewer")
    ids = [client.post("/api/admin/documents", headers=m, json={"title": f"وثيقة حالة {i}", "doc_type": "law", "issuer": "جهة", "text": "المادة (1): نص للاختبار فقط."}).json()["document_id"] for i in (1, 2)]
    assert client.patch(f"/api/admin/documents/{ids[0]}", json={"legal_status": "repealed"}, headers=m).status_code == 403
    assert client.patch(f"/api/admin/documents/{ids[0]}", json={"keywords": "اختبار"}, headers=m).status_code == 200
    for rel in ("repeals", "amends"):
        assert client.post(f"/api/admin/documents/{ids[0]}/links", json={"to_document_id": ids[1], "relation": rel}, headers=m).status_code == 403
    assert client.post(f"/api/admin/documents/{ids[0]}/links", json={"to_document_id": ids[0], "relation": "repeals"}, headers=rv).status_code == 400
    assert client.post(f"/api/admin/documents/{ids[0]}/links", json={"to_document_id": ids[1], "relation": "repeals"}, headers=rv).status_code == 200


@pytest.mark.parametrize("meta", ["{", "[]", '{"title": "x"}'])
def test_bad_upload_metadata_is_a_clear_error(client, meta):
    r = client.post("/api/admin/documents/upload", headers=admin_headers(client), data={"meta": meta}, files={"file": ("a.txt", "المادة (1): نص".encode())})
    assert r.status_code == 400


def test_oversized_requests_are_refused_before_processing(client, user):
    h, _ = user
    assert client.post("/api/cases", headers=h, content=b"x" * (2 * 1024 * 1024)).status_code == 413
    chunks = (b"x" * 65536 for _ in range(40))
    assert client.post("/api/cases", headers=h, content=chunks).status_code == 413


def test_comparing_texts_is_bounded(client):
    h, _ = make_user(client, role="pro")
    many = "\n".join(str(i) for i in range(9000))
    assert client.post("/api/compare/texts", json={"left_text": many, "right_text": "نص"}, headers=h).status_code == 400
    assert client.post("/api/compare/texts", json={"left_text": "أول", "right_text": "ثان"}, headers=h).status_code == 200


def test_production_headers_and_docs(monkeypatch, client):
    from app.config import Settings
    for k, v in {"APP_ENV": "production", "JWT_SECRET": "k" * 40, "FILE_ENCRYPTION_KEY": settings.file_encryption_key}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("API_DOCS", raising=False)
    assert Settings().api_docs is False
    assert "strict-transport-security" not in client.get("/api/health").headers
    monkeypatch.setattr(settings, "env", "production")
    assert "max-age" in client.get("/api/health").headers["strict-transport-security"]


def test_health_reports_a_broken_database(client, monkeypatch):
    assert client.get("/api/health").json()["ok"] is True

    def broken(*a):
        raise RuntimeError("x")
    monkeypatch.setattr("app.main.db.q1", broken)
    assert client.get("/api/health").status_code == 503


def test_memory_rate_limiter_forgets_old_addresses(monkeypatch):
    from types import SimpleNamespace as N
    now = [1000.0]
    monkeypatch.setattr(security.time, "time", lambda: now[0])
    for i in range(3000):
        security.rate_limit(N(url=N(path="/api/x"), client=N(host=f"h{i}")))
    now[0] += 600
    security.rate_limit(N(url=N(path="/api/x"), client=N(host="last")))
    assert len(security._hits) < 10


def test_expired_uploads_are_purged_and_others_stay(client, user):
    h, _ = user
    cid = new_case(client, h, "صاحب العمل لم يدفع راتبي منذ شهرين كاملين")
    ids = [client.post(f"/api/cases/{cid}/files", headers=h, files={"file": (n, "نص".encode())}).json()["id"] for n in ("a.txt", "b.txt")]
    with tx() as c:
        c.execute("UPDATE user_files SET retention_until='2020-01-01' WHERE id=?", (ids[0],))
    assert filesvc.purge_expired() >= 1
    assert client.get(f"/api/files/{ids[0]}", headers=h).status_code == 404
    assert client.get(f"/api/files/{ids[1]}", headers=h).status_code == 200


def test_a_plan_that_includes_comparison_opens_it(client):
    free, _ = make_user(client)
    paid, _ = make_user(client, plan="pro")
    assert client.post("/api/compare/texts", json={"left_text": "أ", "right_text": "ب"}, headers=free).status_code == 403
    assert client.post("/api/compare/texts", json={"left_text": "أ", "right_text": "ب"}, headers=paid).status_code == 200
    assert "compare.use" in client.get("/api/me", headers=paid).json()["permissions"]
    assert "compare.use" not in client.get("/api/me", headers=free).json()["permissions"]
