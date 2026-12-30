"""الجمع من جريدة أم القرى: متن النص وحده، تاريخ النشر وبدء العمل، وما يمنع الاعتماد. النصوص اصطناعية."""
import datetime as dt

import pytest

from app import analysis, auto_approval, collector, legal_registry as reg, library
from app.db import q1, tx
from tests.test_collection import fake

OK = collector.Resp(200, b"User-agent: *\nDisallow: /ajax/\n", "text/plain")


def page(title, body, day):
    return (f"<html><head><title>1 - {title} | جريدة أم القرى</title></head><body><div>نسخ الرابط</div><h1>{title}</h1>"
            f"<div>1448-1-01</div><div>الموافق</div><div>{day:%d-%m-%Y}</div><div>{body}</div>"
            "<div>{{ art.hijri_date }}</div><div>اقرأ أيضاً</div><div>المادة الرابعة: خبر آخر</div></body></html>").encode()


def body(last):
    return ("<p>المادة الأولى: يقصد بالعبارات الآتية المعاني المبينة أمامها في هذا النص الاصطناعي المعد للاختبار فقط ولا يمثل نصاً رسمياً.</p>"
            "<p>المادة الثانية: يسري النص الاصطناعي على العقود الاصطناعية بين الأطراف الافتراضية المذكورة في هذا الاختبار دون غيرها من العقود.</p>"
            f"<p>المادة الثالثة: {last}</p>")


def add(title, url):
    with tx() as c:
        return c.execute("""INSERT INTO collection_targets(title, sector_code, expected_class, expected_doc_type, source_domain, official_url, origin, status)
                            VALUES (?,'civil','binding_law','law','uqn.gov.sa',?,'test','pending')""", (title, url)).lastrowid


def run(title, n, last, day):
    url = f"https://www.uqn.gov.sa/details?p={n}"
    f = fake({"https://www.uqn.gov.sa/robots.txt": OK,
              url: collector.Resp(200, page(title, body(last), day), "text/html", {"final_host": "www.uqn.gov.sa"})})
    res = collector.fetch_target(add(title, url), f)
    return res, dict(q1("SELECT * FROM documents WHERE id=?", (res["document_id"],)))


def test_body_only_and_dates(client):
    res, d = run("نظام اصطناعي للجريدة 1", 990001, "يُعمل بالنظام بعد (تسعين) يوماً من تاريخ نشره في الجريدة الرسمية.", dt.date(2024, 1, 1))
    text = q1("SELECT full_text FROM document_versions WHERE id=?", (res["version_id"],))["full_text"]
    assert "اقرأ أيضاً" not in text and "نسخ الرابط" not in text and "خبر آخر" not in text
    assert (d["published_at"], d["effective_at"]) == (None, None), "تاريخ الموقع قد يسبق العدد المطبوع، فلا يُعرض تاريخ مؤكد"
    assert "2024-01-01" in d["status_evidence"] and "قرابة 2024-03-31" in d["status_evidence"]
    assert not any("بدء العمل" in r for r in res["auto_reasons"])
    assert d["title"] == "نظام اصطناعي للجريدة 1"
    assert not res["auto_approved"], "الجريدة لا تذكر حالة النفاذ الحالية، فلا يُعتمد آلياً"


def test_law_not_yet_in_force_is_blocked(client):
    today = dt.date.today()
    res, d = run("نظام اصطناعي للجريدة 2", 990002, "يعمل بهذا النظام بعد مضي (مائة وثمانين) يومًا من تاريخ نشره.", today)
    assert (today + dt.timedelta(days=180)).isoformat() in d["status_evidence"]
    assert any("لم يثبت بدء العمل به" in r for r in res["auto_reasons"])


def test_print_lag_margin(client):
    """مدة مضت حسب تاريخ الموقع قد لا تكون مضت حسب العدد المطبوع."""
    day = dt.date.today() - dt.timedelta(days=100)
    res, _ = run("نظام اصطناعي للجريدة 4", 990004, "يعمل بهذا النظام بعد (تسعين) يوماً من تاريخ نشره.", day)
    assert any("لم يثبت بدء العمل به" in r for r in res["auto_reasons"])


@pytest.mark.parametrize("last,expected", [
    ("يُنشر النظام في الجريدة الرسمية، ويُعمل به من تاريخ نشره.", "2024-01-01"),
    ("يصدر الوزير اللائحة خلال (تسعين) يوماً من تاريخ نشر النظام.", None),
    ("يعمل بها من تاريخ العمل بالنظام.", None),
    ("يعمل بالنظام بعد (مدة يحددها الوزير) يوماً من تاريخ نشره.", None),
])
def test_effective_date_is_not_guessed(last, expected):
    assert collector.effective_date(last, dt.date(2024, 1, 1)) == expected


def test_missing_article_number_fails_quality():
    t = "\n".join(f"المادة ({i}): نص اصطناعي" for i in (1, 2, 4, 5))
    c = auto_approval.quality_checks(t, "binding_law", "html", None)["articles"]
    assert not c["ok"] and "ينقصها: 3" in c["detail"]


def test_gazette_is_tried_when_primary_site_drops_connection(client):
    title = "نظام الأسماء الاصطناعية"
    boe, uqn = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/synthetic-fallback/1", "https://www.uqn.gov.sa/details?p=990003"
    f = fake({"https://laws.boe.gov.sa/robots.txt": collector.FetchError("error", "Connection reset by peer"),
              "https://www.uqn.gov.sa/robots.txt": OK,
              uqn: collector.Resp(200, page(title, body("نص."), dt.date(2024, 1, 1)), "text/html", {"final_host": "www.uqn.gov.sa"})})
    reg.BOE_DISCOVERED[title], reg.UQN_DISCOVERED[title] = boe, uqn
    try:
        res = collector.fetch_target(add(title, boe), f)
    finally:
        del reg.BOE_DISCOVERED[title], reg.UQN_DISCOVERED[title]
    assert res["status"] == "downloaded"
    assert q1("SELECT official_url FROM documents WHERE id=?", (res["document_id"],))["official_url"] == uqn


def test_robots_read_once_per_site():
    f = fake({"*": collector.FetchError("error", "reset")})
    c = collector._cache_robots(f)
    for _ in range(3):
        with pytest.raises(collector.FetchError):
            c("https://laws.boe.gov.sa/robots.txt")
    assert len(f.calls) == 1


def test_owner_approved_gazette_text_is_used_with_warning(client, monkeypatch):
    """قرار المالك D14: النص المذكور في القائمة المغلقة يُستخدم، بحالة غير متحقق منها وتنبيه ظاهر."""
    monkeypatch.setattr(collector.reg, "GAZETTE_WITH_WARNING", {f"https://www.uqn.gov.sa/details?p={n}" for n in (990010, 990012, 990013)})
    past, last = dt.date(2024, 1, 1), "يعمل بهذا النظام بعد (تسعين) يوماً من تاريخ نشره."
    res, d = run("نظام اصطناعي للجريدة 10", 990010, last, past)
    try:
        assert res["auto_approved"] and d["approval_mode"] == "auto_gazette"
        assert d["legal_status"] == "unverified" and d["status_verified_at"] is None, "لا يُدّعى أنه نافذ"
        ok = lambda: q1(f"SELECT 1 x FROM documents d LEFT JOIN sources s ON s.id=d.source_id WHERE d.id=? AND {library.eligibility_clause(strict=True)}", (d["id"],))
        assert ok()
        a = q1("SELECT id, text FROM articles WHERE version_id=? AND article_no=2", (res["version_id"],))
        cit, err = analysis.verify_citation({"article_id": a["id"], "quote": a["text"][-40:]}, {a["id"]: {}})
        assert err is None and cit["approval_label"] == auto_approval.GAZETTE_LABEL
        # نص خارج القائمة، ونص لم يبدأ العمل به: يبقيان قيد المراجعة
        assert not run("نظام اصطناعي للجريدة 11", 990011, last, past)[0]["auto_approved"]
        assert not run("نظام اصطناعي للجريدة 12", 990012, last, dt.date.today())[0]["auto_approved"]
        assert not run("نظام اصطناعي للجريدة 13", 990013, "يُنشر هذا النص في الجريدة.", past)[0]["auto_approved"]
        with tx() as c:
            c.execute("UPDATE documents SET legal_status='repealed' WHERE id=?", (d["id"],))
        assert not ok(), "الإلغاء يوقف الاستخدام فوراً"
    finally:
        with tx() as c:
            c.execute("UPDATE documents SET is_enabled=0 WHERE id=?", (d["id"],))
        library._INDEX.invalidate()


def test_crawl_delay_is_honoured_between_requests_to_the_same_site(monkeypatch):
    slept = []
    monkeypatch.setattr(collector.time, "sleep", slept.append)
    monkeypatch.setattr(collector.time, "monotonic", lambda: 100.0)
    f = fake({"https://laws.boe.gov.sa/robots.txt": collector.Resp(200, b"User-agent: *\nCrawl-delay: 10\nDisallow: /private/\n"),
              "*": collector.Resp(200, b"x")})
    c = collector._cache_robots(f, polite=True)
    c("https://laws.boe.gov.sa/robots.txt")
    c("https://laws.boe.gov.sa/a")
    c("https://www.uqn.gov.sa/b")
    assert slept == [10.0]
    c = collector._cache_robots(f)
    c("https://laws.boe.gov.sa/robots.txt")
    c("https://laws.boe.gov.sa/a")
    assert slept == [10.0], "استيراد الحزمة لا يطلب من الموقع شيئاً فلا ينتظر"


def test_a_date_inside_the_text_is_not_the_start_of_the_whole_document():
    # لائحة المؤسسات التعليمية الخاصة (uqn 4002248): النماذج يُعمل بها من نشرها، واللائحة نفسها من نفاذ النظام
    day = dt.date(2026, 10, 30)
    inner = "المادة الثالثة والعشرون:\nتُنشر النماذج والأدلة، ويُعمل بها من تاريخ نشرها، أو من التاريخ المحدد فيها.\n"
    assert collector.effective_date(inner + "المادة الخامسة والعشرون:\nيُعمل بهذه اللائحة من تاريخ نفاذ النظام.", day) is None
    assert collector.effective_date(inner + "تنشر اللائحة في الجريدة الرسمية، ويعمل بها بعد (ثلاثين) يومًا من تاريخ نشرها.", day) == "2026-11-29"


def test_a_held_law_enters_from_its_saved_page_once_it_starts(client, monkeypatch):
    """بلا اتصال: النص محفوظ أصلاً، فإذا بدأ العمل به أُعيد فحصه بالشروط نفسها. وما لم يبدأ يبقى."""
    monkeypatch.setattr(collector.reg, "GAZETTE_WITH_WARNING", {f"https://www.uqn.gov.sa/details?p={k}" for k in (990031, 990032)})
    last, today = "يعمل بهذا النظام بعد (تسعين) يوماً من تاريخ نشره.", dt.date.today()
    (a, da), (b, db_) = run("نظام اصطناعي للجريدة 31", 990031, last, today), run("نظام اصطناعي للجريدة 32", 990032, last, today)
    assert not a["auto_approved"] and not b["auto_approved"]
    monkeypatch.setitem(collector.reg.GAZETTE_STARTS, "https://www.uqn.gov.sa/details?p=990031", (today.isoformat(), "قرار اصطناعي"))
    out = collector.recheck_held()
    assert "نظام اصطناعي للجريدة 31" in out["entered"] and "نظام اصطناعي للجريدة 32" in out["still_held"]
    d = q1("SELECT * FROM documents WHERE id=?", (da["id"],))
    assert d["approval_mode"] == "auto_gazette" and d["legal_status"] == "unverified"
    assert "قرار اصطناعي" in d["status_evidence"]
    assert "نظام اصطناعي للجريدة 31" not in collector.recheck_held()["entered"]
    with tx() as c:
        c.execute("UPDATE documents SET is_enabled=0 WHERE id IN (?,?)", (da["id"], db_["id"]))
    library._INDEX.invalidate()
