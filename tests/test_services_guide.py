"""دليل الخدمات والإجراءات: ترتيب الخطوات ومصادرها، ومنع أي بند غير موجود في مصدره، وتحديد المسار، والعزل عن التحليل القانوني."""
import copy
import itertools
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import db, services_guide as guide, services_route as route
from tests.conftest import admin_headers, analyze, make_user, new_case

FILES = sorted(guide.DATA.glob("*.json"))
LAWS = {t: {} for t, _, _ in route.REFS.values()}
for _t, _n, _p in route.REFS.values():
    LAWS[_t].setdefault(_n, []).append(_p)
# نص المواد الكامل كما في المكتبة لما تُبنى عليه المدد والاختصاص، كي تُكشف القراءة المبتورة للمادة
FULL = json.loads((Path(__file__).parent / "fixtures" / "limit_articles.json").read_text(encoding="utf-8"))


@pytest.fixture
def laws(client):
    """أنظمة تحمل العبارات التي يستند إليها الدليل فقط. تُحذف بعد الاختبار كي لا تدخل في بحث غيره."""
    ids = {}
    with db.tx() as c:
        for title, arts in LAWS.items():
            d = c.execute("INSERT INTO documents(uid, title, doc_type, issuer, legal_status) VALUES (?,?,'law','اختبار','in_force')", ("svc-" + title, title)).lastrowid
            v = c.execute("INSERT INTO document_versions(document_id, version_no, full_text, sha256, review_status) VALUES (?,1,'','','approved')", (d,)).lastrowid
            c.execute("UPDATE documents SET current_version_id=? WHERE id=?", (v, d))
            for no, phrases in arts.items():
                c.execute("INSERT INTO articles(version_id, document_id, article_no, label, text, norm_text, position) VALUES (?,?,?,?,?,'',?)", (v, d, no, f"المادة ({no})", FULL.get(title, {}).get(str(no)) or "\n".join(phrases), no))
            ids[title] = (d, v)
    yield ids
    with db.tx() as c:
        for d, v in ids.values():
            c.execute("DELETE FROM articles WHERE version_id=?", (v,))
            c.execute("UPDATE documents SET current_version_id=NULL WHERE id=?", (d,))
            c.execute("DELETE FROM document_versions WHERE id=?", (v,))
            c.execute("DELETE FROM documents WHERE id=?", (d,))


@pytest.fixture(autouse=True)
def _fixed_day(monkeypatch):
    monkeypatch.setattr(guide, "today", lambda: date(2026, 12, 30))


@pytest.fixture
def on(monkeypatch):
    return lambda d: monkeypatch.setattr(guide, "today", lambda: d)


def every_path(answers=None):
    answers = answers or {}
    nq = route.next_question(answers)
    if not nq:
        yield answers
        return
    for o in nq["options"]:
        yield from every_path({**answers, nq["key"]: o["code"]})


PATHS = list(every_path())


# ------------------------------------------------------------------ المحتوى والمصادر
@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_every_item_is_verbatim_from_its_source_and_in_its_order(path):
    service, evidence, _ = guide.read(path)
    assert guide.problems(service, evidence) == []


def test_lawsuit_steps_are_exactly_the_official_ones(client):
    steps = [s["text"] for s in client.get("/api/services/lawsuit").json()["items"]["step"]]
    assert steps == ["تسجيل الدخول لبوابة ناجز", "اختيار جميع الخدمات الإلكترونية", "اختيار باقة القضاء", 'الدخول على خدمة "صحيفة الدعوى"', "اختيار تقديم طلب جديد",
                     "اختيار التصنيف الرئيسي والفرعي ونوع الدعوى والتعهد بإدخال البيانات الصحيحة", "الضغط على أيقونة التالي", "إضافة بيانات المدعين والمدعى عليهم",
                     "اختيار أحد الخيارات المتاحة لإضافة بيانات أطراف الدعوى", "اختيار نوع طرف الدعوى ثم إكمال تعبئة البيانات المطلوبة",
                     "تعبئة بيانات موضوع الدعوى المطلوبة -حسب نوع الدعوى-", "إضافة المرفقات المطلوبة -حسب نوع الدعوى- ثم إرسال الطلب"]


def test_enforcement_steps_follow_login_then_the_six_screens_then_submit(client):
    s = client.get("/api/services/enforcement").json()
    steps = s["items"]["step"]
    assert [k for k, _ in itertools.groupby(x["stage"] for x in steps)] == ["الدخول إلى الخدمة", "1. نوع الطلب", "2. طالب التنفيذ", "3. المنفذ ضده", "4. مضمون الطلب", "5. مراجعة الطلب", "6. تأكيد الطلب"]
    assert [x["position"] for x in steps] == list(range(1, len(steps) + 1))
    assert len(steps) == 36  # الدليل 38 خطوة، آخر اثنتين منها للمتابعة بعد التقديم
    assert [a["page"] for a in s["items"]["after"] if a["page"]] == [21, 21]
    assert "تسجيل الدخول" in steps[0]["text"] and "حفظ وإرسال" in steps[-2]["text"] and "رقم الطلب" in steps[-1]["text"]


def test_every_shown_item_links_to_an_official_page(client):
    for s in client.get("/api/services").json():
        d = client.get(f"/api/services/{s['code']}").json()
        for i in itertools.chain(*d["items"].values()):
            assert re.match(r"https://(www\.moj|www\.uqn|www\.hrsd|mc)\.gov\.sa/", i["source_url"])
        assert all(i["source_url"].endswith(f"#page={i['page']}") for i in d["items"]["step"] if i["page"])
        assert d["freshness"]["last_verified_on"] == "2026-12-30"


def _broken(change):
    service, evidence, _ = guide.read(guide.DATA / "lawsuit.json")
    service = copy.deepcopy(service)
    change(service)
    return guide.problems(service, evidence)


@pytest.mark.parametrize("change, reason", [
    (lambda s: s["items"].append({"kind": "document", "text": "صورة من عقد الزواج", "source": "page"}), "غير موجود في مصدره"),
    (lambda s: s["items"].append({"kind": "fee", "text": "100 ريال", "source": "page"}), "غير موجود في مصدره"),
    (lambda s: s["items"].append({"kind": "duration", "text": "7 أيام", "source": "page"}), "غير موجود في مصدره"),
    (lambda s: s["items"].append({"kind": "condition", "text": "العنوان الوطني.", "source": None}), "بلا مصدر"),
    (lambda s: s["items"].append({"kind": "condition", "text": " ", "source": "page"}), "غير موجود في مصدره"),
    (lambda s: s["items"].append({"kind": "fee", "text": "5 أيام", "source": "page"}), "ليس تحت عنوانه"),
    (lambda s: s["items"].append({"kind": "duration", "text": "منصة ناجز", "source": "page"}), "ليس تحت عنوانه"),
    (lambda s: s["items"].append({"kind": "condition", "text": "هوية المدعي", "source": "page"}), "جزء من سطر"),
    (lambda s: s["items"].append({"kind": "fee", "text": "مجاني", "source": "page", "excerpt": True}), "غير موجود في مصدره"),
    (lambda s: s["items"].append({"kind": "condition", "text": "ية المدعي والمد", "source": "page", "excerpt": True}), "غير موجود في مصدره"),
    (lambda s: s["items"].pop(6), "لم يُنقل"),
    (lambda s: s["items"].pop(next(n for n, i in enumerate(s["items"]) if i["text"] == "العنوان الوطني.")), "لم يُنقل"),
    (lambda s: s["items"].insert(1, s["items"].pop(5)), "بغير ترتيب المصدر"),
    (lambda s: s["items"][1].update(page=7), "غير موجود في مصدره"),
    (lambda s: s["items"][1].pop("page"), "بلا رقم صفحة"),
    (lambda s: s["sources"][0].update(url="https://www.moj.gov.sa.example.com/x"), "ليس موقعاً رسمياً"),
    (lambda s: s["sources"][0].update(captured_on="2999-01-01"), "في المستقبل"),
    (lambda s: s.update(service_url="http://najiz.sa/x"), "ليس على موقع رسمي"),
])
def test_invented_or_misordered_content_is_refused(change, reason):
    assert any(reason in p for p in _broken(change))


def test_staff_note_is_masked_everywhere(client):
    h = admin_headers(client)
    try:
        client.post("/api/admin/services/lawsuit/check", json={"status": "verified", "note": "جوال المراجع 0501234567"}, headers=h)
        assert "0501234567" not in "\n".join(db.get_conn().iterdump())
    finally:
        with db.tx() as c:
            c.execute("DELETE FROM service_checks WHERE actor_id IS NOT NULL")


def test_bad_service_is_left_out_without_stopping_the_platform(client, tmp_path):
    (tmp_path / "evidence").mkdir()
    for f in guide.DATA.glob("evidence/*"):
        (tmp_path / "evidence" / f.name).write_bytes(f.read_bytes())
    (tmp_path / "enforcement.json").write_bytes((guide.DATA / "enforcement.json").read_bytes())
    bad = json.loads((guide.DATA / "lawsuit.json").read_text(encoding="utf-8"))
    bad["items"].append({"kind": "fee", "text": "رسم مخترع", "source": "page"})
    (tmp_path / "lawsuit.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    try:
        guide.load(tmp_path)
        assert [s["code"] for s in client.get("/api/services").json()] == ["enforcement"]
        assert client.get("/api/services/lawsuit").status_code == 404
    finally:
        assert set(guide.load()) == {p.stem for p in FILES} - {"enforcement"}
    assert guide.load() == []  # لا إعادة تحميل بلا تغيير


# ------------------------------------------------------------------ الحداثة
def test_after_90_days_steps_are_not_called_current(client, on):
    first = date(2026, 12, 30)
    on(first + timedelta(days=90))
    assert client.get("/api/services/lawsuit").json()["freshness"]["current"]
    on(first + timedelta(days=91))
    f = client.get("/api/services/lawsuit").json()["freshness"]
    assert (f["state"], f["current"], f["last_verified_on"]) == ("stale", False, "2026-12-30") and "90" in f["message"]
    d = client.get("/api/services/lawsuit").json()
    assert d["items"]["step"] == d["items"]["fee"] == d["items"]["duration"] == d["notes"] == [] and d["service_url"].startswith("https://najiz.sa/")
    assert len(client.get("/api/admin/services/lawsuit", headers=admin_headers(client)).json()["items"]["step"]) == 12


def test_staff_record_a_check_and_a_changed_service_hides_its_old_steps(client, user):
    h, url = admin_headers(client), "/api/admin/services/lawsuit/check"
    assert client.post(url, json={"status": "changed", "note": "تجربة"}, headers=user[0]).status_code == 403
    assert client.post(url, json={"status": "changed", "note": "تجربة"}).status_code == 401
    try:
        client.post(url, json={"status": "unreachable", "note": "الموقع لا يفتح"}, headers=h)
        d = client.get("/api/services/lawsuit").json()
        assert not d["freshness"]["current"] and d["items"]["step"] == [] and "الرسمية" in d["freshness"]["message"]
        client.post(url, json={"status": "changed", "note": "تغير اسم الباقة"}, headers=h)
        d = client.get("/api/services/lawsuit").json()
        assert d["notes"] == []
        full = client.get("/api/admin/services/lawsuit", headers=h).json()
        assert len(full["items"]["step"]) == 12 and full["freshness"]["state"] == "changed"
        assert client.get("/api/admin/services/lawsuit", headers=user[0]).status_code == 403
        assert d["items"]["step"] == [] and d["items"]["fee"] == [] and d["service_url"].startswith("https://najiz.sa/")
        guide.load()  # إعادة التشغيل لا تمحو ما سجله الموظف
        assert guide.freshness("lawsuit")["state"] == "changed"
        assert client.post(url, json={"status": "verified", "note": "طابقت الصفحة"}, headers=h).json()["current"]
    finally:
        with db.tx() as c:
            c.execute("DELETE FROM service_checks WHERE actor_id IS NOT NULL")
    assert db.q1("SELECT 1 FROM audit_log WHERE action='service.check' AND target='service:lawsuit'")


# ------------------------------------------------------------------ الأسئلة والمسار
def test_never_more_than_five_questions_each_with_dont_know():
    assert max(len(p) for p in PATHS) == 5
    for key in route.QUESTIONS:
        assert route.options(key)[-1] == {"code": "unknown", "label": "لا أعرف"}


def decide(*codes, side="mine"):
    a = {}
    for code in (side, *codes):
        nq = route.next_question(a)
        assert code in {o["code"] for o in nq["options"]}, (nq["key"], code)
        a[nq["key"]] = code
    assert route.next_question(a) is None
    return route.decide(a)


@pytest.mark.parametrize("codes, outcome, court, service", [
    (("judgment", "yes", "person"), "enforcement", "محكمة التنفيذ", "enforcement"),
    (("cheque", "recent", "company"), "enforcement", "محكمة التنفيذ", "enforcement"),
    (("note_registered", "unknown", "unknown"), "enforcement", "محكمة التنفيذ", "enforcement"),
    (("note_old", "yes", "person"), "enforcement", "محكمة التنفيذ", "enforcement"),
    (("note_new", "yes", "person", "personal"), "lawsuit", "المحكمة العامة", "lawsuit"),
    (("ordinary", "yes", "person", "personal"), "lawsuit", "المحكمة العامة", "lawsuit"),
    (("none", "yes", "deceased", "personal"), "lawsuit", "المحكمة العامة", "lawsuit"),
    (("ordinary", "yes", "company", "traders"), "lawsuit", "المحكمة التجارية", "lawsuit"),
    (("ordinary", "yes", "company", "vs_trader_high"), "lawsuit", "المحكمة التجارية", "lawsuit"),
    (("ordinary", "yes", "company", "vs_trader_low"), "lawsuit", "المحكمة العامة", "lawsuit"),
    (("ordinary", "yes", "person", "partnership"), "lawsuit", "المحكمة التجارية", "lawsuit"),
    (("ordinary", "yes", "company", "trader_vs_person"), "lawsuit", None, "lawsuit"),
    (("ordinary", "yes", "company", "personal"), "lawsuit", None, "lawsuit"),
    (("ordinary", "yes", "unknown", "personal"), "lawsuit", None, "lawsuit"),
    (("judgment_fast", "yes", "person"), "enforcement", "محكمة التنفيذ", "enforcement"),
    (("judgment_open",), "not_final", None, None),
    (("arbitration",), "outside", None, None),
    (("foreign",), "outside", None, None),
    (("cheque", "old"), "blocked", None, None),
    (("cheque", "late", "person"), "enforcement", "محكمة التنفيذ", "enforcement"),
    (("ordinary", "yes", "person", "trader_vs_person"), "lawsuit", "المحكمة العامة", "lawsuit"),
    (("ordinary", "yes", "person", "unknown"), "lawsuit", None, "lawsuit"),
    (("ordinary", "yes", "company", "wage"), "service", "المحكمة العمالية، إن تعذرت التسوية الودية", "labour_settlement"),
    (("ordinary", "yes", "company", "bank"), "outside", None, None),
    (("ordinary", "yes", "person", "rent"), "outside", "المحكمة العامة عند رفع دعوى", None),
    (("ordinary", "no"), "not_due", None, None),
    (("notarized", "no"), "not_due", None, None),
    (("judgment", "old"), "blocked", None, None),
    (("ordinary", "old", "person", "personal"), "lawsuit", "المحكمة العامة", "lawsuit"),
    (("judgment", "yes", "government"), "outside", "محكمة التنفيذ الإدارية", None),
    (("cheque", "recent", "government"), "outside", "محكمة التنفيذ الإدارية", None),
    (("ordinary", "yes", "government"), "outside", "المحكمة الإدارية (ديوان المظالم) إن كان المبلغ عن عقد مع الجهة", None),
    (("unknown",), "undetermined", None, None),
])
def test_money_claims_do_not_all_take_the_same_path(laws, codes, outcome, court, service):
    r = decide(*codes)
    assert (r["outcome"], r["court"], r["service"] and r["service"]["code"]) == (outcome, court, service)


def test_every_path_is_fully_grounded(laws):
    for answers in PATHS:
        r = route.decide(answers)
        assert r["outcome"] != "unverified_basis" and not any("لم نتحقق من أن نصه هو الساري" in g for g in r["gaps"]), answers
        assert all(p["refs"] and all(x["quote"] and x["title"] for x in p["refs"]) for p in r["points"])
        assert r["points"] or r["gaps"]


def test_no_route_without_its_legal_basis(laws):
    title, (doc, version) = route.ENF, laws[route.ENF]
    with db.tx() as c:
        c.execute("UPDATE documents SET legal_status='repealed' WHERE id=?", (doc,))
    r = decide("cheque", "recent", "person")
    assert r["outcome"] == "unverified_basis" and r["service"] is None and r["court"] is None and r["points"] == []
    with db.tx() as c:
        c.execute("UPDATE documents SET legal_status='in_force' WHERE id=?", (doc,))
        c.execute("UPDATE articles SET text='نص آخر' WHERE version_id=? AND article_no=18", (version,))
    r = decide("cheque", "recent", "person")
    assert r["outcome"] == "enforcement" and any("لم نتحقق من أن نصه هو الساري" in g for g in r["gaps"])
    assert not any("بدأت إجراءات التنفيذ الجبري" in p["text"] for p in r["points"])


def test_point_falls_when_its_law_is_unsettled(laws):
    """ما لم تثبت حالته لا يقوم عليه قول في المسار (تفويض المالك 2027-01-02)."""
    with db.tx() as c:
        c.execute("UPDATE documents SET legal_status='unverified' WHERE id=?", (laws[route.ENF_REG][0],))
    got = decide("cheque", "recent", "company")
    assert not any("أخطرها" in p["text"] for p in got["points"]) and any("لم نتحقق من أن نصه هو الساري" in g for g in got["gaps"])


def test_old_paper_note_exception_ends(laws, on):
    on(route.OLD_NOTES_SAFE_UNTIL)
    assert decide("note_old", "yes", "person")["outcome"] == "enforcement"
    on(route.OLD_NOTES_SAFE_UNTIL + timedelta(days=1))
    r = decide("note_old", "yes", "person")
    assert r["outcome"] == "undetermined" and r["service"] is None
    assert decide("note_registered", "yes", "person")["outcome"] == "enforcement"


def test_service_fee_is_not_confused_with_judicial_costs(laws):
    for r in (decide("cheque", "recent", "person"), decide("ordinary", "yes", "person", "personal")):
        assert [f["text"] for f in r["service"]["items"]["fee"]] == ["مجانية"]
        assert any("التكاليف القضائية شيء آخر" in p["text"] for p in r["points"])


@pytest.mark.parametrize("text, topic", [
    ("سلفت صديقي 50 ألف ريال وما رجعها لي", "money_claim"), ("عندي شيك بدون رصيد", "money_claim"), ("ورّدت بضاعة وما سددوا الفاتورة", "money_claim"),
    ("لا أعرف كيفية التقديم على الدعوة", "lawsuit"), ("أبغى أرفع دعوى", "lawsuit"), ("كيف أقدم طلب تنفيذ حكم حضانة", "enforcement"),
    # صاحب الحق بكلامه
    ("لي عند واحد 20 ألف ومارجعها", "money_claim"), ("خويي متسلف مني وما يرد علي", "money_claim"), ("أعطيته 5000 ريال وما رجعهم", "money_claim"),
    ("أطلب شخص 30 ألف ريال", "money_claim"), ("لي بذمته 10 آلاف", "money_claim"), ("باقي لي عنده 7 آلاف", "money_claim"), ("الشركة مديونة لي", "money_claim"),
    ("كيف أحصل ديوني", "money_claim"), ("زبون ما دفع لي", "money_claim"), ("العميل رافض يدفع", "money_claim"), ("المستأجر ما دفع الإيجار", "money_claim"),
    ("سلفت زوجتي مبلغ قبل الطلاق", "money_claim"), ("اتفقنا على مبلغ 9000 وما سدد", "money_claim"), ("عندي سند لأمر لم يُسدد", "money_claim"),
    ("واحد ماكل علي 15 ألف", "money_claim"), ("بعت سيارتي بالتقسيط والمشتري وقف السداد", "money_claim"), ("المقاول استلم الدفعة وما كمل وابي فلوسي", "money_claim"),
    ("شريكي ما عطاني نصيبي من الأرباح", "money_claim"), ("الشركة ما صرفت رواتبي ثلاث شهور", "money_claim"), ("سويت شغل لعميل وما حول لي المبلغ", "money_claim"),
    ("نسيبي عليه لي 60 ألف من سنتين", "money_claim"), ("مديري مطنش مستحقاتي بعد ما استقلت", "money_claim"), ("عطيت واحد عربون وكنسل وما رجع العربون", "money_claim"),
    ("المستأجر عليه ثلاث دفعات متأخرة", "money_claim"), ("كيف أقدم على التنفيذ بصك حكم", "enforcement"),
    ("عندي حكم نهائي وأبي أنفذه", "enforcement"), ("جاني بلاغ من محكمة التنفيذ أسدد خلال خمس أيام", "money_claim"), ("محكمة التنفيذ حجزت على حسابي", "money_claim"),
    ("وش عقوبة الشيك بدون رصيد", None), ("أبغى أشتكي على مطعم", None),
    # المطلوب منه المبلغ، أو من ضده إجراء قائم: لا نعطيه خطوات من يطالب
    ("علي ديون وابي اعسار", "money_claim"), ("البنك رفع علي قضية قرض", "lawsuit"), ("واحد يطالبني بمبلغ مو صحيح", "money_claim"), ("صاحبي يطالبني بدين سددته", "money_claim"),
    ("وقعت سند لأمر وأنا مجبر", "money_claim"), ("كيف أوقف طلب تنفيذ ضدي", "money_claim"), ("رفعوا علي طلب تنفيذ", "money_claim"), ("وقفوا خدماتي بسبب طلب تنفيذ", "money_claim"),
    ("رفعوا علي دعوى وش أسوي", "lawsuit"), ("كيف ألغي دعوى", None), ("كيف أعترض على حكم في قضية", "objection"),
    # يحتمل الطرفين: نسأل ولا نخمّن
    ("تنفيذ حكم علي بمبلغ 30 الف", "enforcement"), ("كيف أسدد طلب تنفيذ", "enforcement"), ("ما سددت القرض وش يصير لي", "money_claim"),
    ("كتبت شيك بدون رصيد لواحد", "money_claim"), ("أنا كفيل وصاحبي ما سدد القرض", "money_claim"), ("انا ما سددت الايجار والمؤجر يبي يطردني", "money_claim"),
    ("المدين قدم اعسار وانا لي عنده 50 ألف", "money_claim"), ("لي دين على شخص اعلن اعساره", "money_claim"),
    ("واحد استدان مني 10 آلاف وينكر", "money_claim"), ("الشركة ما دفعت لنا قيمة البضاعة، احنا مؤسسة", "money_claim"),
    ("ابوي توفى وله دين عند واحد كيف نطالبه", "money_claim"), ("دفعت للمقاول 80 ألف وهرب", "money_claim"),
    # كلمات متشابهة في موضوع آخر
    ("أبغى قرض عقاري", None), ("كم مبلغ غرامة قطع الإشارة", None), ("أبغى أدفع فاتورة الكهرباء", None), ("الدين الإسلامي وش يقول", None),
    ("حكم الدين في الربا", None), ("كم رواتب العسكريين", None), ("اللجنة المالية في الشركة", None), ("بطاقة دعوة زواج", None), ("الدعوة إلى الله", None),
    ("ما نزل راتبي", "money_claim"), ("انحجز على راتبي بسبب تنفيذ", "money_claim"), ("انا مدعى عليه وابي ارد", "lawsuit"),
    ("أبغى أجدد رخصة القيادة", None), ("نصب علي واحد وأخذ فلوسي", None), ("المؤجر يبي يطلعني من الشقة", None), ("", None),
])
def test_understands_the_request_or_says_it_has_no_guide(client, laws, text, topic):
    r = client.post("/api/services/ask", json={"text": text}).json()
    assert r["topic"] == topic
    if topic is None:
        assert r["message"] in (route.NO_GUIDE, route.EXISTING) and r["result"] is None and r["question"] is None
    else:  # لا خطوات لأحد قبل أن نعرف هل المبلغ له أم عليه، وهل يرفع دعوى أم يرد عليها
        assert r["question"]["key"] == ("role" if topic == "lawsuit" else "side") and r["result"] is None if topic in route.KINDS else r["question"]["key"] == "confirm_" + topic


@pytest.mark.parametrize("text", ["كيف اقدم رد على دعوى", "كيف اقدم مذكرة دفاع في دعوى", "ابي اسجل دخول القضية انا المدعى عليه", "ابي اقدم على القضية المرفوعة علي", "كيف أرفع دعوى"])
def test_a_defendant_never_gets_the_claimants_steps(client, laws, text):
    get = lambda answers: client.post("/api/services/ask", json={"text": text, "topic": "lawsuit", "answers": answers}).json()  # noqa: E731
    first = client.post("/api/services/ask", json={"text": text}).json()
    assert first["result"] is None
    assert get({})["question"]["key"] == "role" and {o["code"] for o in get({})["question"]["options"]} == {"new", "reply", "follow", "unknown"}
    assert get({"role": "new"})["result"]["service"]["code"] == "lawsuit" and get({"role": "new"})["result"]["court"] is None
    assert get({"role": "reply"})["question"]["key"] == "session"
    r = get({"role": "unknown"})["result"]
    assert r["outcome"] == "undetermined" and r["service"] is None


@pytest.mark.parametrize("text, answers, outcome", [
    ("عندي حكم محكمين على شركة وابي انفذه", {"instrument": "arbitration"}, "outside"),
    ("عندي حكم ابتدائي مو نهائي وابي انفذه", {"instrument": "judgment_open"}, "not_final"),
    ("عندي حكم أجنبي من مصر وابي انفذه", {"instrument": "foreign"}, "outside"),
    ("عندي حكم من 12 سنة وابي انفذه", {"instrument": "judgment", "due": "old"}, "blocked"),
    ("عندي حكم نهائي وأبي أنفذه", {"instrument": "judgment", "due": "yes", "debtor": "person"}, "enforcement"),
])
def test_an_enforcement_request_checks_the_document_first(client, laws, text, answers, outcome):
    r = client.post("/api/services/ask", json={"text": text, "answers": {"side": "mine"}}).json()
    assert r["topic"] == "enforcement" and r["question"]["key"] == "instrument" and r["result"] is None
    r = client.post("/api/services/ask", json={"text": text, "answers": {"side": "mine"} | answers}).json()["result"]
    assert r["outcome"] == outcome and bool(r["service"]) == (outcome == "enforcement")


@pytest.mark.parametrize("origin, debtor", [("traders", "company"), ("partnership", "person")])
def test_the_lawyer_exception_states_its_own_limit(laws, origin, debtor):
    text = next(p["text"] for p in decide("ordinary", "yes", debtor, origin)["points"] if "محامٍ" in p["text"])
    assert "50 ألف" in text and "المجلس" in text and "مليون" not in text


def test_partnership_between_people_is_not_sent_only_to_a_company_seat(laws):
    r = decide("ordinary", "yes", "person", "partnership")
    assert "مكان إقامة المدعى عليه" in said(r) and "إن تعلقت الدعوى بشركة" in said(r)


def test_an_old_debt_of_unknown_origin_mentions_the_commercial_limit(laws):
    assert "5 سنوات" in said(decide("ordinary", "old", "person", "unknown"))


def test_what_has_no_guide_says_so(client):
    assert client.post("/api/services/ask", json={"text": "كيف ألغي دعوى"}).json()["message"] == route.EXISTING
    assert client.post("/api/services/ask", json={"text": "أبغى قرض عقاري"}).json()["message"] == route.NO_GUIDE


def said(r):
    return " ".join([p["text"] for p in r["points"]] + r["gaps"])


def test_nobody_gets_steps_before_saying_whose_money_it_is(client, laws):
    for text in ("تنفيذ حكم علي بمبلغ 30 الف", "عندي حكم نهائي وأبي أنفذه"):
        r = client.post("/api/services/ask", json={"text": text, "answers": {"side": "against"}}).json()
        assert r["result"] is None and r["question"]["key"] == "received"
        assert client.post("/api/services/ask", json={"text": text, "answers": {"side": "unknown"}}).json()["result"]["service"] is None
        assert client.post("/api/services/ask", json={"text": text, "answers": {"side": "mine"}}).json()["question"]["key"] == "instrument"
    assert decide(side="unknown")["outcome"] == "undetermined"
    for a in PATHS:
        if a["side"] == "unknown":
            assert list(a) == ["side"]


def test_mentioned_insolvency_is_not_passed_over(client, laws):
    body = {"text": "المدين قدم اعسار وانا لي عنده 50 ألف", "answers": {"side": "mine", "instrument": "judgment", "due": "yes", "debtor": "person"}}
    assert any("الإعسار" in g for g in client.post("/api/services/ask", json=body).json()["result"]["gaps"])


def test_merchant_limit_is_one_year_or_ten_with_a_written_bond(laws):
    for due in ("yes", "old"):
        r = decide("ordinary", due, "person", "trader_vs_person")
        p = next(p for p in r["points"] if "سنة" in p["text"] and "التاجر" in p["text"])
        assert "سند" in p["text"] and "عشر سنوات" in p["text"] and [x["label"] for x in p["refs"]] == ["المادة (297)", "المادة (298)"]
        assert not any(x["label"] == "المادة (295)" for q in r["points"] for x in q["refs"])


def test_bill_of_exchange_drawer_limit_is_one_year(laws):
    p = next(p for p in decide("note_registered", "yes", "person")["points"] if "3 سنوات" in p["text"])
    assert "القابل" in p["text"] and "الساحب" in p["text"] and "سنة" in p["text"] and "محرر السند لأمر" in p["text"]


def test_late_cheque_is_warned_and_unknown_age_is_not_passed_over(laws):
    assert any("7 أشهر" in g for g in decide("cheque", "late", "person")["gaps"])
    assert any("تاريخ الشيك" in g for g in decide("cheque", "unknown", "person")["gaps"])


def test_contradicting_or_missing_facts_leave_the_court_open(laws):
    for codes in (("company", "trader_vs_person"), ("company", "personal"), ("unknown", "personal")):
        r = decide("ordinary", "yes", *codes)
        assert r["court"] is None and any("لم تتحدد المحكمة" in g for g in r["gaps"])
    assert any("جهة حكومية" in g for g in decide("cheque", "recent", "unknown")["gaps"])


def test_partnership_dispute_is_commercial_but_real_estate_shares_are_not_assumed(laws):
    r = decide("ordinary", "yes", "person", "partnership")
    assert "عقد مشاركة" in said(r) and any("عقار" in g for g in r["gaps"]) and "محامٍ" in said(r)


def test_small_commercial_claims_go_up_to_one_million(laws):
    p = next(p for p in decide("ordinary", "yes", "company", "vs_trader_high")["points"] if "مصالحة" in p["text"])
    assert "مليون" in p["text"] and "المادة (237)" in [x["label"] for x in p["refs"]]


def test_place_of_the_court_when_the_defendant_has_no_residence(laws):
    for codes in (("person", "personal"), ("company", "traders")):
        assert "ليس له مكان إقامة في المملكة" in said(decide("ordinary", "yes", *codes))


def test_changing_an_answer_keeps_the_others(client, laws):
    full = {"side": "mine", "instrument": "ordinary", "due": "yes", "debtor": "person", "origin": "personal"}
    r = client.post("/api/services/ask", json={"topic": "money_claim", "answers": full | {"instrument": "cheque"}}).json()
    assert r["question"]["key"] == "cheque_age" and r["answers"] == {"side": "mine", "instrument": "cheque"}
    assert r["kept"] == full | {"instrument": "cheque"}
    r = client.post("/api/services/ask", json={"topic": "money_claim", "answers": r["kept"] | {"instrument": "none"}}).json()
    assert r["result"]["outcome"] == "lawsuit" and r["answers"]["origin"] == "personal"
    g = r["given"][1]
    assert g["key"] == "instrument" and g["code"] == "none" and g["number"] == 2 and g["why"] and {"code", "label"} <= set(g["options"][0])
    a, _ = make_user(client, plan="pro")
    url = f"/api/cases/{new_case(client, a, 'سلفت شخصاً خمسين ألف ريال قبل سنة ولم يرجعها حتى الآن')}/procedure"
    client.put(url, json={"answers": full}, headers=a)
    assert client.put(url, json={"answers": full | {"instrument": "cheque"}}, headers=a).status_code == 200
    assert client.get(url, headers=a).json()["kept"]["origin"] == "personal"  # تبقى بعد إعادة الفتح
    assert client.put(url, json={"answers": {"origin": "مخترع"}}, headers=a).status_code == 400


def test_enforcement_case_stays_an_enforcement_request(client, laws):
    a, _ = make_user(client, plan="pro")
    url = f"/api/cases/{new_case(client, a, 'كيف أقدم طلب تنفيذ حكم حضانة صادر لي من المحكمة')}/procedure"
    d = client.get(url, headers=a).json()
    assert d["topic"] == "enforcement" and d["question"]["key"] == "side"
    full = {"side": "mine", "instrument": "judgment", "due": "yes", "debtor": "person"}
    r = client.put(url, json={"answers": full, "topic": "enforcement"}, headers=a).json()
    assert r["result"]["service"]["code"] == "enforcement" and client.get(url, headers=a).json()["result"] == r["result"]
    assert client.put(url, json={"answers": {"role": "new"}, "topic": "lawsuit"}, headers=a).json()["result"]["service"]["code"] == "lawsuit"
    assert client.get(url, headers=a).json()["topic"] == "lawsuit"
    assert client.put(url, json={"answers": {"side": "mine"}, "topic": "money_claim"}, headers=a).json()["question"]["key"] == "instrument"


def test_cheque_is_payable_on_sight_and_its_short_limits_are_shown(laws):
    assert route.path({"side": "mine", "instrument": "cheque", "cheque_age": "recent"}) == ["side", "instrument", "cheque_age", "debtor"]
    r = decide("cheque", "recent", "person")
    labels = {(x["title"], x["label"]) for p in r["points"] for x in p["refs"]}
    assert {(route.PAPERS, f"المادة ({n})") for n in (102, 103, 116)} <= labels
    assert "6 أشهر" in said(r) and "10 سنوات" in said(r) and any("المدد" in g for g in r["gaps"])


def test_three_year_limit_is_shown_for_every_note(laws):
    for codes in (("note_registered", "yes", "person"), ("note_old", "yes", "person"), ("note_new", "yes", "person", "personal")):
        assert "3 سنوات" in said(decide(*codes)), codes
    assert "3 سنوات" not in said(decide("judgment", "yes", "person"))


def test_unknown_origin_explains_the_500k_line(laws):
    r = decide("ordinary", "yes", "company", "unknown")
    assert r["court"] is None and "500 ألف" in said(r) and "بين تاجرين" in said(r)


def test_old_commercial_claim_is_not_measured_by_the_civil_ten_years(laws):
    r = decide("ordinary", "old", "company", "traders")
    assert not any(x["title"] == route.CIVIL for p in r["points"] for x in p["refs"])
    assert any("5 سنوات" in g for g in r["gaps"])


def test_missing_service_is_said_not_hidden(laws):
    with db.tx() as c:
        c.execute("DELETE FROM services WHERE code='lawsuit'")
    try:
        r = decide("ordinary", "yes", "person", "personal")
        assert r["service"] is None and any("خطوات التقديم غير متاحة" in g for g in r["gaps"])
    finally:
        guide.load()


def test_changing_the_first_answer_keeps_the_questions_open(client, laws):
    a, _ = make_user(client, plan="pro")
    cid = new_case(client, a, "وصف لا يذكر نوع المطالبة ولا ما الذي أريد إنجازه بالضبط هنا")
    url = f"/api/cases/{cid}/procedure"
    assert client.get(url, headers=a).json()["topic"] is None
    client.put(url, json={"answers": {"side": "mine", "instrument": "judgment"}}, headers=a)
    r = client.put(url, json={"answers": {}}, headers=a).json()
    assert r["topic"] == "money_claim" and r["question"]["key"] == "side"


def test_saved_procedure_answers_are_readable_for_the_data_export(client):
    a, _ = make_user(client, plan="pro")
    cid = new_case(client, a, "سلفت شخصاً خمسين ألف ريال قبل سنة ولم يرجعها حتى الآن")
    assert route.saved_answers(cid) == []
    client.put(f"/api/cases/{cid}/procedure", json={"answers": {"side": "mine", "instrument": "ordinary", "due": "yes"}}, headers=a)
    assert route.saved_answers(cid) == [{"question": "المبلغ أو الحق لك أم عليك؟", "answer": "لي: أريد أن يصلني"}, {"question": "ما الذي يثبت المبلغ لديك؟", "answer": "عقد عادي أو فاتورة أو تحويل بنكي أو رسائل"},
                                        {"question": "هل حلّ موعد السداد أو التنفيذ؟", "answer": "نعم، ولم تمض عليه 10 سنوات"}]


def test_my_data_export_has_the_saved_procedure(client):
    a, _ = make_user(client, plan="pro")
    cid = new_case(client, a, "سلفت شخصاً خمسين ألف ريال قبل سنة ولم يرجعها حتى الآن")
    client.put(f"/api/cases/{cid}/procedure", json={"answers": {"side": "mine", "instrument": "cheque"}}, headers=a)
    case = next(c for c in client.get("/api/me/export", headers=a).json()["cases"] if c["id"] == cid)
    assert case["procedure_answers"] [1:] == [{"question": "ما الذي يثبت المبلغ لديك؟", "answer": "شيك"}]


def test_deleting_the_account_deletes_the_saved_procedure(client):
    a, _ = make_user(client, plan="pro")
    cid = new_case(client, a, "سلفت شخصاً خمسين ألف ريال قبل سنة ولم يرجعها حتى الآن")
    client.put(f"/api/cases/{cid}/procedure", json={"answers": {"side": "mine", "instrument": "cheque"}}, headers=a)
    assert client.post("/api/me/delete", json={"password": "Passw0rd1234"}, headers=a).status_code == 200
    assert db.q1("SELECT 1 FROM case_procedures WHERE case_id=?", (cid,)) is None


def test_deleted_staff_leaves_the_check_without_an_identity(client):
    h, uid = make_user(client, role="content_manager")
    try:
        assert client.post("/api/admin/services/lawsuit/check", json={"status": "verified", "note": "طابقت الصفحة"}, headers=h).status_code == 200
        assert client.post("/api/me/delete", json={"password": "Passw0rd1234"}, headers=h).status_code == 200
        assert db.q1("SELECT 1 FROM service_checks WHERE note='طابقت الصفحة' AND actor_id IS NULL")
        assert db.q1("SELECT 1 FROM service_checks WHERE actor_id=?", (uid,)) is None
    finally:
        with db.tx() as c:
            c.execute("DELETE FROM service_checks WHERE note='طابقت الصفحة'")


def test_answers_out_of_order_or_unknown_are_ignored():
    assert route.clean({"amount": "yes", "side": "mine", "instrument": "cheque", "origin": "bank", "due": "ربما"}) == {"side": "mine", "instrument": "cheque"}


# ------------------------------------------------------------------ القضية والعزل
def test_case_procedure_is_private_separate_from_analysis_and_deleted_with_the_case(client, laws):
    (a, _), (b, _) = make_user(client, plan="pro"), make_user(client, plan="pro")
    cid = new_case(client, a, "سلفت شخصاً خمسين ألف ريال قبل سنة ولم يرجعها حتى الآن")
    before = analyze(client, a, cid)
    url = f"/api/cases/{cid}/procedure"
    assert client.get(url, headers=a).json()["question"]["key"] == "side"
    answers = {"side": "mine", "instrument": "ordinary", "due": "yes", "debtor": "person", "origin": "personal"}
    assert client.put(url, json={"answers": answers}, headers=a).json()["result"]["outcome"] == "lawsuit"
    assert client.get(url, headers=a).json()["answers"] == answers
    assert client.get(url, headers=b).status_code == 404 and client.put(url, json={"answers": {}}, headers=b).status_code == 404 and client.get(url).status_code == 401
    assert client.put(url, json={"answers": {"instrument": "مخترع"}}, headers=a).status_code == 400
    after, case = analyze(client, a, cid), client.get(f"/api/cases/{cid}", headers=a).json()
    drop = ("analysis_id", "generated_at", "created_at")
    assert {k: v for k, v in before.items() if k not in drop} == {k: v for k, v in after.items() if k not in drop}
    assert "najiz.sa" not in json.dumps(after, ensure_ascii=False) and not {"instrument", "origin"} & {x["question_key"] for x in case["answers"]}
    assert client.delete(f"/api/cases/{cid}", headers=a).status_code == 200
    assert db.q1("SELECT 1 FROM case_procedures WHERE case_id=?", (cid,)) is None


def test_the_guide_never_touches_the_legal_library(client):
    def snap():
        return [tuple(r) for r in db.q("SELECT id, legal_status, current_version_id FROM documents")], db.q1("SELECT COUNT(*), TOTAL(LENGTH(text)) FROM articles")[:]
    before = snap()
    with db.tx() as c:
        c.execute("UPDATE services SET content_sha=''")
    assert guide.load() == [p.stem for p in FILES]
    assert snap() == before


def test_public_consultation_stores_nothing(client):
    text = "سلفت شخصاً مبلغاً فريداً زعفران"
    client.post("/api/services/ask", json={"text": text})
    dump = "\n".join(db.get_conn().iterdump())
    assert "زعفران" not in dump


# ------------------------------------------------------------------ من عليه المطالبة، والخدمات الأخرى
AGAINST = [
    ({"received": "lawsuit", "session": "before"}, "defence_memo"), ({"received": "lawsuit", "session": "after"}, "memo"), ({"received": "lawsuit", "session": "judged"}, "objection"),
    ({"received": "lawsuit", "session": "unknown"}, None), ({"received": "notice"}, "settlement"), ({"received": "nothing"}, "reconciliation"), ({"received": "unknown"}, None),
    ({"received": "enforcement", "need": "paid"}, "payment_proof"), ({"received": "enforcement", "need": "time"}, "postpone"), ({"received": "enforcement", "need": "dispute"}, None), ({"received": "enforcement", "need": "debt"}, None),
    ({"received": "enforcement", "need": "cannot", "trade": "yes"}, "bankruptcy"), ({"received": "enforcement", "need": "cannot", "trade": "no"}, None),
    ({"received": "enforcement", "need": "cannot", "trade": "unknown"}, None), ({"received": "enforcement", "need": "unknown"}, None),
]


@pytest.mark.parametrize("answers, code", AGAINST)
def test_the_one_being_claimed_against_gets_his_own_procedure(laws, answers, code):
    r = route.decide({"side": "against"} | answers)
    assert (r["service"] and r["service"]["code"]) == code and r["title"]
    assert r["service"] or r["gaps"]
    assert not {"lawsuit", "enforcement"} & {x["code"] for x in r["also"]}  # خطوات من يطالب لا تُقترح عليه
    if answers["received"] == "enforcement":
        assert "5 أيام عمل" in said(r)
    if "session" in answers:  # من بدأ من سؤال الدعوى يصل إلى النتيجة نفسها
        assert route.decide({"role": "reply", "session": answers["session"]}, "lawsuit") == r


def test_appeal_deadline_is_separate_from_the_service_time(laws):
    r = route.decide({"side": "against", "received": "lawsuit", "session": "judged"})
    assert "30 يوماً" in said(r) and "10 أيام" in said(r) and "سقط" in said(r)
    assert any("ليست مهلة الاعتراض" in n for n in r["service"]["notes"])


def test_disputing_an_enforcement_does_not_stop_it(laws):
    assert "لا توقف" in said(route.decide({"side": "against", "received": "enforcement", "need": "dispute"}))


@pytest.mark.parametrize("text, code", [
    ("كيف أسوي وكالة لأخوي", "agency"), ("ابغى اوكل محامي", "agency"), ("ابي اطلع حصر ورثة", "heirs"), ("كيف أستخرج صك حصر ورثة لوالدي", "heirs"), ("ابي افرغ ارض باسم ولدي", "property_transfer"),
    ("كيف أنقل ملكية شقة", "property_transfer"), ("فصلوني من العمل تعسفياً", "labour_settlement"), ("كيف أشتكي في مكتب العمل", "labour_settlement"),
    ("ابغى ارفع قضية عمالية", "labour_settlement"), ("كيف أقدم بلاغ تجاري", "commercial_report"), ("متجر إلكتروني غشني كيف أشتكي عليه", "commercial_report"),
    ("ابي اقدم طلب صلح", "reconciliation"), ("كيف أرسل إخطار مطالبة مالية", "claim_notice"), ("ابي اتنازل عن طلب التنفيذ", "end_enforcement"), ("كيف أستأنف حكم", "objection"),
    ("كيف أثبت سداد طلب تنفيذ", "payment_proof"), ("خسرت القضية وابي استأنف", "objection"), ("طلع الحكم مو لصالحي كيف استأنف", "objection"), ("صدر الحكم ضدي وابي اعترض", "objection"), ("ابغى اقدم استئناف على حكم", "objection"), ("خصمي قدم استئناف على حكم لصالحي", "objection"), ("ابي امهال من محكمة التنفيذ", "postpone"), ("ابي امهل المدين شهرين في التنفيذ", "postpone"), ("راعي المحل رفع علي شكوى في مكتب العمل", "labour_settlement"),
    ("الشركة فصلتني بدون سبب", "labour_settlement"), ("ابي ابيع بيتي كيف افرغه", "property_transfer"), ("ابي اقفل طلب التنفيذ لانه سدد لي", "end_enforcement"), ("سددت المبلغ لطالب التنفيذ بتحويل", "payment_proof"), ("كيف اقدم طلب افلاس لمؤسستي", "bankruptcy"),
])
def test_other_documented_services_are_found(client, laws, text, code):
    r = client.post("/api/services/ask", json={"text": text}).json()
    assert r["topic"] == code and r["result"] is None and r["question"]["key"] == "confirm_" + code  # لا خطوات قبل أن نعرف أنه صاحب الطلب
    r = client.post("/api/services/ask", json={"text": text, "topic": code, "answers": {"confirm_" + code: "yes"}}).json()
    assert r["result"]["service"]["code"] == code and r["result"]["service"]["items"]["step"]


@pytest.mark.parametrize("text", ["كيف اودع مذكرة رد في قضيتي", "القاضي طلب مني مذكرة بعد الجلسة"])
def test_a_memo_in_an_open_case_is_understood(client, laws, text):
    r = client.post("/api/services/ask", json={"text": text}).json()
    assert r["topic"] == "lawsuit" and r["question"]["key"] == "role" and r["result"] is None


@pytest.mark.parametrize("text", ["كيف استأنف الدراسة", "وش حكم التأخر عن الدوام", "ابي مذكرة رياضيات", "صدر حكم تحكيم وابي اعترض", "صدر حكم من ديوان المظالم وابي اعترض", "صدر حكم محكمين وابي اعترض",
                                  "طلع حكم المباراة وابي اعترض", "وصلتني مذكرة القبض من المحكمة", "مذكرة تفاهم بخصوص قضية فلسطين"])
def test_like_sounding_words_are_not_an_appeal_or_a_memo(client, laws, text):
    r = client.post("/api/services/ask", json={"text": text}).json()
    assert r["question"] is None and r["result"] is None


# جمل وجدها المراجع المستقل: صاحبها هو الطرف الآخر
@pytest.mark.parametrize("text", ["وصلني اخطار مطالبة مالية وش اسوي", "جاني اخطار مطالبة من شركة", "المحامي ارسل لي اخطار مطالبة", "موظف اشتكاني في مكتب العمل",
    "عاملي اشتكى علي في مكتب العمل وش الحل", "موظفتي تدعي اني فصلتها فصل تعسفي", "كسبت القضية وخصمي اعترض على الحكم", "خصمي استأنف الحكم", "كيف ارد على لائحة اعتراض على الحكم",
    "متجري جاه بلاغ تجاري وش اسوي", "الزبون بلغ عن متجري بلاغ تجاري", "سددت وما الغى التنفيذ", "كيف اثبت سداد القرض", "جاني طلب صلح من تراضي من خصمي", "كيف اتأكد ان الوكالة سارية",
    "ابي تسوية ودية مع البنك", "ابي اعترض على حكم ديوان المظالم", "ابي انقل عفشي من بيت لبيت", "ابي اطالب شركة قدمت على افلاس"])
def test_a_named_service_never_shows_steps_before_asking(client, laws, text):
    assert client.post("/api/services/ask", json={"text": text}).json()["result"] is None


def test_the_other_side_of_a_named_service_never_gets_its_steps(laws):
    for code in route.CONFIRM:
        for answer in {o["code"] for o in route.options("confirm_" + code)} - {"yes", "grant"}:
            r = route.decide({"confirm_" + code: answer}, code)
            assert (r["service"] or {}).get("code") != code and r["gaps"], (code, answer)
    assert route.decide({"confirm_claim_notice": "against"}, "claim_notice")["service"]["code"] == "settlement"


def test_the_creditor_may_grant_time_himself(laws):
    """صفحة الخدمة تتيحها لطالب التنفيذ وللمنفذ ضده."""
    r = route.decide({"confirm_postpone": "grant"}, "postpone")
    assert r["service"]["code"] == "postpone" and "أموالك" not in said(r) and "للسداد" not in r["title"]
    assert "لا أنت" not in route.decide({"confirm_postpone": "against"}, "postpone")["title"]


def test_a_gift_of_property_is_within_the_documented_service():
    labels = {o["code"]: o["label"] for o in route.options("confirm_property_transfer")}
    assert "أهبه" in labels["yes"] and "هبة" not in labels["other"]


def test_a_service_dropped_from_the_guide_says_so(client, laws):
    with db.tx() as c:
        c.execute("DELETE FROM services WHERE code='agency'")
    try:
        r = client.post("/api/services/ask", json={"text": "ابي وكالة", "topic": "agency", "answers": {"confirm_agency": "yes"}})
        assert r.status_code == 200 and r.json()["result"]["service"] is None and "غير متاحة" in r.json()["result"]["title"]
    finally:
        guide.load()


def test_denying_the_debt_is_not_called_an_enforcement_dispute(laws):
    r = route.decide({"side": "against", "received": "enforcement", "need": "debt"})
    assert r["service"] is None and "أصل" in r["title"] and "منازعة تنفيذ" not in r["title"]


def test_defendant_is_warned_when_the_case_is_not_in_the_courts_of_justice(laws):
    for step in ("before", "after"):
        assert "التسوية الودية" in said(route.decide({"role": "reply", "session": step}, "lawsuit"))


def test_a_named_service_answer_is_saved_with_the_case(client, laws):
    a, _ = make_user(client, plan="pro")
    url = f"/api/cases/{new_case(client, a, 'أبغى أسوي وكالة لأخوي يراجع عني المحكمة في قضيتي')}/procedure"
    assert client.get(url, headers=a).json()["topic"] == "agency"
    assert client.put(url, json={"answers": {"confirm_agency": "yes"}, "topic": "agency"}, headers=a).json()["result"]["service"]["code"] == "agency"
    assert client.get(url, headers=a).json()["result"]["service"]["code"] == "agency"
    assert client.put(url, json={"answers": {}, "topic": "مخترع"}, headers=a).status_code == 422


def test_topic_migration_keeps_saved_answers_both_ways(client):
    a, _ = make_user(client, plan="pro")
    ids = [new_case(client, a, "سلفت شخصاً 50 ألف ريال ولم يرجعها منذ سنة"), new_case(client, a, "أبغى أسوي وكالة لأخوي يراجع عني المحكمة")]
    for i, (answers, topic) in zip(ids, (({"side": "mine"}, "money_claim"), ({"confirm_agency": "yes"}, "agency"))):
        assert client.put(f"/api/cases/{i}/procedure", json={"answers": answers, "topic": topic}, headers=a).status_code == 200
    db.rollback("015_named_service_topics.sql")
    assert [tuple(r) for r in db.q("SELECT case_id, answers_json, topic FROM case_procedures WHERE case_id IN (?,?)", ids)] == [(ids[0], '{"side": "mine"}', "money_claim")]
    db.migrate()
    assert client.get(f"/api/cases/{ids[0]}/procedure", headers=a).json()["question"]["key"] == "instrument"


@pytest.mark.parametrize("text", ["كيف أفسخ وكالة", "ابي الغي الوكالة", "نقل ملكية سيارة", "وكالة سيارات تويوتا", "كيف أعترض على حكم تحكيم", "كيف اعترض على مخالفة"])
def test_a_similar_word_is_not_enough_for_steps(client, text):
    r = client.post("/api/services/ask", json={"text": text}).json()
    assert r["result"] is None and r["message"]


@pytest.mark.parametrize("text, key", [
    ("المؤجر يبي يطلعني من الشقة", "rent"), ("كيف أوثق عقد إيجار", "rent"), ("أبغى أشتكي على البنك", "bank"), ("أبغى قرض عقاري", "bank"), ("شركة التأمين رفضت التعويض", "insurance"),
    ("كيف أتظلم من قرار إداري", "government"), ("أبغى أجدد رخصة القيادة", "interior"), ("كيف أفتح سجل تجاري", "business"), ("كيف أعترض على الضريبة", "tax"), ("اشتراك التأمينات الاجتماعية", "social_insurance"),
])
def test_undocumented_requests_name_the_authority_and_invent_nothing(client, text, key):
    r = client.post("/api/services/ask", json={"text": text}).json()
    assert r["result"] is None and r["question"] is None and "لا نخمّن" in r["message"]
    assert r["authorities"][0]["key"] == key and r["authorities"][0]["url"].startswith("https://") and "steps" not in r["authorities"][0]


def test_undocumented_services_are_listed_apart(client):
    d = client.get("/api/services/undocumented").json()
    assert len(d) >= 8 and all({"key", "title", "authority", "url", "why"} == set(x) for x in d)
    assert not {x["key"] for x in d} & {s["code"] for s in client.get("/api/services").json()}


def test_wage_claim_starts_with_the_official_labour_settlement(laws):
    r = decide("ordinary", "yes", "company", "wage")
    assert r["service"]["code"] == "labour_settlement" and "العمالية" in r["court"] and "12 شهراً" in said(r)
    assert decide("ordinary", "yes", "company", "rent")["authorities"][0]["key"] == "rent"
    assert {x["key"] for x in decide("ordinary", "yes", "company", "bank")["authorities"]} == {"bank", "insurance"}


def test_every_service_is_listed_under_a_group(client):
    d = client.get("/api/services").json()
    assert {s["code"] for s in d} == {p.stem for p in FILES} and all(s["group"] for s in d) and len(d) >= 17


def test_related_services_exist_in_the_guide(laws):
    codes = {p.stem for p in FILES}
    for a in PATHS:
        assert {x["code"] for x in route.decide(a)["also"]} <= codes


def test_page_steps_cannot_be_dropped():
    service, evidence, _ = guide.read(guide.DATA / "agency.json")
    service["items"].remove(next(i for i in service["items"] if i["kind"] == "step"))
    assert any("لم يُنقل" in p for p in guide.problems(service, evidence))


def test_a_service_page_without_a_published_date_is_refused():
    service, evidence, _ = guide.read(guide.DATA / "agency.json")
    service["sources"][0]["published"] = None
    assert any("تاريخ" in p for p in guide.problems(service, evidence))


def test_a_new_lawsuit_warns_about_cases_that_do_not_start_there(laws):
    r = route.decide({"role": "new"}, "lawsuit")
    assert "جهة حكومية" in said(r) and r["authorities"][0]["key"] == "government" and "labour_settlement" in {x["code"] for x in r["also"]}


def test_ending_an_enforcement_is_for_the_creditor_only(client):
    r = client.post("/api/services/ask", json={"text": "ابي الغي طلب التنفيذ", "topic": "end_enforcement", "answers": {"confirm_end_enforcement": "against"}}).json()
    assert r["result"]["service"] is None and "payment_proof" in {x["code"] for x in r["result"]["also"]}


def test_following_an_existing_lawsuit_is_not_a_new_one(client, laws):
    r = client.post("/api/services/ask", json={"text": "كيف اقدم طلب تأجيل دعوى", "answers": {"role": "follow"}}).json()["result"]
    assert r["service"] is None and r["gaps"] and [x["code"] for x in r["also"]] == ["memo", "objection"]
