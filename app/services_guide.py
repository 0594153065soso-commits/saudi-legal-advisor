"""دليل الخدمات والإجراءات: تحميل الخدمات الموثقة والتحقق من كل بند فيها قبل عرضه.

القاعدة: لا يدخل بند (خطوة أو شرط أو رسم أو مدة…) إلا بنصه من مصدر رسمي محفوظ في evidence، وبترتيب المصدر نفسه.
المحتوى في app/services_data ويُحمّل إلى جداول 013 عند التشغيل. لا علاقة له بنصوص المكتبة ولا بحالة نفاذها.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from .db import q, q1, rows, tx

log = logging.getLogger("sla")
DATA = Path(__file__).parent / "services_data"
OFFICIAL_HOSTS = {"www.moj.gov.sa", "najiz.sa", "new.najiz.sa", "taswya.najiz.sa", "taradhi.moj.gov.sa", "srem.moj.gov.sa", "www.uqn.gov.sa",
                  "www.hrsd.gov.sa", "es.hrsd.gov.sa", "mc.gov.sa"}
GROUPS = {"المطالبة بالحق": ("lawsuit", "enforcement", "claim_notice", "reconciliation", "end_enforcement"),
          "من عليه مطالبة أو دعوى": ("defence_memo", "memo", "objection", "settlement", "payment_proof", "postpone", "bankruptcy"),
          "الوكالات والتركات والعقار": ("agency", "heirs", "property_transfer"),
          "العمل والتجارة": ("labour_settlement", "commercial_report")}
STALE_DAYS = 90
KINDS = ("about", "step", "condition", "document", "know", "fee", "duration", "channel", "after", "basis")
CHECK_STATUS = {"verified": "طابقت المصدر الرسمي", "changed": "تغيّرت لدى الجهة", "unreachable": "تعذر التحقق منها"}


def today() -> date:
    """اليوم بتوقيت السعودية."""
    return (datetime.now(timezone.utc) + timedelta(hours=3)).date()


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# عناوين صفحة الخدمة. الرسم والمدة والقناة لا تُقبل إلا من تحت عنوانها
SECTIONS = {"fee": ("رسوم الخدمة",), "duration": ("مدة تنفيذ الخدمة", "مدة الخدمة"), "channel": ("قنوات تقديم الخدمة", "قنوات الخدمة")}
COMPLETE = ("شروط الخدمة", "شروط الاستخدام", "الشروط", "المستندات المطلوبة", "يجب أن تعرف", "قنوات تقديم الخدمة", "قنوات الخدمة")
STEPS = "الخطوات"
HEADINGS = {*(h for names in SECTIONS.values() for h in names), *COMPLETE, STEPS}
NOT_CONTENT = {"فيديو خطوات الوصول للخدمة", "لا توجد معلومات مضافة لهذا القسم حالياً.", "لايوجد", "لا يوجد"}
MARK = re.compile(r"^(?:•|\.|\d+-)\s*")  # علامة التعداد في الصفحة، لا من النص
FIGURE = "كما هو موضح في الشكل التالي"  # إشارة إلى صورة لا نعرضها


def _lines(text: str) -> list[str]:
    return [ln for x in text.splitlines() if (ln := MARK.sub("", _flat(x)).removesuffix(FIGURE).strip())]


def _section(lines: list[str], heading: str) -> list[str]:
    if heading not in lines:
        return []
    rest = lines[lines.index(heading) + 1:]
    body = rest[:next((n for n, x in enumerate(rest) if x in HEADINGS), len(rest))]
    return body[:1] if heading in SECTIONS["fee"] + SECTIONS["duration"] else body


def _find(item: dict, lines: list[str]) -> int:
    """موضع البند: أسطر كاملة متتالية، أو مقتطف بكلمات كاملة من سطر واحد إن صرّح الملف بذلك. و-1 إن لم يوجد."""
    want = _lines(item["text"])
    if not want:
        return -1
    if item.get("excerpt"):
        cut = re.compile(rf"(?<!\w){re.escape(' '.join(want))}(?!\w)")
        return next((n for n, x in enumerate(lines) if cut.search(x)), -1)
    return next((n for n in range(len(lines)) if lines[n:n + len(want)] == want), -1)


def _page(evidence: str, page: int) -> str:
    m = re.search(rf"\[صفحة {page}\]\n(.*?)(?=\n\[صفحة |\Z)", evidence, re.S)
    return m[1] if m else ""


def _official(url: str) -> bool:
    u = urlparse(url)
    return u.scheme == "https" and u.hostname in OFFICIAL_HOSTS


def problems(service: dict, evidence: dict[str, str]) -> list[str]:
    """أسباب رفض الخدمة. القائمة الفارغة تعني أن كل بند منقول من مصدره وبترتيبه."""
    out = []
    if not _official(service.get("service_url", "")):
        out.append("رابط الخدمة ليس على موقع رسمي")
    sources = {s["key"]: s for s in service["sources"]}
    for key, s in sources.items():
        if not _official(s["url"]):
            out.append(f"{key}: المصدر ليس موقعاً رسمياً")
        try:
            if date.fromisoformat(s["captured_on"]) > today():
                out.append(f"{key}: تاريخ التحقق في المستقبل")
        except (KeyError, ValueError):
            out.append(f"{key}: لا تاريخ تحقق صحيحاً")
        if not s.get("published"):
            out.append(f"{key}: بلا تاريخ نشر أو تعديل، فلا نصفه بالحديث")
        if s["kind"] == "guide" and not s.get("sha256"):
            out.append(f"{key}: ملف بلا بصمة")
    if not any(i["kind"] == "step" for i in service["items"]):
        out.append("لا خطوات")
    last: dict[str, tuple[int, int]] = {}
    used: dict[str, set] = {}
    for n, i in enumerate(service["items"], 1):
        where, src = f"البند {n}", sources.get(i.get("source"))
        if i["kind"] not in KINDS:
            out.append(f"{where}: نوع غير معروف")
        if not src:
            out.append(f"{where}: بلا مصدر")
            continue
        text = evidence.get(src["key"], "")
        if src["kind"] == "guide":
            if not i.get("page"):
                out.append(f"{where}: بلا رقم صفحة")
                continue
            text = _page(text, i["page"])
        lines = _lines(text)
        at = _find(i, lines)
        if i["kind"] in SECTIONS and i["text"].strip() and (i.get("excerpt") or all(_find(i, _section(lines, h)) < 0 for h in SECTIONS[i["kind"]])):
            out.append(f"{where}: النص {'غير موجود في مصدره' if at < 0 else 'ليس تحت عنوانه في المصدر'}")
        elif at < 0:
            part = _flat(i["text"]) and any(_flat(i["text"]) in x for x in lines) and not i.get("excerpt")
            out.append(f"{where}: " + ("النص جزء من سطر في المصدر ولم يُصرَّح بأنه مقتطف" if part else "النص غير موجود في مصدره"))
        else:
            used.setdefault(src["key"], set()).update((i.get("page"), x) for x in ([lines[at]] if i.get("excerpt") else _lines(i["text"])))
            if i["kind"] == "step":
                spot = (i.get("page") or 0, at)
                if spot <= last.get(src["key"], (-1, -1)):
                    out.append(f"{where}: الخطوة بغير ترتيب المصدر")
                last[src["key"]] = spot
    # ما في الدليل الرسمي وشروط الصفحة يُنقل كله، فإسقاط خطوة خطأ كاختراعها. وخطوات الصفحة كذلك إن لم يكن معها دليل
    required = COMPLETE if any(s["kind"] == "guide" for s in sources.values()) else (*COMPLETE, STEPS)
    for key, src in sources.items():
        text = evidence.get(key, "")
        if src["kind"] == "guide":
            need = {(int(p), x) for p in re.findall(r"\[صفحة (\d+)\]", text) for x in _lines(_page(text, int(p)))}
        else:
            need = {(None, x) for h in required for x in _section(_lines(text), h) if x not in NOT_CONTENT}
        out += [f"{key}: سطر رسمي لم يُنقل: {x[:60]}" for _, x in sorted(need - used.get(key, set()), key=lambda t: (t[0] or 0, t[1]))]
    return out


def read(path: Path) -> tuple[dict, dict[str, str], str]:
    raw = path.read_text(encoding="utf-8")
    service = json.loads(raw)
    evidence = {s["key"]: (path.parent / "evidence" / s["evidence"]).read_text(encoding="utf-8") for s in service["sources"]}
    sha = hashlib.sha256("\0".join([raw, *evidence.values()]).encode()).hexdigest()
    return service, evidence, sha


def load(folder: Path = DATA) -> list[str]:
    """يحمّل ما تغيّر فقط. الخدمة التي لا تجتاز الفحص تُستبعد كلها ولا توقف المنصة."""
    done, valid = [], set()
    for path in sorted(folder.glob("*.json")):
        try:
            service, evidence, sha = read(path)
            bad = problems(service, evidence)
        except (OSError, KeyError, ValueError) as e:
            bad = [f"تعذرت قراءة الملف: {type(e).__name__}"]
        if bad:
            log.error("استُبعدت الخدمة %s: %s", path.stem, "؛ ".join(bad))
            continue
        code = service["code"]
        valid.add(code)
        old = q1("SELECT content_sha FROM services WHERE code=?", (code,))
        if old and old["content_sha"] == sha:
            continue
        with tx() as c:
            c.execute("DELETE FROM services WHERE code=?", (code,))
            c.execute("INSERT INTO services(code, title, authority, platform, service_url, notes_json, content_sha) VALUES (?,?,?,?,?,?,?)",
                      (code, service["title"], service["authority"], service["platform"], service["service_url"],
                       json.dumps(service.get("notes", []), ensure_ascii=False), sha))
            for s in service["sources"]:
                c.execute("""INSERT INTO service_sources(service_code, key, title, url, kind, published, captured_on, method, sha256, evidence)
                             VALUES (?,?,?,?,?,?,?,?,?,?)""",
                          (code, s["key"], s["title"], s["url"], s["kind"], s.get("published"), s["captured_on"], s["method"], s.get("sha256"), evidence[s["key"]]))
            count: dict[str, int] = {}
            for i in service["items"]:
                count[i["kind"]] = count.get(i["kind"], 0) + 1
                c.execute("INSERT INTO service_items(service_code, kind, position, stage, text, source_key, page) VALUES (?,?,?,?,?,?,?)",
                          (code, i["kind"], count[i["kind"]], i.get("stage"), i["text"], i["source"], i.get("page")))
            # أقدم المصادر هو تاريخ التحقق من الخدمة كلها
            captured = min(s["captured_on"] for s in service["sources"])
            if not c.execute("SELECT 1 FROM service_checks WHERE service_code=? AND actor_id IS NULL AND checked_on=?", (code, captured)).fetchone():
                c.execute("INSERT INTO service_checks(service_code, checked_on, status, note) VALUES (?,?,'verified',?)", (code, captured, "جُمعت من المصدر الرسمي"))
        done.append(code)
    with tx() as c:
        for r in c.execute("SELECT code FROM services").fetchall():
            if r["code"] not in valid:
                c.execute("DELETE FROM services WHERE code=?", (r["code"],))
    return done


def freshness(code: str) -> dict:
    """هل يصح عرض الخطوات على أنها الحالية؟ آخر تحقق ناجح عمره 90 يوماً على الأكثر، ولم يُسجَّل بعده تغيير أو تعذر."""
    checks = rows(q("SELECT checked_on, status, note FROM service_checks WHERE service_code=? ORDER BY checked_on DESC, id DESC", (code,)))
    verified = next((c["checked_on"] for c in checks if c["status"] == "verified"), None)
    state = checks[0]["status"] if checks else "unreachable"
    if state == "verified":
        state = "current" if (today() - date.fromisoformat(verified)).days <= STALE_DAYS else "stale"
    message = {
        "current": None,
        "stale": f"مضى أكثر من {STALE_DAYS} يوماً على آخر تحقق من هذه الخطوات، فأوقفنا عرضها لأنها قد تكون تغيّرت. اتبع صفحة الخدمة الرسمية.",
        "changed": "تغيّرت هذه الخدمة لدى الجهة بعد آخر تحقق، فأوقفنا عرض خطواتها القديمة. اتبع صفحة الخدمة الرسمية.",
        "unreachable": "تعذر علينا التحقق من هذه الخطوات في آخر محاولة، فأوقفنا عرضها. اتبع صفحة الخدمة الرسمية.",
    }[state]
    return {"state": state, "current": state == "current", "last_verified_on": verified, "last_checked_on": checks[0]["checked_on"] if checks else None,
            "message": message}


def listing() -> list[dict]:
    order = {code: (n, group) for n, (group, code) in enumerate((g, c) for g, codes in GROUPS.items() for c in codes)}
    found = rows(q("SELECT code, title, authority, platform, service_url FROM services"))
    return [{**r, "group": order.get(r["code"], (0, "أخرى"))[1], "freshness": freshness(r["code"])} for r in sorted(found, key=lambda r: order.get(r["code"], (99, ""))[0])]


def detail(code: str, staff: bool = False) -> dict | None:
    """staff: الموظف يرى الخطوات القديمة، ليقارنها بالصفحة الرسمية. غيره لا يرى إلا ما فُحص حديثاً."""
    s = q1("SELECT code, title, authority, platform, service_url, notes_json FROM services WHERE code=?", (code,))
    if not s:
        return None
    out = dict(s)
    out["notes"] = json.loads(out.pop("notes_json"))
    out["freshness"] = freshness(code)
    out["sources"] = rows(q("SELECT key, title, url, kind, published, captured_on, method, sha256 FROM service_sources WHERE service_code=? ORDER BY rowid", (code,)))
    urls = {x["key"]: x for x in out["sources"]}
    items: dict[str, list] = {k: [] for k in KINDS}
    for i in rows(q("SELECT kind, position, stage, text, source_key, page FROM service_items WHERE service_code=? ORDER BY kind, position", (code,))):
        src = urls[i["source_key"]]
        i["source_title"] = src["title"]
        i["source_url"] = src["url"] + (f"#page={i['page']}" if i["page"] else "")
        items[i.pop("kind")].append(i)
    if not out["freshness"]["current"] and not staff:  # لا نعرض قديماً ولا ما تعذر فحصه ولا ما تغيّر
        out["notes"] = []
        items = {k: (v if k in ("about", "basis") else []) for k, v in items.items()}
    out["items"] = items
    return out


def record_check(code: str, status: str, note: str, actor_id: int) -> dict:
    with tx() as c:
        c.execute("INSERT INTO service_checks(service_code, checked_on, status, note, actor_id) VALUES (?,?,?,?,?)", (code, today().isoformat(), status, note, actor_id))
    return freshness(code)
