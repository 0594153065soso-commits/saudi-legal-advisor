"""الاعتماد الآلي من المصدر الرسمي (قرار المالك D1، 2026-12-22).

قرر مالك المنصة أن الوثيقة المأخوذة مباشرة من جهة حكومية رسمية (هيئة الخبراء، وزارة العدل، ديوان المظالم، الوزارات
والهيئات) لا تحتاج إلى مراجع قانوني بشري لتُستخدم، لأن الإجابات تُستخرج من نصها نفسه.

هذا الملف ينفذ القرار بشروط آلية لا تُتجاوز. يُعتمد الإصدار آلياً فقط إذا تحقق كل ما يلي:
  1. السياسة مفعلة (AUTO_APPROVAL_POLICY=official_source).
  2. الوثيقة جُمعت عبر مسار الجمع (لا إدخال يدوي ولا رفع ملف) وليست تجريبية.
  3. الجهة من الأنواع الحكومية الرسمية ونطاقها مسجل، والجهة غير موقوفة.
  4. الملف الأصلي محفوظ وبصمته SHA-256 تطابق ما نُزّل.
  5. الاستخراج نصي مباشر (ليس OCR) ولم يفشل، ويجتاز فحوص الجودة الآلية (طول، عربية، مواد مرقمة، لا تلف).
  6. مواد النظام أو اللائحة متسلسلة بلا رقم ناقص، وبدأ العمل بالنص، ولا يُعرف له تعديل لاحق غير مدمج.
  7. حالة النفاذ مقروءة من الصفحة الرسمية نفسها («ساري» أو «معدل»). إن لم تُقرأ أو كانت «ملغى» لا يُعتمد.

استثناء واحد من الشرط 7 (قرار المالك D14، 2026-12-23): نصوص أم القرى المذكورة في GAZETTE_WITH_WARNING. الجريدة لا تذكر
الحالة الحالية، فتُعتمد بطريقة auto_gazette وتبقى حالتها «غير متحقق منها»، ويظهر مع كل استخدام لها GAZETTE_LABEL.
وبالطريقة نفسها النسخ الموحدة من الوزارة المختصة المذكورة في CONSOLIDATED_WITH_WARNING (auto_consolidated).
والملف المصور الذي قُرئ آلياً وقورنت قراءته (app/readings.py) يُعتمد بطريقة auto_ocr، ويظهر معه OCR_LABEL.

ما لا يجتاز يبقى «قيد المراجعة» مع سبب مكتوب. المعتمِد يُسجَّل حساب نظام غير قابل للدخول اسمه
«الاعتماد الآلي (دون مراجعة بشرية)»، ولا يُسجَّل أبداً اعتماد آلي على أنه مراجعة بشرية. وكل استشهاد من وثيقة
معتمدة آلياً يُعرض معه رابط المصدر وعبارة «اعتُمد آلياً من المصدر الرسمي — لم يراجعه محامٍ».
"""
import json
import re
import secrets
import unicodedata

from . import arabic, library, readings, status_proof
from .config import settings
from .db import q1, tx
from .security import audit

AUTO_LABEL = "اعتُمد آلياً من المصدر الرسمي — لم يراجعه محامٍ"
CONSOLIDATED_LABEL = "نسخة نشرتها الجهة المختصة في موقعها — لم نتحقق من تعديلات بعد تاريخها ولا من حالتها الحالية، ولم يراجعها محامٍ"
GAZETTE_LABEL = "النص كما نُشر في أم القرى — لم نتحقق من تعديلاته اللاحقة ولا من حالته الحالية، ولم يراجعه محامٍ"
OCR_LABEL = "قُرئ آلياً من صورة الملف الرسمي وقد تبقى فيه أخطاء قراءة، فقارنه بالملف — لم نتحقق من تعديلاته ولا من حالته الحالية، ولم يراجعه محامٍ"
SYSTEM_EMAIL = "auto-approval@system.invalid"
SYSTEM_NAME = "الاعتماد الآلي (دون مراجعة بشرية)"
# أنواع الجهات الحكومية التي ينشر موقعها النص أو الإجراء الرسمي
OFFICIAL_KINDS = {"legislative", "gazette", "judicial", "regulator", "platform"}
# الوثائق التي يلزم أن تكون مقسمة إلى مواد مرقمة
ARTICLE_CLASSES = {"binding_law", "regulation"}
MIN_CHARS = 300
MIN_ARTICLES = 3
MIN_ARABIC_RATIO = 0.6
MAX_BAD_CHAR_RATIO = 0.002

# عناوين المواد فيها مقروءة من بيانات الجهة أو مطابقة لفهرسها، فالرقم الغائب غائب في المصدر نفسه (app/authority.py)
STRUCTURED_METHODS = {"moj-json", "html-indexed"}

STATUS_ABSENT = "لم تُذكر الحالة في الصفحة"
_STATUS_WORDS = {
    "ساري": "in_force", "سارية": "in_force", "سارى": "in_force", "نافذ": "in_force", "نافذة": "in_force",
    "معدل": "amended", "معدّل": "amended", "معدلة": "amended",
    "ملغى": "repealed", "ملغي": "repealed", "ملغاة": "repealed", "ملغية": "repealed",
}
_STATUS_RE = re.compile(r"(?:الحالة|حالة\s+النظام|حالة\s+التشريع|حالة\s+النفاذ)\s*[:：\-]?\s*(" + "|".join(sorted(_STATUS_WORDS, key=len, reverse=True)) + r")(?![\u0600-\u06FF])")


# طرق اعتماد تُبقي الحالة «تحتاج إلى تحقق» ويظهر معها تنبيه، ونوع الجهة المسموح لكل منها
WARNED_KINDS = {"auto_gazette": ("gazette",), "auto_consolidated": ("regulator", "legislative", "judicial"),
                "auto_ocr": ("regulator", "legislative", "judicial")}


def label(mode: str) -> str:
    return {"auto_official": AUTO_LABEL, "auto_gazette": GAZETTE_LABEL, "auto_consolidated": CONSOLIDATED_LABEL, "auto_ocr": OCR_LABEL, status_proof.MODE: status_proof.LABEL}.get(mode, "اعتمده مراجع بشري")


def enabled() -> bool:
    return settings.auto_approval_policy == "official_source"


def system_user_id() -> int:
    """حساب نظام للاعتماد الآلي: غير نشط ولا كلمة مرور صالحة له، فلا يمكن الدخول به."""
    u = q1("SELECT id FROM users WHERE email=?", (SYSTEM_EMAIL,))
    if u:
        return u["id"]
    with tx() as c:
        cur = c.execute("INSERT INTO users(email, display_name, password_hash, role, is_active) VALUES (?,?,?,?,0)",
                        (SYSTEM_EMAIL, SYSTEM_NAME, "!disabled-" + secrets.token_hex(16), "reviewer"))
        return cur.lastrowid


def parse_official_status(page_text: str) -> tuple[str | None, str]:
    """يقرأ حالة النفاذ من نص الصفحة الرسمية. يعيد (الحالة أو None، الشاهد). عند تعارض القيم يعيد None."""
    found = {(_STATUS_WORDS[m.group(1)], m.group(0).strip()) for m in _STATUS_RE.finditer(page_text or "")}
    states = {s for s, _ in found}
    if len(states) != 1:
        return None, ("قيم متعارضة: " + " / ".join(sorted(e for _, e in found))) if found else STATUS_ABSENT
    state = states.pop()
    return state, next(e for s, e in found if s == state)


def quality_checks(text: str, doc_class: str, method: str, extract_error: str | None) -> dict:
    """فحوص آلية لجودة الاستخراج. كل فحص يعيد (ناجح، التفصيل)."""
    text = text or ""
    letters = [ch for ch in text if unicodedata.category(ch).startswith("L")]
    ar = sum(1 for ch in letters if "\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F")
    ratio = ar / len(letters) if letters else 0.0
    bad = text.count("\ufffd") + sum(1 for ch in text if unicodedata.category(ch) == "Co")
    arts = [a for a in arabic.split_articles(text) if a["article_no"] > 0]
    nums = [a["article_no"] for a in arts if not a["label"].endswith("مكرر")]
    checks = {
        "extraction_ok": (not extract_error, extract_error or "استخراج بلا خطأ"),
        "not_ocr": (method not in ("ocr", "manual"), f"طريقة الاستخراج: {method}"),
        "length": (len(text.strip()) >= MIN_CHARS, f"{len(text.strip())} حرفاً (الحد الأدنى {MIN_CHARS})"),
        "arabic": (ratio >= MIN_ARABIC_RATIO, f"نسبة الحروف العربية {ratio:.0%}"),
        "no_corruption": ((bad / max(len(text), 1)) <= MAX_BAD_CHAR_RATIO, f"{bad} رمزاً تالفاً"),
    }
    if method == readings.METHOD:
        checks["reading"] = readings.check(text)
    if method == "pdf-layout":
        # خط يبدل الأرقام بعضها ببعض أو يعكسها («2/6/4121» بدل 1424) يُكشف من التواريخ، وأرقام النص كله عندئذ لا يوثق بها
        dates = re.findall(r"(?<![\d/])\d{1,2} */ *\d{1,2} */ *(\d{4})(?![\d/])|(?<![\d/])(\d{4}) */ *\d{1,2} */ *\d{1,2}(?![\d/])",
                           text.translate(arabic.ARABIC_DIGITS))
        years = [a or b for a, b in dates]
        odd = [y for y in years if not (1300 <= int(y) <= 1500 or 1900 <= int(y) <= 2100) and y != "0000"]
        checks["digits"] = (not odd, f"{len(years)} تاريخاً" + (f"، منها سنوات مستحيلة: {'، '.join(odd[:3])}" if odd else ""))
    if doc_class in ARTICLE_CLASSES:
        ordered = nums == sorted(nums) and len(set(nums)) == len(nums)
        # رقم ناقص يعني عنواناً لم يُقرأ، أي نص مادتين تحت رقم واحد
        missing = [] if method in STRUCTURED_METHODS else sorted(set(range(1, max(nums, default=0) + 1)) - set(nums))
        checks["articles"] = (len(arts) >= MIN_ARTICLES and nums[:1] == [1] and ordered and not missing,
                              f"{len(arts)} مادة مرقمة، تبدأ بـ{nums[0] if nums else '—'}، {'مرتبة' if ordered else 'غير مرتبة أو مكررة'}"
                              + (f"، ينقصها: {'، '.join(map(str, missing[:10]))}" if missing else ""))
    return {k: {"ok": bool(ok), "detail": d} for k, (ok, d) in checks.items()}


def evaluate(doc_id: int, version_id: int, *, source: dict, page_text: str, method: str,
             extract_error: str | None, fetched_sha256: str, blockers: list[str] | None = None,
             warned_mode: str | None = None) -> dict:
    """يقرر الاعتماد الآلي لإصدار جُمع للتو، وينفذه إن اجتاز كل الشروط. يعيد {approved, reasons, checks, status}."""
    d = q1("SELECT id, is_demo, doc_class, official_url, legal_status, effective_at FROM documents WHERE id=?", (doc_id,))
    v = q1("SELECT id, review_status, original_sha256, full_text FROM document_versions WHERE id=?", (version_id,))
    reasons: list[str] = list(blockers or [])
    mode = "auto_official"
    if not enabled():
        reasons.append("سياسة الاعتماد الآلي غير مفعلة (AUTO_APPROVAL_POLICY)")
    if not d or not v or v["review_status"] != "pending":
        return {"approved": False, "reasons": ["الإصدار غير موجود أو ليس قيد المراجعة"], "checks": {}, "status": None}
    if d["is_demo"]:
        reasons.append("وثيقة تجريبية")
    if source.get("source_kind") not in OFFICIAL_KINDS:
        reasons.append(f"نوع الجهة ليس حكومياً رسمياً: {source.get('source_kind')}")
    if source.get("status") == "stopped":
        reasons.append("الجهة موقوفة")
    if not d["official_url"]:
        reasons.append("لا يوجد رابط رسمي")
    if not v["original_sha256"] or v["original_sha256"] != fetched_sha256:
        reasons.append("بصمة الملف الأصلي المحفوظ لا تطابق ما نُزّل")
    checks = quality_checks(v["full_text"], d["doc_class"], method, extract_error)
    reasons += [f"فحص {k} لم يجتز: {c['detail']}" for k, c in checks.items() if not c["ok"]]
    status, evidence = parse_official_status(page_text)
    checks["official_status"] = {"ok": status in ("in_force", "amended"), "detail": f"{status or 'غير مقروءة'} — {evidence}"}
    if d["effective_at"] and d["effective_at"] > library.now_iso()[:10]:
        reasons.append(f"لم يبدأ العمل به بعد: يبدأ في {d['effective_at']} بحسب نصه وتاريخ نشره")
    if status == "repealed":
        reasons.append("الصفحة الرسمية تذكر أن الوثيقة ملغاة")
    elif status is None and evidence == STATUS_ABSENT and source.get("source_kind") in WARNED_KINDS.get(warned_mode, ()):
        mode = warned_mode
    elif status not in ("in_force", "amended"):
        reasons.append(f"لم تُقرأ حالة النفاذ من الصفحة الرسمية ({evidence})")

    ts = library.now_iso()
    sys_id = system_user_id()
    with tx() as c:
        c.execute("UPDATE document_versions SET auto_checks=? WHERE id=?", (json.dumps(checks, ensure_ascii=False), version_id))
        if status == "repealed":
            # الإلغاء معلومة تمنع الاستخدام، فتُسجل حتى لو لم يُعتمد النص
            c.execute("UPDATE documents SET legal_status='repealed', status_evidence=? WHERE id=?",
                      (f"{d['official_url']} — {evidence} — {ts}", doc_id))
    if reasons:
        return {"approved": False, "reasons": reasons, "checks": checks, "status": status}

    note = f"{label(mode)}. فحوص آلية ناجحة: {', '.join(checks)}. البصمة {fetched_sha256[:16]}…"
    with tx() as c:
        c.execute("UPDATE document_versions SET extraction_quality='good', extraction_notes=? WHERE id=?",
                  ("تقييم آلي (لم يطابقه إنسان بالأصل): " + "؛ ".join(f"{k}: {x['detail']}" for k, x in checks.items()), version_id))
        c.execute("UPDATE document_versions SET review_status='superseded' WHERE document_id=? AND review_status='approved'", (doc_id,))
        c.execute("UPDATE document_versions SET review_status='approved', reviewed_by=?, reviewed_at=?, review_notes=? WHERE id=?",
                  (sys_id, ts, note, version_id))
        # last_internal_review_at يبقى فارغاً: لم تحدث مراجعة داخلية بشرية
        c.execute("""UPDATE documents SET current_version_id=?, approval_mode=?, last_verified_at=? WHERE id=?""", (version_id, mode, ts, doc_id))
        if mode == "auto_official":
            c.execute("UPDATE documents SET legal_status=?, status_evidence=?, status_verified_by=?, status_verified_at=? WHERE id=?",
                      (status, f"{d['official_url']} — {evidence} — {ts}", sys_id, ts, doc_id))
        c.execute("""INSERT INTO source_verifications(document_id, version_id, checked_by, checked_at, official_url, matches, status_confirmed, notes)
                     VALUES (?,?,?,?,?,1,?,?)""",
                  (doc_id, version_id, sys_id, ts, d["official_url"], status,
                   "تحقق آلي: النص والحالة مأخوذان من الصفحة الرسمية نفسها لحظة التنزيل. لم يراجعه إنسان." if status else
                   "تحقق آلي: النص مأخوذ من الموقع الرسمي لحظة التنزيل. لم يُتحقق من حالته الحالية ولا من تعديلاته، ولم يراجعه إنسان."))
    audit(None, "library.auto_approve", f"document:{doc_id}", f"version={version_id} mode={mode} status={status} sha={fetched_sha256[:16]}")
    library._INDEX.invalidate()
    return {"approved": True, "reasons": [], "checks": checks, "status": status}
