"""حزمة جمع قابلة للنقل: تشغيل الجمع على جهاز يصل إلى المواقع الحكومية، ثم استيراد ما نُزّل هنا بالتحقق من البصمة.

لماذا: بيئة التشغيل السحابية ترفض الاتصال بنطاقات ‎*.gov.sa‎. لا نلتف على هذا المنع بوسيط؛ بل يُشغَّل مسار الجمع
نفسه على جهاز المالك (أو خادم داخل المملكة) فيسجل كل استجابة رسمية كما وصلت (robots.txt والصفحات)، ثم تُنقل الحزمة
(عبر ملفات المشروع أو التخزين السحابي) وتُعاد هنا عبر المسار نفسه: نفس فحص النطاق وrobots.txt والبصمة والاعتماد الآلي.

  التسجيل:  RecordingFetcher(out_dir) يغلّف http_fetch ويكتب files/<sha256> و manifest.json
  الاستيراد: ReplayFetcher(bundle_dir) يعيد الاستجابات بعد التحقق من أن بصمة كل ملف تطابق السجل

الحزمة لا تحتوي أسراراً ولا بيانات مستخدمين: صفحات عامة منشورة فقط. البصمة تثبت أن الملف لم يتغير بعد تسجيله؛
أما مصدره فهو جهاز المالك نفسه، ويُسجَّل ذلك في الوثيقة (acquired_via=bundle) وفي سجل المحاولات.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .collector import FetchError, Resp, http_fetch

MANIFEST = "manifest.json"
FORMAT = "saudi-legal-collection-bundle/1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RecordingFetcher:
    """يجلب فعلياً ويسجل كل استجابة في الحزمة. يُستخدم على الجهاز الذي يصل إلى المواقع الرسمية."""

    def __init__(self, out_dir: str | Path, inner=http_fetch):
        self.dir = Path(out_dir)
        (self.dir / "files").mkdir(parents=True, exist_ok=True)
        self.inner = inner
        mf = self.dir / MANIFEST
        self.manifest = json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else {"format": FORMAT, "created_at": _now(), "entries": {}}

    def __call__(self, url: str) -> Resp:
        try:
            r = self.inner(url)
        except FetchError as e:
            self.manifest["entries"][url] = {"error": e.outcome, "detail": e.detail, "fetched_at": _now()}
            self._save()
            raise
        digest = hashlib.sha256(r.content).hexdigest()
        (self.dir / "files" / digest).write_bytes(r.content)
        self.manifest["entries"][url] = {"status": r.status, "content_type": r.content_type, "final_host": r.headers.get("final_host", ""),
                                         "sha256": digest, "bytes": len(r.content), "fetched_at": _now()}
        self._save()
        return r

    def _save(self):
        (self.dir / MANIFEST).write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding="utf-8")


def _safe_unzip(zpath: Path) -> Path:
    """يفك حزمة مضغوطة بأمان: لا يقبل إلا manifest.json وملفات files/<sha256>، بلا مسارات خارجية."""
    import re
    import tempfile
    import zipfile
    ok = re.compile(r"^(?:[^/]+/)?(manifest\.json|files/[0-9a-f]{64})$")
    out = Path(tempfile.mkdtemp(prefix="bundle-"))
    with zipfile.ZipFile(zpath) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        # فهرسا عناوين هيئة الخبراء يرافقان الحزمة للاطلاع فقط ولا يُستخرجان
        names = [n for n in names if n.rsplit("/", 1)[-1] not in ("boe-index.json", "boe-matches.json")]
        bad = [n for n in names if not ok.match(n)]
        if bad:
            raise ValueError(f"ملفات غير متوقعة في الحزمة: {bad[:3]}")
        for n in names:
            rel = ok.match(n).group(1)
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(n))
    return out


class ReplayFetcher:
    """يعيد استجابات الحزمة. يرفض أي ملف لا تطابق بصمته السجل، وأي رابط غير مسجل فيها."""

    def __init__(self, bundle_dir: str | Path):
        self.dir = Path(bundle_dir)
        if self.dir.is_file() and self.dir.suffix.lower() == ".zip":
            self.dir = _safe_unzip(self.dir)
        mf = self.dir / MANIFEST
        if not mf.exists():
            raise FileNotFoundError(f"لا يوجد {MANIFEST} في {self.dir}")
        self.manifest = json.loads(mf.read_text(encoding="utf-8"))
        if self.manifest.get("format") != FORMAT:
            raise ValueError(f"صيغة حزمة غير معروفة: {self.manifest.get('format')}")
        self.entries: dict = self.manifest.get("entries", {})

    def __call__(self, url: str) -> Resp:
        e = self.entries.get(url)
        if e is None:
            raise FetchError("not_in_bundle", "الرابط غير موجود في الحزمة المستوردة")
        if "error" in e:
            raise FetchError(e["error"], f"(من الحزمة، {e.get('fetched_at')}) {e.get('detail', '')}")
        sha = str(e.get("sha256", ""))
        if len(sha) != 64 or not all(ch in "0123456789abcdef" for ch in sha):
            raise FetchError("bundle_integrity", "بصمة غير صالحة في سجل الحزمة")
        p = self.dir / "files" / sha
        if not p.is_file():
            raise FetchError("bundle_integrity", "ملف الاستجابة مفقود من الحزمة")
        data = p.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise FetchError("bundle_integrity", "بصمة الملف لا تطابق سجل الحزمة (تغير بعد التسجيل)")
        return Resp(int(e["status"]), data, e.get("content_type", ""), {"final_host": e.get("final_host", ""), "fetched_at": e.get("fetched_at", "")})
