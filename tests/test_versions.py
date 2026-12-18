"""الإصدارات وسجل التغييرات والتنبيهات."""
from app import library
from app.db import q1

from .conftest import admin_headers, make_user


def test_new_version_pending_old_still_used_then_alert(client):
    a = admin_headers(client)
    rev, _ = make_user(client, role="reviewer")
    r = client.post("/api/admin/documents", json={"title": "لائحة اختبار الإصدارات", "doc_type": "exec_reg", "issuer": "جهة اختبار", "domain_code": "commerce",
                                                    "text": "المادة (1): يلتزم المورد بتسليم الطلبية القرمزية خلال عشرة أيام."}, headers=a).json()
    client.post(f"/api/admin/versions/{r['version_id']}/review", json={"approve": True}, headers=rev)
    same = client.post(f"/api/admin/documents/{r['document_id']}/versions", json={"text": "المادة (1): يلتزم المورد بتسليم الطلبية القرمزية خلال عشرة أيام."}, headers=a).json()
    assert same["changed"] is False
    v2 = client.post(f"/api/admin/documents/{r['document_id']}/versions", json={"text": "المادة (1): يلتزم المورد بتسليم الطلبية القرمزية خلال خمسة أيام.", "change_summary": "تقليص المدة"}, headers=a).json()
    assert v2["changed"]
    hits = library.search_articles("الطلبيه القرمزيه", limit=3)
    assert hits and "عشرة" in hits[0]["text"], "الإصدار المعتمد السابق يبقى مستخدماً حتى الاعتماد"
    client.post(f"/api/admin/versions/{v2['version_id']}/review", json={"approve": True}, headers=rev)
    hits = library.search_articles("الطلبيه القرمزيه", limit=3)
    assert "خمسة" in hits[0]["text"]
    old = q1("SELECT review_status FROM document_versions WHERE id=?", (r["version_id"],))
    assert old["review_status"] == "superseded", "النسخة السابقة محفوظة ولا تُحذف"
    diff = client.get(f"/api/library/documents/{r['document_id']}/diff?old={r['version_id']}&new={v2['version_id']}").json()
    assert any(o["op"] == "added" for o in diff["ops"]) and any(o["op"] == "removed" for o in diff["ops"])
    assert q1("SELECT 1 FROM alerts WHERE document_id=?", (r["document_id"],))
    log = q1("SELECT 1 FROM audit_log WHERE action='version.approve'")
    assert log
