"""مسار جمع الوثائق الرسمية: حصر، فحص وصول، تنزيل، بصمة، استخراج، تسجيل كل فشل.

قواعد ثابتة (من «قواعد لا يجوز تجاوزها»):
  - لا يُنزَّل إلا من نطاق مسجل في سجل المصادر (قائمة مغلقة)، ولا يُتجاوز تسجيل دخول أو حماية.
  - يُقرأ robots.txt قبل أي تنزيل؛ إن منع المسار أو تعذر قراءته لسبب غير «غير موجود» لا نُنزّل.
  - الوثيقة لا تُعد «مستوردة» إلا بعد تنزيل فعلي وحفظ الأصل وبصمته. كل ما عدا ذلك يُسجل فشلاً بسببه.
  - لا اعتماد آلياً أبداً: كل وثيقة مجموعة تدخل «قيد المراجعة» وحالتها النظامية «تحتاج إلى تحقق».
  - إعادة التشغيل آمنة: البصمة نفسها لا تُنشئ وثيقة ثانية.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html as htmllib
import logging
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from . import authority, auto_approval, legal_registry as reg
from . import amended, boe, gazette_amend, library, pdf_articles, pdf_layout, readings
from .db import q, q1, rows, tx

log = logging.getLogger("sla.collect")
USER_AGENT = "SaudiLegalAdvisorCollector/0.1 (+official-sources-indexing; respects robots.txt)"
MAX_BYTES = 30 * 1024 * 1024


@dataclass
class Resp:
    status: int
    content: bytes
    content_type: str = ""
    headers: dict = field(default_factory=dict)


class FetchError(Exception):
    def __init__(self, outcome: str, detail: str, http_status: int | None = None):
        super().__init__(detail)
        self.outcome, self.detail, self.http_status = outcome, detail, http_status


Fetcher = Callable[[str], Resp]


def _tls_verify():
    """على ويندوز تُستخدم شهادات النظام (truststore) لأن بعض المواقع الحكومية لا ترسل سلسلة شهادتها كاملة وويندوز يكملها.
    التحقق من الشهادة مفعّل في الحالتين."""
    if sys.platform == "win32":
        try:
            import ssl

            import truststore
            return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except ImportError:
            pass
    return True


def http_fetch(url: str, timeout: float = 30.0) -> Resp:
    """جلب حقيقي عبر httpx (يحترم إعدادات الوكيل في البيئة). يحوّل الأخطاء إلى أسباب مفهومة."""
    import httpx
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout, verify=_tls_verify(), headers={"User-Agent": USER_AGENT}) as c:
            with c.stream("GET", url) as r:
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > MAX_BYTES:
                        raise FetchError("error", f"الملف أكبر من الحد ({MAX_BYTES // 1048576} ميجابايت)")
                final_host = urlparse(str(r.url)).hostname
                return Resp(r.status_code, bytes(buf), r.headers.get("content-type", ""), {"final_host": final_host or ""})
    except FetchError:
        raise
    except httpx.ProxyError as e:
        raise FetchError("blocked_by_network", f"رفض وكيل الشبكة في بيئة التشغيل الاتصال بالمضيف: {e}")
    except httpx.TimeoutException:
        raise FetchError("timeout", "انتهت مهلة الاتصال")
    except httpx.HTTPError as e:
        raise FetchError("error", f"{type(e).__name__}: {e}")


# ------------------------------------------------------------------ مزامنة السجل (آمنة للتكرار)
def sync_registry() -> dict:
    """يضيف القطاعات والجهات الإضافية والأهداف إن لم تكن موجودة، ويصنف الوثائق القائمة غير المصنفة.
    لا يعدّل ولا يحذف أي صف قائم."""
    added = {"sectors": 0, "sources": 0, "targets": 0}
    with tx() as c:
        for i, (code, name, parent, dom) in enumerate(reg.SECTORS):
            cur = c.execute("INSERT OR IGNORE INTO legal_sectors(code, name_ar, parent_code, case_domain_code, sort_order) VALUES (?,?,?,?,?)",
                            (code, name, parent, dom, i))
            added["sectors"] += cur.rowcount
        for name, cat, dom, url, kind in reg.EXTRA_SOURCES:
            if not c.execute("SELECT 1 FROM sources WHERE name_ar=?", (name,)).fetchone():
                c.execute("""INSERT INTO sources(name_ar, category, allowed_domain, home_url, access_method, source_kind, access_notes)
                             VALUES (?,?,?,?, 'manual', ?, 'أضيف من سجل الحصر المرحلي؛ لم تُراجع شروطه ولم يُتحقق من الوصول إليه بعد.')""",
                          (name, cat, dom, url, kind))
                added["sources"] += 1
        for dom, kind in reg.SOURCE_KIND_BY_DOMAIN.items():
            c.execute("UPDATE sources SET source_kind=? WHERE allowed_domain=? AND source_kind='regulator' AND category!='منصة معاملات'", (kind, dom))
        for t in reg.TARGETS:
            cur = c.execute("""INSERT OR IGNORE INTO collection_targets(title, sector_code, expected_class, expected_doc_type, source_domain,
                               official_url, priority, origin, status) VALUES (?,?,?,?,?,?,?,?,?)""",
                            (t["title"], t["sector_code"], t["expected_class"], t["expected_doc_type"], t["source_domain"],
                             t["official_url"], t["priority"], t["origin"], "pending" if t["official_url"] else "url_unknown"))
            added["targets"] += cur.rowcount
        for t in reg.TARGETS:
            if t["official_url"]:
                # تعبئة رابط اكتُشف لاحقاً لهدف لم يكن له رابط (لا يمس هدفاً جُمع أو له رابط)
                cur = c.execute("""UPDATE collection_targets SET official_url=?, status='pending', last_error=NULL
                                   WHERE title=? AND sector_code=? AND official_url IS NULL AND status='url_unknown' AND document_id IS NULL""",
                                (t["official_url"], t["title"], t["sector_code"]))
                added["urls_filled"] = added.get("urls_filled", 0) + cur.rowcount
        for dt, cls in reg.DOC_TYPE_TO_CLASS.items():
            c.execute("UPDATE documents SET doc_class=? WHERE doc_type=? AND doc_class='unclassified'", (cls, dt))
    return added


# ------------------------------------------------------------------ أدوات
# نطاق قديم تحوله الجهة نفسها إلى نطاقها الحكومي، والنطاقان مسجلان في المصادر
SAME_AUTHORITY = {"cma.org.sa": "cma.gov.sa"}


def _host_in(host: str | None, dom: str) -> bool:
    if not host:
        return False
    h, d = host.lower().rstrip("."), dom.lower().strip(".")
    return bool(d) and (h == d or h.endswith("." + d))


def source_for_url(url: str) -> dict | None:
    """أطول نطاق مسجل يطابق مضيف الرابط (قائمة مغلقة)."""
    host = urlparse(url).hostname
    best = None
    for s in rows(q("SELECT id, name_ar, allowed_domain, status, source_kind FROM sources")):
        if _host_in(host, s["allowed_domain"]) and (best is None or len(s["allowed_domain"]) > len(best["allowed_domain"])):
            best = s
    return best


def _log(run_id: str, kind: str, url: str, outcome: str, *, source_id=None, target_id=None, http_status=None, detail=None, nbytes=None, digest=None):
    with tx() as c:
        c.execute("""INSERT INTO collection_attempts(run_id, kind, source_id, target_id, url, outcome, http_status, detail, bytes, sha256)
                     VALUES (?,?,?,?,?,?,?,?,?,?)""", (run_id, kind, source_id, target_id, url, outcome, http_status, (detail or "")[:1000], nbytes, digest))


def new_run_id() -> str:
    return "RUN-" + library.now_iso().replace(":", "").replace("-", "") + "-" + uuid.uuid4().hex[:6]


def robots_allows(url: str, fetch: Fetcher, run_id: str, source_id=None, target_id=None) -> bool:
    p = urlparse(url)
    robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
    try:
        r = fetch(robots_url)
    except FetchError as e:
        _log(run_id, "robots", robots_url, e.outcome, source_id=source_id, target_id=target_id, detail=e.detail)
        return False
    if r.status in (404, 410):
        _log(run_id, "robots", robots_url, "ok", source_id=source_id, target_id=target_id, http_status=r.status, detail="لا يوجد robots.txt")
        return True
    if r.status >= 400:
        _log(run_id, "robots", robots_url, "http_error", source_id=source_id, target_id=target_id, http_status=r.status,
             detail="تعذرت قراءة robots.txt؛ لا تنزيل احتياطاً")
        return False
    rp = RobotFileParser()
    rp.parse(r.content.decode("utf-8", "replace").splitlines())
    ok = rp.can_fetch(USER_AGENT, url)
    _log(run_id, "robots", robots_url, "ok" if ok else "robots_disallow", source_id=source_id, target_id=target_id, http_status=r.status)
    return ok


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "header", "footer", "form", "svg"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


# «<![if IE]>» وما شابهه من بقايا Word: بعض إصدارات بايثون توقف القراءة كلها عنده
_MARKED_SECTION = re.compile(r"<!\[(?!CDATA\[)[^>]*>")


def html_source(data: bytes) -> str:
    return _MARKED_SECTION.sub("", data.decode("utf-8", "replace"))


def html_to_text(data: bytes) -> str:
    raw = html_source(data)
    p = _Text()
    p.feed(raw)
    text = htmllib.unescape("".join(p.out))
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


GAZETTE_DOMAIN = "uqn.gov.sa"
BOE_DOMAIN = "laws.boe.gov.sa"
_GAZETTE_HEAD = re.compile(r"\n\s*(1[34]\d\d-\d{1,2}-\d{1,2})\s+الموافق\s+(\d{2})-(\d{2})-(\d{4})\s*\n")
_DAYS = {"ثلاثين": 30, "ستين": 60, "تسعين": 90, "مائه وعشرين": 120, "مائه وثمانين": 180}


def parse_gazette(page_text: str) -> dict | None:
    """صفحة جريدة أم القرى: العنوان الرسمي وتاريخ النشر ومتن النص وحده دون أزرار الموقع وقائمة «اقرأ أيضاً»."""
    head = _GAZETTE_HEAD.search(page_text)
    title = re.sub(r"^\d+\s*-\s*", "", page_text.split("\n", 1)[0].split("|")[0]).strip()
    if not head or not title:
        return None
    body = page_text[head.end():]
    end = min((i for i in (body.find("{{ art."), body.find("جميع الحقوق محفوظة لجريدة أم القرى")) if i >= 0), default=len(body))
    published = dt.date(int(head[4]), int(head[3]), int(head[2]))
    return {"title": title, "text": body[:end].strip(), "site_date": published.isoformat(),
            "starts_about": effective_date(body[:end], published)}


# تاريخ الصفحة هو تاريخ إضافتها إلى الموقع، وقد يسبق العدد المطبوع الذي تُحسب منه مدة النفاذ:
# نظام الشركات أُضيف في 2022-07-04 ونُشر في 2022-07-22. لذلك لا يُحفظ تاريخ نشر ولا نفاذ مؤكد، ويُضاف هامش قبل اعتبار المدة قد مضت.
PRINT_LAG = dt.timedelta(days=45)


def gazette_evidence(g: dict) -> str:
    if g.get("start_proof"):
        return f"يبدأ العمل بها في {g['starts_about']} بحسب {g['start_proof']}."
    note = f"أُضيف النص إلى موقع أم القرى في {g['site_date']}، وهو ليس بالضرورة تاريخ العدد المطبوع."
    return note + (f" بدء العمل التقديري: قرابة {g['starts_about']}." if g["starts_about"] else " لم يُقرأ من النص موعد بدء العمل.")


def not_started(g: dict | None) -> list[str]:
    if not g or not g["starts_about"]:
        return []
    starts = dt.date.fromisoformat(g["starts_about"])
    if g.get("start_proof"):       # تاريخ من قرار الاعتماد نفسه، فلا هامش للعدد المطبوع
        return [f"لم يبدأ العمل به بعد: يبدأ في {starts} بحسب {g['start_proof']}"] if starts > dt.date.today() else []
    if starts + PRINT_LAG <= dt.date.today():
        return []
    return [f"لم يثبت بدء العمل به: يبدأ قرابة {g['starts_about']} بحسب نصه وتاريخ إضافته إلى الموقع"]


def _merge_decree(text: str, url: str, fetch, run_id: str, source_id: int, target_id: int) -> tuple[str, dict] | None:
    """يجلب قرار التعديل من الموقع نفسه ويدمجه. None إن تعذر الجلب أو لم تُعرف كل المواد التي يمسها."""
    if not robots_allows(url, fetch, run_id, source_id, target_id):
        return None
    try:
        r = fetch(url)
    except FetchError as e:
        _log(run_id, "download", url, e.outcome, source_id=source_id, target_id=target_id, detail=e.detail)
        return None
    ok = r.status < 400 and _host_in(r.headers.get("final_host") or urlparse(url).hostname, GAZETTE_DOMAIN)
    _log(run_id, "download", url, "ok" if ok else "http_error", source_id=source_id, target_id=target_id, http_status=r.status,
         nbytes=len(r.content), digest=hashlib.sha256(r.content).hexdigest(), detail="قرار تعديل")
    decree = parse_gazette(html_to_text(r.content)) if ok else None
    return gazette_amend.apply(text, decree["text"]) if decree else None


def effective_date(text: str, published: dt.date) -> str | None:
    """تقدير بدء العمل كما يذكره آخر النص: «يعمل به بعد (مائة وثمانين) يوماً من تاريخ نشره». إن لم تُقرأ الصيغة يعيد None (لا تخمين)."""
    t = re.sub(r"[\u064B-\u0652\u200e\u200f]", "", text)[-1500:].replace("ة", "ه")
    m = None
    for m in re.finditer(r"يعمل\s+(?:بهذا\s+النظام|بالنظام|باللائحه|به|بها)\s+(?:(?:بعد|بمضي)\s+(?:مضي\s+)?\(?([^()]{3,20}?)\)?\s+يوما?\s+)?من\s+تاريخ\s+نشر", t):
        pass
    # بعده بدء مربوط بنفاذ نظام آخر: ما قُرئ يخص نماذج أو جداول داخل النص، لا النص كله
    if not m or re.search(r"يعمل\s+(?:بهذه\s+)?(?:اللائحه|باللائحه|بها|به)\s+(?:اعتبارا\s+)?من\s+تاريخ\s+(?:نفاذ|العمل|سريان)", t[m.end():]):
        return None
    if not m[1]:
        return published.isoformat()
    days = _DAYS.get(re.sub(r"\s+", " ", m[1]).strip())
    return (published + dt.timedelta(days=days)).isoformat() if days else None


def detect_kind(resp: Resp) -> tuple[str, str]:
    """(mime, اسم ملف) من البصمة الفعلية أولاً ثم نوع المحتوى."""
    b = resp.content
    if b.startswith(b"%PDF-"):
        return "application/pdf", "original.pdf"
    if b.startswith(b"PK\x03\x04"):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "original.docx"
    ct = resp.content_type.lower()
    if "html" in ct or b.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
        return "text/html", "original.html"
    if ct.startswith("text/plain"):
        return "text/plain", "original.txt"
    if "json" in ct or b.lstrip()[:1] == b"{":
        return "application/json", "original.json"
    return "application/octet-stream", "original.bin"


def extract(mime: str, filename: str, data: bytes) -> tuple[str, str, str | None]:
    """(النص، طريقة الاستخراج، سبب الفشل إن وجد)."""
    from . import files as filesvc
    try:
        if mime == "text/html":
            t = html_to_text(data)
            return t, "html", None if t else "صفحة بلا نص قابل للاستخراج"
        if mime in ("application/pdf", "text/plain") or mime.endswith("document"):
            filesvc.sniff(filename, data)
            if mime == "application/pdf" and (t := pdf_layout.extract(data)):
                return t, "pdf-layout", None
            t, method = filesvc.extract_text(mime, data)
            if not t:
                return "", "ocr-required", "ملف مصور يحتاج OCR (محرك OCR العربي قرار مفتوح D4)"
            return t, method, None
        return "", "unsupported", f"نوع غير مدعوم: {mime}"
    except Exception as e:  # noqa: BLE001 — يُسجل السبب ولا يوقف الجولة
        return "", "failed", f"{type(e).__name__}: {e}"


# ------------------------------------------------------------------ العمليات
def check_sources(fetch: Fetcher | None = None, run_id: str | None = None, delay: float = 0.0) -> dict:
    """محاولة وصول فعلية إلى الصفحة الرئيسية لكل جهة، وتسجيل النتيجة. لا يغير حالة اعتماد الجهة."""
    fetch = fetch or http_fetch
    run_id = run_id or new_run_id()
    summary: dict[str, int] = {}
    for s in rows(q("SELECT id, home_url FROM sources ORDER BY id")):
        try:
            r = fetch(s["home_url"])
            outcome = "reachable" if r.status < 400 else "unreachable"
            detail = f"HTTP {r.status}"
            _log(run_id, "source_check", s["home_url"], "ok" if r.status < 400 else "http_error", source_id=s["id"], http_status=r.status)
        except FetchError as e:
            outcome = "blocked_by_network" if e.outcome == "blocked_by_network" else ("unreachable" if e.outcome == "timeout" else "error")
            detail = e.detail
            _log(run_id, "source_check", s["home_url"], e.outcome, source_id=s["id"], detail=e.detail)
        with tx() as c:
            c.execute("UPDATE sources SET last_check_at=?, last_check_result=?, last_check_detail=? WHERE id=?",
                      (library.now_iso(), outcome, detail[:500], s["id"]))
        summary[outcome] = summary.get(outcome, 0) + 1
        if delay:
            time.sleep(delay)
    return {"run_id": run_id, "by_result": summary}


def _fail(target_id: int, status: str, err: str):
    with tx() as c:
        c.execute("UPDATE collection_targets SET status=?, attempts=attempts+1, last_attempt_at=?, last_error=? WHERE id=?",
                  (status, library.now_iso(), err[:500], target_id))


def fetch_target(target_id: int, fetch: Fetcher | None = None, run_id: str | None = None, acquired_via: str = "direct") -> dict:
    """يجمع الهدف من رابطه الرسمي، فإن تعذر جُرّبت صفحة الجريدة الرسمية للوثيقة نفسها إن كانت معروفة."""
    run_id = run_id or new_run_id()
    t = q1("SELECT title, official_url FROM collection_targets WHERE id=?", (target_id,))
    # نسخة الوزارة الموحدة أولاً حيث توجد: متن هيئة الخبراء للمواد المعدلة هو النص الأصلي (app/boe.py)
    ministry = reg.MINISTRY_COPIES.get(t["title"]) if t else None
    if ministry:
        res = _fetch_target(target_id, fetch, run_id, acquired_via, url=ministry)
        if res["status"] != "failed":
            return res
    res = _fetch_target(target_id, fetch, run_id, acquired_via)
    alt = reg.UQN_DISCOVERED.get(t["title"])
    if res["status"] == "failed" and alt and t["official_url"] in reg.BOE_DISCOVERED.values():
        res = _fetch_target(target_id, fetch, run_id, acquired_via, url=alt)
    return res


def _fetch_target(target_id: int, fetch: Fetcher | None, run_id: str, acquired_via: str, url: str | None = None) -> dict:
    fetch = fetch or http_fetch
    run_id = run_id or new_run_id()
    t = q1("SELECT * FROM collection_targets WHERE id=?", (target_id,))
    if not t:
        raise LookupError("الهدف غير موجود")
    t = dict(t)
    url = url or t["official_url"]
    if not url:
        _fail(target_id, "url_unknown", "لا يوجد رابط رسمي معروف؛ يلزم اكتشافه من قاعدة هيئة الخبراء")
        return {"status": "url_unknown"}
    if t["document_id"]:
        return {"status": t["status"], "document_id": t["document_id"], "note": "جُمع سابقاً"}
    src = source_for_url(url)
    if not src or urlparse(url).scheme != "https":
        _log(run_id, "download", url, "not_allowed_domain", target_id=target_id, detail="النطاق ليس في سجل المصادر أو الرابط ليس HTTPS")
        _fail(target_id, "failed", "النطاق غير مسجل في سجل المصادر الرسمية")
        return {"status": "failed", "reason": "not_allowed_domain"}
    if not robots_allows(url, fetch, run_id, src["id"], target_id):
        last = q1("SELECT outcome, detail FROM collection_attempts WHERE run_id=? AND kind='robots' ORDER BY id DESC LIMIT 1", (run_id,))
        reason = f"robots.txt: {last['outcome']} — {last['detail']}" if last else "robots.txt"
        _fail(target_id, "skipped_terms" if last and last["outcome"] == "robots_disallow" else "failed", reason)
        return {"status": "failed", "reason": reason}
    try:
        r = fetch(url)
    except FetchError as e:
        _log(run_id, "download", url, e.outcome, source_id=src["id"], target_id=target_id, detail=e.detail)
        _fail(target_id, "failed", f"{e.outcome}: {e.detail}")
        return {"status": "failed", "reason": e.outcome}
    if r.status >= 400:
        _log(run_id, "download", url, "http_error", source_id=src["id"], target_id=target_id, http_status=r.status)
        _fail(target_id, "failed", f"HTTP {r.status}")
        return {"status": "failed", "reason": f"HTTP {r.status}"}
    final_host = r.headers.get("final_host")
    if final_host and not any(_host_in(final_host, d) for d in (src["allowed_domain"], SAME_AUTHORITY.get(src["allowed_domain"])) if d):
        _log(run_id, "download", url, "not_allowed_domain", source_id=src["id"], target_id=target_id, detail=f"تحويل إلى مضيف خارج النطاق: {final_host}")
        _fail(target_id, "failed", "تحويل إلى مضيف خارج النطاق المسجل")
        return {"status": "failed", "reason": "redirect_outside_domain"}
    digest = hashlib.sha256(r.content).hexdigest()
    dup = q1("SELECT document_id FROM document_versions WHERE original_sha256=? LIMIT 1", (digest,))
    if dup:
        _log(run_id, "download", url, "duplicate", source_id=src["id"], target_id=target_id, http_status=r.status, nbytes=len(r.content), digest=digest)
        with tx() as c:
            c.execute("UPDATE collection_targets SET status='duplicate', document_id=?, attempts=attempts+1, last_attempt_at=?, last_error=NULL WHERE id=?",
                      (dup["document_id"], library.now_iso(), target_id))
        return {"status": "duplicate", "document_id": dup["document_id"]}
    _log(run_id, "download", url, "ok", source_id=src["id"], target_id=target_id, http_status=r.status, nbytes=len(r.content), digest=digest,
         detail=f"من حزمة جمع نُزّلت خارج هذا الخادم في {r.headers.get('fetched_at')}" if acquired_via == "bundle" else None)
    mime, fname = detect_kind(r)
    own = authority.read(url, r.content)
    text, method, err = (own.text, own.method, None) if own else extract(mime, fname, r.content)
    reading = readings.read(url, digest) if mime == "application/pdf" else None
    if reading:
        text, method, err = reading["text"], readings.METHOD, None
    if err:
        _log(run_id, "extract", url, "extract_failed", source_id=src["id"], target_id=target_id, detail=err)
    if method == "pdf-layout" and t["expected_class"] in auto_approval.ARTICLE_CLASSES:
        text = pdf_articles.in_order(text, quotes_parent_law=url in reg.QUOTES_PARENT_LAW)
    page_text = own.page_text or text if own else html_to_text(r.content) if mime == "text/html" else text
    gazette = parse_gazette(page_text) if src["allowed_domain"] == GAZETTE_DOMAIN and mime == "text/html" else None
    if gazette and url in reg.GAZETTE_STARTS:
        gazette["starts_about"], gazette["start_proof"] = reg.GAZETTE_STARTS[url]
    amendment, amended_note = reg.KNOWN_LATER_AMENDMENTS.get(url), ""
    if gazette:
        text = gazette["text"]
        if amendment and (merged := _merge_decree(text, amendment, fetch, run_id, src["id"], target_id)):
            (text, how) = merged
            amended_note = (f" دُمج فيه قرار التعديل المنشور في {amendment}: "
                            f"{how['merged'] + how['deleted'] + how['added']} مادة عُدلت أو أضيفت، و{how['unmerged']} حُجب نصها لتعذر الدمج.")
            amendment = None
    boe_stats, boe_blockers = None, []
    if src["allowed_domain"] == BOE_DOMAIN and mime == "text/html":
        parsed = boe.extract(r.content)
        if parsed:
            (text, boe_stats), method = parsed, "boe-html"
        elif parsed := boe.clauses(page_text):
            (text, boe_stats), method = parsed, "boe-html"
        elif "تعديلات المادة" in page_text:
            boe_blockers = ["صفحة فيها تعديلات ولم يُعرف تركيبها، ومتن المادة المعدلة هو نصها القديم"]
    meta = {
        "title": gazette["title"] if gazette else t["title"],
        "status_evidence": gazette_evidence(gazette) + amended_note if gazette else reading["note"] if reading else reg.CONSOLIDATED_WITH_WARNING.get(url),
        "doc_type": t["expected_doc_type"],
        "issuer": f"{src['name_ar']} (جهة النشر)", "source_id": src["id"],
        "domain_code": q1("SELECT case_domain_code FROM legal_sectors WHERE code=?", (t["sector_code"],))["case_domain_code"],
        "legal_status": "unverified", "official_url": authority.page_url(url), "file_url": url, "is_demo": 0,
        "usage_rights": "لم تُراجع شروط إعادة الاستخدام لهذا المصدر بعد",
    }
    created = library.create_document(meta, text, None)
    doc_id, vid = created["document_id"], created["version_id"]
    library.attach_original(vid, fname, mime, r.content, method)
    if method == "boe-html":
        amended.store(vid, r.content)
    with tx() as c:
        c.execute("""UPDATE documents SET doc_class=?, sector_code=?, publisher=?, collection_target_id=? WHERE id=?""",
                  (t["expected_class"], t["sector_code"], src["name_ar"], target_id, doc_id))
        c.execute("""UPDATE collection_targets SET status='downloaded', document_id=?, attempts=attempts+1, last_attempt_at=?, last_error=?
                     WHERE id=?""", (doc_id, library.now_iso(), err, target_id))
        c.execute("UPDATE documents SET acquired_via=? WHERE id=?", (acquired_via, doc_id))
    if err:
        library.set_extraction_quality(vid, "poor", err)
    # قرار المالك D1: اعتماد آلي من المصدر الرسمي بشروط صارمة، وإلا يبقى قيد المراجعة مع السبب
    auto = auto_approval.evaluate(doc_id, vid, source=src, page_text=page_text, method=method, extract_error=err, fetched_sha256=digest,
                                  blockers=([f"للنص تعديل لاحق غير مدمج فيه: {amendment}"] if amendment else []) + not_started(gazette) + boe_blockers
                                  + (["ملف PDF يحتاج مستخرج التخطيط (requirements-collect.txt)؛ المستخرج العام يعكس حروفه"]
                                     if url in reg.CONSOLIDATED_WITH_WARNING and mime == "application/pdf" and method != "pdf-layout" else []),
                                  warned_mode="auto_gazette" if gazette and (gazette["starts_about"] or url in reg.GAZETTE_START_UNREAD)
                                  and url in reg.GAZETTE_WITH_WARNING
                                  else "auto_ocr" if reading else "auto_consolidated" if url in reg.CONSOLIDATED_WITH_WARNING else None)
    with tx() as c:
        res = f"معتمدة آلياً ({auto['status'] or 'مع تنبيه: حالته الحالية غير متحقق منها'})" if auto["approved"] else "قيد المراجعة: " + "؛ ".join(auto["reasons"])
        c.execute("UPDATE collection_targets SET auto_result=? WHERE id=?", (res[:1000], target_id))
    _log(run_id, "auto_approval", url, "approved" if auto["approved"] else "pending", source_id=src["id"], target_id=target_id,
         detail="؛ ".join(auto["reasons"]) or auto_approval.AUTO_LABEL)
    return {"status": "downloaded", "boe_articles": boe_stats, "document_id": doc_id, "version_id": vid, "sha256": digest, "extraction": method,
            "extract_error": err, "auto_approved": auto["approved"], "auto_reasons": auto["reasons"], "legal_status": auto["status"]}


def recheck_held() -> dict:
    """بلا اتصال: نص من أم القرى حُجب لأن العمل به لم يبدأ، يُعاد فحصه من أصله المحفوظ بالشروط نفسها، فيدخل حين يبدأ."""
    out: dict[str, list[str]] = {"entered": [], "still_held": []}
    for r in q("""SELECT t.id target_id, d.id, d.title, d.official_url url, v.id version_id, v.original_sha256 sha, v.extraction_method method
                  FROM collection_targets t JOIN documents d ON d.id=t.document_id
                  JOIN document_versions v ON v.document_id=d.id AND v.review_status='pending'
                  WHERE t.source_domain=? AND t.status='downloaded' AND d.is_demo=0 AND v.original_mime LIKE 'text/html%'""", (GAZETTE_DOMAIN,)):
        url = r["url"]
        if url not in reg.GAZETTE_WITH_WARNING or url in reg.KNOWN_LATER_AMENDMENTS:
            continue
        page_text = html_to_text(library.read_original(r["version_id"])[1])
        g = parse_gazette(page_text)
        if not g:
            continue
        if url in reg.GAZETTE_STARTS:
            g["starts_about"], g["start_proof"] = reg.GAZETTE_STARTS[url]
        res = auto_approval.evaluate(r["id"], r["version_id"], source=source_for_url(url), page_text=page_text, method=r["method"], extract_error=None,
                                     fetched_sha256=r["sha"], blockers=not_started(g),
                                     warned_mode="auto_gazette" if g["starts_about"] or url in reg.GAZETTE_START_UNREAD else None)
        if res["approved"]:
            with tx() as c:
                c.execute("UPDATE documents SET status_evidence=? WHERE id=?", (gazette_evidence(g), r["id"]))
                c.execute("UPDATE collection_targets SET auto_result=? WHERE id=?",
                          ("معتمدة آلياً (مع تنبيه: حالته الحالية غير متحقق منها)", r["target_id"]))
        out["entered" if res["approved"] else "still_held"].append(r["title"])
    if out["entered"]:
        library._INDEX.invalidate()
    return out


def _crawl_delay(r: Resp) -> float:
    if r.status >= 400:
        return 0.0
    rp = RobotFileParser()
    rp.parse(r.content.decode("utf-8", "replace").splitlines())
    return float(rp.crawl_delay(USER_AGENT) or 0)


def _cache_robots(fetch: Fetcher, polite: bool = False) -> Fetcher:
    """يقرأ robots.txt لكل موقع مرة واحدة في الجولة، فلا ينتظر موقعاً لا يستجيب مرة لكل وثيقة.
    مع polite ينتظر بين كل طلبين للموقع نفسه المهلة التي يطلبها الموقع في Crawl-delay."""
    seen: dict[str, Resp | FetchError] = {}
    waits: dict[str, float] = {}
    last: dict[str, float] = {}

    def cached(url: str) -> Resp:
        host = urlparse(url).netloc
        if not url.endswith("/robots.txt"):
            if waits.get(host):
                time.sleep(max(0.0, last[host] + waits[host] - time.monotonic()))
            try:
                return fetch(url)
            finally:
                last[host] = time.monotonic()
        if url not in seen:
            try:
                seen[url] = fetch(url)
                last[host] = time.monotonic()
                if polite:
                    waits[host] = _crawl_delay(seen[url])
            except FetchError as e:
                seen[url] = e
        if isinstance(seen[url], FetchError):
            raise seen[url]
        return seen[url]
    return cached


def fetch_pending(fetch: Fetcher | None = None, limit: int = 50, delay: float = 1.0, acquired_via: str = "direct") -> dict:
    fetch = _cache_robots(fetch or http_fetch, polite=delay > 0)
    run_id = new_run_id()
    out: dict[str, int] = {}
    ids = [r["id"] for r in q("""SELECT id FROM collection_targets WHERE status IN ('pending','failed') AND official_url IS NOT NULL
                                  ORDER BY priority, id LIMIT ?""", (limit,))]
    for tid in ids:
        try:
            res = fetch_target(tid, fetch, run_id, acquired_via)
        except Exception as e:  # صفحة واحدة معطوبة لا توقف بقية الوثائق: تُسجل بسببها ويُكمل
            log.exception("تعذرت معالجة الهدف %s", tid)
            _fail(tid, "failed", f"خطأ في المعالجة: {type(e).__name__}")
            res = {"status": "failed"}
        out[res["status"]] = out.get(res["status"], 0) + 1
        if delay:
            time.sleep(delay)
    return {"run_id": run_id, "attempted": len(ids), "by_status": out}


# ------------------------------------------------------------------ لوحة المتابعة (أرقام فعلية فقط)
def status_report() -> dict:
    n = lambda sql, p=(): q1(sql, p)["n"]
    official = "d.is_demo=0"
    approved = "EXISTS (SELECT 1 FROM document_versions v WHERE v.id=d.current_version_id AND v.review_status='approved')"
    sectors = []
    for s in rows(q("SELECT code, name_ar, parent_code FROM legal_sectors ORDER BY sort_order")):
        c = s["code"]
        tot = n("SELECT COUNT(*) n FROM collection_targets WHERE sector_code=?", (c,))
        got = n("SELECT COUNT(*) n FROM collection_targets WHERE sector_code=? AND status IN ('downloaded','duplicate')", (c,))
        sectors.append({**s, "targets": tot, "downloaded": got,
                        "documents": n(f"SELECT COUNT(*) n FROM documents d WHERE sector_code=? AND {official}", (c,)),
                        "approved": n(f"SELECT COUNT(*) n FROM documents d WHERE sector_code=? AND {official} AND {approved}", (c,)),
                        "coverage_pct": round(100 * got / tot, 1) if tot else None})
    srcs = rows(q(f"""SELECT s.id, s.name_ar, s.allowed_domain, s.home_url, s.category, s.source_kind, s.status, s.last_check_at,
                             s.last_check_result, s.last_check_detail, s.compliance_checked_at,
                             (SELECT COUNT(*) FROM documents d WHERE d.source_id=s.id AND {official}) AS documents,
                             (SELECT COUNT(*) FROM documents d WHERE d.source_id=s.id AND {official} AND {approved}) AS approved
                      FROM sources s ORDER BY s.id"""))
    by_class = rows(q(f"SELECT doc_class, COUNT(*) n FROM documents d WHERE {official} GROUP BY doc_class"))
    by_type = rows(q(f"SELECT doc_type, COUNT(*) n FROM documents d WHERE {official} GROUP BY doc_type"))
    targets_by_status = rows(q("SELECT status, COUNT(*) n FROM collection_targets GROUP BY status"))
    gaps = rows(q("""SELECT t.id, t.title, t.priority, t.status, t.last_error, t.source_domain, ls.name_ar sector
                     FROM collection_targets t JOIN legal_sectors ls ON ls.code=t.sector_code
                     WHERE t.status NOT IN ('downloaded','duplicate') ORDER BY t.priority, t.id"""))
    failures = rows(q("""SELECT kind, outcome, COUNT(*) n FROM collection_attempts WHERE outcome NOT IN ('ok') GROUP BY kind, outcome ORDER BY n DESC"""))
    last_run = q1("SELECT run_id, MAX(created_at) at FROM collection_attempts GROUP BY run_id ORDER BY at DESC LIMIT 1")
    totals = {
        "sources": len(srcs),
        "sources_reachable": sum(1 for s in srcs if s["last_check_result"] == "reachable"),
        "sources_blocked_by_network": sum(1 for s in srcs if s["last_check_result"] == "blocked_by_network"),
        "sources_never_checked": sum(1 for s in srcs if not s["last_check_at"]),
        "sources_compliance_reviewed": sum(1 for s in srcs if s["compliance_checked_at"]),
        "targets": n("SELECT COUNT(*) n FROM collection_targets"),
        "targets_with_known_url": n("SELECT COUNT(*) n FROM collection_targets WHERE official_url IS NOT NULL"),
        "targets_downloaded": n("SELECT COUNT(*) n FROM collection_targets WHERE status IN ('downloaded','duplicate')"),
        "official_documents": n(f"SELECT COUNT(*) n FROM documents d WHERE {official}"),
        "official_with_original": n(f"""SELECT COUNT(DISTINCT d.id) n FROM documents d JOIN document_versions v ON v.document_id=d.id
                                        WHERE {official} AND v.original_sha256 IS NOT NULL"""),
        "official_approved": n(f"SELECT COUNT(*) n FROM documents d WHERE {official} AND {approved}"),
        "official_auto_approved": n(f"SELECT COUNT(*) n FROM documents d WHERE {official} AND {approved} AND d.approval_mode IN ('auto_official','auto_gazette','auto_consolidated','auto_ocr')"),
        "official_auto_warned": n(f"SELECT COUNT(*) n FROM documents d WHERE {official} AND {approved} AND d.approval_mode IN ('auto_gazette','auto_consolidated','auto_ocr')"),
        "official_pending_auto_rejected": n("SELECT COUNT(*) n FROM collection_targets WHERE auto_result LIKE 'قيد المراجعة%'"),
        "acquired_via_bundle": n(f"SELECT COUNT(*) n FROM documents d WHERE {official} AND d.acquired_via='bundle'"),
        "official_pending_review": n(f"""SELECT COUNT(DISTINCT d.id) n FROM documents d JOIN document_versions v ON v.document_id=d.id
                                         WHERE {official} AND v.review_status='pending'"""),
        "official_repealed_or_amended": n(f"SELECT COUNT(*) n FROM documents d WHERE {official} AND legal_status IN ('repealed','amended','expired')"),
        "extraction_failures": n("SELECT COUNT(*) n FROM collection_attempts WHERE kind='extract' AND outcome='extract_failed'"),
        "judgments_official": n("SELECT COUNT(*) n FROM judgments WHERE is_demo=0"),
        "attempts_logged": n("SELECT COUNT(*) n FROM collection_attempts"),
    }
    return {"label": "حصر مرحلي", "generated_at": library.now_iso(), "totals": totals, "by_sector": sectors, "sources": srcs,
            "documents_by_class": by_class, "documents_by_type": by_type, "targets_by_status": targets_by_status,
            "gaps_by_priority": gaps, "failures": failures, "last_run": dict(last_run) if last_run else None,
            "doc_classes": reg.DOC_CLASSES}
