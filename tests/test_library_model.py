"""المرحلة 2: الملف الأصلي وبصمته، جودة الاستخراج قبل الاعتماد، المُدخل والمراجع، وأرقام المكتبة الفعلية."""
import hashlib
import io
import json
from pathlib import Path

from app.config import settings
from app.db import q1

from .conftest import admin_headers, make_user

TEXT = "نظام اختبار المرحلة الثانية\nالمادة (1): يلتزم المورد بتسليم البضاعة في الموعد المتفق عليه.\nالمادة (2): يحق للمشتري رفض البضاعة المخالفة."


def _staff(client):
    cm, cm_id = make_user(client, role="content_manager")
    rv, rv_id = make_user(client, role="reviewer")
    return (cm, cm_id), (rv, rv_id)


def _upload(client, h, data=None, name="law.txt"):
    data = data or TEXT.encode()
    meta = {"title": "وثيقة اختبار الأصل", "doc_type": "law", "issuer": "جهة اختبار", "domain_code": "commerce", "doc_number": "م/1"}
    r = client.post("/api/admin/documents/upload", headers=h, files={"file": (name, data, "text/plain")}, data={"meta": json.dumps(meta, ensure_ascii=False)})
    assert r.status_code == 200, r.text
    return r.json(), data


def test_original_file_kept_unchanged_with_sha256(client):
    (cm, cm_id), _ = _staff(client)
    r, data = _upload(client, cm)
    assert r["original_sha256"] == hashlib.sha256(data).hexdigest()
    v = client.get(f"/api/admin/versions/{r['version_id']}", headers=cm).json()
    assert v["original_size"] == len(data) and v["extraction_method"] and v["extraction_quality"] == "needs_review"
    assert v["language"] == "ar" and v["text_encoding"] == "utf-8"
    got = client.get(f"/api/admin/versions/{r['version_id']}/original", headers=cm)
    assert got.status_code == 200 and got.content == data and got.headers["X-Original-SHA256"] == r["original_sha256"]
    # محفوظ مشفراً على القرص لا نصاً صريحاً
    stored = (Path(settings.storage_dir) / f"library/{r['original_sha256']}.bin").read_bytes()
    assert data not in stored
    d = q1("SELECT entered_by FROM documents WHERE id=?", (r["document_id"],))
    assert d["entered_by"] == cm_id


def test_tampered_original_detected(client):
    (cm, _), _ = _staff(client)
    r, _ = _upload(client, cm, data=(TEXT + "\nالمادة (3): نص للعبث.").encode())
    from app.security import encrypt
    (Path(settings.storage_dir) / f"library/{r['original_sha256']}.bin").write_bytes(encrypt(b"altered"))
    assert client.get(f"/api/admin/versions/{r['version_id']}/original", headers=cm).status_code == 409


def test_extracted_text_needs_human_quality_check_before_approval(client):
    (cm, _), (rv, rv_id) = _staff(client)
    r, _ = _upload(client, cm, data=(TEXT + "\nالمادة (4): جودة.").encode())
    vid = r["version_id"]
    res = client.post(f"/api/admin/versions/{vid}/review", json={"approve": True}, headers=rv)
    assert res.status_code == 400 and "جودة الاستخراج" in res.json()["detail"]
    assert client.post(f"/api/admin/versions/{vid}/extraction", json={"quality": "good", "notes": "قصير"}, headers=cm).status_code == 400
    assert client.post(f"/api/admin/versions/{vid}/extraction", json={"quality": "poor", "notes": "مواد مفقودة"}, headers=cm).status_code == 200
    assert client.post(f"/api/admin/versions/{vid}/review", json={"approve": True}, headers=rv).status_code == 400
    assert client.post(f"/api/admin/versions/{vid}/extraction", json={"quality": "good", "notes": "قارنت المواد 1-4 بالأصل صفحة بصفحة"}, headers=cm).status_code == 200
    assert client.post(f"/api/admin/versions/{vid}/review", json={"approve": True}, headers=rv).status_code == 200
    v = q1("SELECT reviewed_by, review_status FROM document_versions WHERE id=?", (vid,))
    assert v["reviewed_by"] == rv_id and v["review_status"] == "approved"
    # بعد المراجعة لا يُعدل التقييم
    assert client.post(f"/api/admin/versions/{vid}/extraction", json={"quality": "poor", "notes": "x"}, headers=cm).status_code == 400


def test_approval_does_not_make_document_in_force(client):
    (cm, _), (rv, _) = _staff(client)
    r = client.post("/api/admin/documents", headers=cm, json={"title": "وثيقة يدوية", "doc_type": "law", "issuer": "جهة", "domain_code": "labor",
                                                          "legal_status": "in_force", "text": "المادة (1): يحق للعامل إجازة سنوية."}).json()
    client.post(f"/api/admin/versions/{r['version_id']}/review", json={"approve": True}, headers=rv)
    d = q1("SELECT legal_status, status_verified_at FROM documents WHERE id=?", (r["document_id"],))
    assert d["legal_status"] == "unverified" and d["status_verified_at"] is None


def test_library_status_reports_real_counts(client):
    a = admin_headers(client)
    s = client.get("/api/admin/library-status", headers=a).json()
    t = s["totals"]
    assert t["official"] == q1("SELECT COUNT(*) n FROM documents WHERE is_demo=0 AND domain_code IS NOT NULL")["n"]
    assert t["demo"] >= 5 and t["sources_active"] == 0 and t["judgments_official"] == 0
    assert t["eligible_strict"] == 0, "لا وثيقة مؤهلة للوضع الصارم قبل التحقق الرسمي"
    assert {d["domain"] for d in s["by_domain"]} >= {"labor", "real_estate", "banking", "commerce"}
    u, _ = make_user(client)
    assert client.get("/api/admin/library-status", headers=u).status_code == 403
