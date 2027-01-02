"""رفع مستندات المستخدم: تحقق من النوع والحجم، تشفير أثناء التخزين، استخراج النص، إخفاء البيانات الشخصية، تنبيهات البنود."""
import hashlib
import io
import re
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import arabic, library
from .config import settings
from .db import q, tx
from .security import encrypt

ALLOWED = {
    "application/pdf": (b"%PDF-",),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (b"PK\x03\x04",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "text/plain": (),
}
EXT = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
       ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".txt": "text/plain"}


class UploadError(ValueError):
    pass


def sniff(filename: str, data: bytes) -> str:
    """يتحقق من MIME عبر الامتداد والبصمة الفعلية للملف معاً (لا نثق بالامتداد وحده)."""
    ext = Path(filename).suffix.lower()
    mime = EXT.get(ext)
    if not mime:
        raise UploadError("نوع الملف غير مدعوم. المسموح: PDF، DOCX، PNG، JPG، TXT")
    sigs = ALLOWED[mime]
    if sigs and not any(data.startswith(s) for s in sigs):
        raise UploadError("محتوى الملف لا يطابق امتداده؛ رُفض لأسباب أمنية")
    if mime == "text/plain":
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise UploadError("الملف النصي يجب أن يكون بترميز UTF-8")
        if b"\x00" in data:
            raise UploadError("ملف نصي غير صالح")
    if mime == "application/pdf" and re.search(rb"/(JavaScript|JS|Launch|EmbeddedFile)\b", data):
        raise UploadError("ملف PDF يحتوي عناصر نشطة (JavaScript أو ملفات مضمّنة) ورُفض لأسباب أمنية")
    if mime.endswith("document"):
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                if "word/document.xml" not in names:
                    raise UploadError("ملف DOCX غير صالح")
                if any(n.lower().endswith(("vbaproject.bin",)) for n in names):
                    raise UploadError("الملف يحتوي وحدات ماكرو ورُفض")
                if sum(i.file_size for i in z.infolist()) > 50 * 1024 * 1024:
                    raise UploadError("الملف المضغوط كبير بشكل غير طبيعي")
        except zipfile.BadZipFile:
            raise UploadError("ملف DOCX تالف")
    return mime


def extract_text(mime: str, data: bytes) -> tuple[str, str]:
    if mime == "text/plain":
        return data.decode("utf-8"), "text"
    if mime == "application/pdf":
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(data))
        pages = []
        for i, p in enumerate(r.pages[:60]):
            t = (p.extract_text() or "").strip()
            if t:
                pages.append(f"[صفحة {i + 1}]\n{t}")
        if pages:
            return "\n\n".join(pages), "pdf-text"
        return "", "ocr-required"
    if mime.endswith("document"):
        import docx
        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        for tbl in d.tables:
            for row in tbl.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(parts), "docx"
    return "", "ocr-required"   # الصور: تتطلب خدمة OCR (غير مفعّلة افتراضياً)


def store(owner_id: int, filename: str, data: bytes, external_consent: bool) -> dict:
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise UploadError(f"حجم الملف يتجاوز الحد المسموح ({settings.max_upload_mb} ميجابايت)")
    if not data:
        raise UploadError("الملف فارغ")
    safe_name = re.sub(r"[^\w\u0600-\u06FF.\- ]", "_", Path(filename).name)[:120]
    mime = sniff(safe_name, data)
    text, method = extract_text(mime, data)
    text = arabic.mask_pii(text)
    key = uuid.uuid4().hex
    d = Path(settings.storage_dir) / str(owner_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / key).write_bytes(encrypt(data))
    return {
        "filename": safe_name, "mime": mime, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
        "storage_key": f"{owner_id}/{key}", "extracted_text_enc": encrypt(text.encode()), "extraction_method": method,
        "external_processing_consent": 1 if external_consent else 0,
        "retention_until": (datetime.now(timezone.utc) + timedelta(days=settings.file_retention_days)).strftime("%Y-%m-%d"),
        "text": text,
    }


def delete_blob(storage_key: str):
    p = Path(settings.storage_dir) / storage_key
    if p.exists():
        p.unlink()


def delete_user_dir(owner_id: int):
    shutil.rmtree(Path(settings.storage_dir) / str(owner_id), ignore_errors=True)


def purge_expired() -> int:
    """يحذف ما انتهت مدة الاحتفاظ به من مستندات المستخدمين. يُشغّل يومياً في الإنتاج وحده."""
    expired = q("SELECT id, storage_key FROM user_files WHERE retention_until < ?", (datetime.now(timezone.utc).strftime("%Y-%m-%d"),))
    with tx() as c:
        c.executemany("DELETE FROM user_files WHERE id=?", [(f["id"],) for f in expired])
    for f in expired:
        delete_blob(f["storage_key"])
    return len(expired)


CLAUSE_FLAGS = [
    (r"شرط جزائي|غرامة|غرامه", "بند غرامة أو شرط جزائي", "قد يرتب عليك مبالغ عند الإخلال؛ تحقق من تناسبها وشروط استحقاقها."),
    (r"تجديد تلقائي|يتجدد تلقائيا|يتجدد تلقائياً", "تجديد تلقائي", "قد يستمر العقد دون إجراء منك؛ انتبه لمهلة الإشعار بعدم التجديد."),
    (r"يتنازل|تنازل", "تنازل عن حق", "التنازل عن حق قد يؤثر في قدرتك على المطالبة لاحقاً."),
    (r"دون إشعار|بدون إشعار|دون اشعار|بدون اشعار", "إنهاء أو تعديل دون إشعار", "بنود الإنهاء دون إشعار تحتاج مقارنة بالنصوص النظامية ذات الصلة."),
    (r"الاختصاص|التحكيم", "تحديد جهة الفصل في النزاع", "يحدد أين وكيف يُنظر النزاع؛ تحقق من مدى صحته وأثره."),
    (r"عربون|غير مسترد|لا يسترد", "مبالغ غير قابلة للاسترداد", "تحقق من حالات الاسترداد قبل الدفع أو عند الفسخ."),
]


def flag_clauses(text: str, org_id: int | None = None) -> list[dict]:
    """يكشف البنود التي تحتاج انتباهاً ويربطها بنصوص معتمدة ذات صلة (إن وجدت) عبر البحث المقيد."""
    flags = []
    for para in [p for p in re.split(r"\n+", text) if p.strip()]:
        for rx, title, reason in CLAUSE_FLAGS:
            if re.search(rx, para):
                rel = library.search_articles(para, limit=2, org_id=org_id, answers=True)
                flags.append({
                    "clause": para.strip()[:400], "title": title, "reason": reason,
                    "related": [{"article_id": r["id"], "document_id": r["document_id"], "title": r["title"], "label": r["label"],
                                 "is_demo": bool(r["is_demo"]), "approval_mode": r["approval_mode"]} for r in rel if r["score"] >= settings.min_retrieval_score],
                    "note": "تنبيه آلي للمراجعة وليس حكماً على صحة البند.",
                })
                break
        if len(flags) == 20:
            break
    return flags
