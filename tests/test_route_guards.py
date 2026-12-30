"""كل مسار إدارة مغلق على الزائر والمستخدم العادي، وكل مسار شخصي مغلق على الزائر وعلى مستخدم آخر، بما فيها ما يُضاف لاحقاً."""
import re

from app.db import tx
from app.main import app
from tests.conftest import make_user, new_case

PUBLIC = re.compile(r"^/api/(health|meta|domains|glossary|authorities|plans|sources|library/|judgments|compare/|shared/|auth/(register|login)|services|alerts|feedback)")


def routes():
    def walk(rs, prefix=""):
        for r in rs:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes)
            elif getattr(r, "methods", None) and r.path.startswith("/api/"):
                for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
                    yield m, r.path
    return sorted(set(walk(app.routes)))


def fill(path, value="1"):
    return re.sub(r"\{[^}]+\}", value, path)


def test_admin_routes_refuse_everyone_but_staff(client):
    admin = [(m, p) for m, p in routes() if p.startswith("/api/admin/")]
    assert len(admin) > 35
    headers, _ = make_user(client)
    for m, p in admin:
        assert client.request(m, fill(p)).status_code == 401, (m, p)
        assert client.request(m, fill(p), headers=headers).status_code == 403, (m, p)


def test_personal_routes_refuse_visitors(client):
    personal = [(m, p) for m, p in routes() if not p.startswith("/api/admin/") and not PUBLIC.match(p) and p not in ("/api/docs", "/api/openapi.json")
                and "docs" not in p]
    assert len(personal) > 20
    for m, p in personal:
        assert client.request(m, fill(p)).status_code == 401, (m, p)


def test_another_user_cannot_reach_a_case_or_its_report(client, user):
    owner, _ = user
    cid = new_case(client, owner, "فصلتني الشركة بدون سبب وما صرفوا راتبي")
    aid = client.post(f"/api/cases/{cid}/analyze", headers=owner).json()["analysis_id"]
    other, _ = make_user(client)
    bodies = {"/api/cases/{case_id}/answers": {"key": "when", "answer": "أمس"}, "/api/cases/{case_id}/role": {"role": "worker"},
              "/api/cases/{case_id}/consent": {"external_ai": True}, "/api/analyses/{aid}/citation-reports": {"article_id": 1, "reason": "سبب كاف للبلاغ"},
              "/api/cases/{case_id}/procedure": {"answers": {}}}
    tried = 0
    for m, p in routes():
        if not re.match(r"^/api/(cases/\{case_id\}|analyses/\{aid\})", p) or p.endswith(("/files", "/notes")):
            continue
        r = client.request(m, p.replace("{case_id}", str(cid)).replace("{aid}", str(aid)), headers=other, json=bodies.get(p))
        assert r.status_code == 404, (m, p, r.status_code, r.text[:100])
        tried += 1
    assert tried >= 9
    assert client.get(f"/api/cases/{cid}", headers=owner).status_code == 200


def test_another_user_cannot_add_a_file_or_a_note(client, user):
    owner, _ = user
    cid = new_case(client, owner, "فصلتني الشركة بدون سبب وما صرفوا راتبي")
    aid = client.post(f"/api/cases/{cid}/analyze", headers=owner).json()["analysis_id"]
    other, uid = make_user(client)
    with tx() as c:
        c.execute("UPDATE users SET role='lawyer' WHERE id=?", (uid,))  # له صلاحية الملاحظات، وليست القضية له
    assert client.post(f"/api/cases/{cid}/files", files={"file": ("n.txt", b"x", "text/plain")}, headers=other).status_code == 404
    assert client.post(f"/api/analyses/{aid}/notes", json={"notes": "ملاحظة من غير صاحب القضية"}, headers=other).status_code == 404
