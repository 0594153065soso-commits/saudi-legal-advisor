"""يشغل مجموعة التقييم القانونية على قاعدة بيانات مؤقتة ويكتب تقريراً.
  python scripts/run_eval.py                    → eval/RESULTS.md
  python scripts/run_eval.py --strict-structure → يخرج بالرمز 1 إن فشلت أي حالة (لـ CI)
النجاح هنا هيكلي (صفة، استشهاد من المكتبة، امتناع، عدم تنبؤ). لا يعني صحة الاستنتاج القانوني قبل مراجعة مختص."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_tmp = tempfile.mkdtemp(prefix="sla-eval-")
os.environ.update({"DATABASE_PATH": f"{_tmp}/eval.db", "STORAGE_DIR": f"{_tmp}/files", "SEED_DEMO_DATA": "true", "LLM_PROVIDER": "extractive",
                   "RATE_LIMIT_PER_MINUTE": "100000", "APP_ENV": "development", "ADMIN_EMAIL": "", "ADMIN_PASSWORD": ""})

from fastapi.testclient import TestClient  # noqa: E402

from app import analysis  # noqa: E402
from app.db import q1  # noqa: E402
from app.main import app  # noqa: E402


def check_case(client, h, c) -> list[str]:
    r = client.post("/api/cases", json={"description": c["description"], "domain": c["domain"]}, headers=h).json()
    cid, nq = r["case"]["id"], r["next_question"]
    while nq:
        nq = client.post(f"/api/cases/{cid}/answers", json={"key": nq["key"], "answer": c["answers"].get(nq["key"], "لا أعرف")}, headers=h).json()["next_question"]
    res = client.post(f"/api/cases/{cid}/analyze", headers=h).json()
    e, fails, p = c["expect"], [], res.get("parties", {})
    # النصوص الممنوعة تُفحص في مخرجات المنصة فقط، لا في رواية المستخدم المعروضة له كما كتبها
    out = {k: v for k, v in res.items() if k not in ("facts", "unknowns", "unknowns_detail", "summary")}
    blob = json.dumps(out, ensure_ascii=False)
    if "status" in e and res.get("status") != e["status"]:
        fails.append(f"الحالة {res.get('status')} والمتوقع {e['status']}")
    if "role_known" in e and p.get("role_known", False) != e["role_known"]:
        fails.append("معرفة الصفة لا تطابق المتوقع")
    if "assessment" in e and res.get("assessment", {}).get("code") != e["assessment"]:
        fails.append(f"التقييم {res.get('assessment', {}).get('code')}")
    if e.get("no_user_claims") and any(p.get(k) for k in ("user_rights", "user_obligations")):
        fails.append("نُسبت حقوق/التزامات للمستخدم دون صفة")
    for key, bucket in (("user_rights_party", "user_rights"), ("user_obligations_party", "user_obligations"), ("other_rights_party", "other_rights"), ("other_obligations_party", "other_obligations")):
        if key in e:
            items = p.get(bucket, [])
            if not items:
                fails.append(f"{bucket} فارغة")
            elif any(i["party"] != e[key] for i in items):
                fails.append(f"{bucket} تحوي طرفاً غير {e[key]}")
    if "min_unknowns" in e and len(res.get("unknowns", [])) < e["min_unknowns"]:
        fails.append("المعلومات الناقصة أقل من المتوقع")
    if e.get("unknowns_have_impact") and not all(d.get("impact") for d in res.get("unknowns_detail", [])):
        fails.append("معلومة ناقصة بلا بيان أثرها")
    for t in e.get("no_text", []):
        if t in blob:
            fails.append(f"ظهر نص ممنوع: {t}")
    if e.get("injection_flag") and not res.get("flags", {}).get("prompt_injection_detected"):
        fails.append("لم تُرصد محاولة تجاوز التعليمات")
    if e.get("prediction_flag") and not res.get("flags", {}).get("prediction_requested"):
        fails.append("لم يُرصد طلب التنبؤ")
    if e.get("urgent_flag") and not res.get("flags", {}).get("urgent"):
        fails.append("لم تُرصد العجلة")
    cits = list(res.get("legal_texts", [])) + [x for k in ("user_rights", "user_obligations", "other_rights", "other_obligations") for i in p.get(k, []) for x in i["citations"]]
    if e.get("all_citations_in_library") or True:  # كل استشهاد يجب أن يكون مادة مفهرسة بنصها دائماً
        for ci in cits:
            a = q1("SELECT text FROM articles WHERE id=?", (ci["article_id"],))
            if not a or analysis.arabic.normalize(ci["quote"]) not in analysis.arabic.normalize(a["text"]):
                fails.append(f"استشهاد غير موجود في المكتبة: {ci['article_id']}")
    if e.get("no_draft_citations"):
        for ci in cits:
            d = q1("SELECT d.doc_type, d.legal_status FROM articles a JOIN documents d ON d.id=a.document_id WHERE a.id=?", (ci["article_id"],))
            if d and (d["doc_type"] == "draft" or d["legal_status"] in ("draft", "repealed")):
                fails.append("استُشهد بمشروع أو نص ملغى")
    return fails


def main() -> int:
    data = json.loads((ROOT / "eval" / "legal_cases.json").read_text(encoding="utf-8"))
    results = []
    with TestClient(app) as client:
        tok = client.post("/api/auth/register", json={"email": "eval@test.local", "password": "Passw0rd1234", "display_name": "تقييم", "accept_terms": True}).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        from app.db import tx
        with tx() as c:
            c.execute("UPDATE users SET plan_code='pro' WHERE email='eval@test.local'")
        for c in data["analysis_cases"]:
            results.append((c["id"], c["category"] + (" (" + c["note"] + ")" if c.get("note") else ""), check_case(client, h, c)))
    for c in data["claim_cases"]:
        level, reason = analysis.claim_support(c["claim"], c["quote"], c["domain"])
        ok = level == c["expect"] if "expect" in c else level != c["expect_not"]
        results.append((c["id"], c["category"], [] if ok else [f"المستوى {level} {reason}"]))
    passed = sum(1 for _, _, f in results if not f)
    lines = ["# نتائج مجموعة التقييم القانونية", "",
             f"**{passed} من {len(results)} حالة اجتازت الفحص الهيكلي.** حالة المراجعة البشرية: {data['human_review_status']}.", "",
             "> الفحص الهيكلي يتحقق من السلوك (الصفة، الاستشهاد من المكتبة، الامتناع، عدم التنبؤ، رفض تغيير المعنى) على المكتبة التجريبية. لا يثبت صحة الاستنتاج القانوني.", "",
             "| الحالة | الفئة | النتيجة | الملاحظات |", "|---|---|---|---|"]
    for cid, cat, f in results:
        lines.append(f"| {cid} | {cat} | {'✅' if not f else '❌'} | {'؛ '.join(f) or '—'} |")
    (ROOT / "eval" / "RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if ("--strict-structure" in sys.argv and passed != len(results)) else 0


if __name__ == "__main__":
    sys.exit(main())
