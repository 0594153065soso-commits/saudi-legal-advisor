"""تشغيل مسار الحصر والجمع من سطر الأوامر (المرحلة الأولى).
  python scripts/collect.py sync                       مزامنة القطاعات والجهات والوثائق المستهدفة (آمن للتكرار)
  python scripts/collect.py check-sources              محاولة وصول فعلية لكل جهة وتسجيل النتيجة
  python scripts/collect.py fetch [--limit N]          تنزيل الوثائق المستهدفة ذات الرابط المعروف (بعد robots.txt)
  python scripts/collect.py fetch --bundle-out DIR     الجلب نفسه مع تسجيل كل استجابة رسمية في حزمة قابلة للنقل
  python scripts/collect.py record FILE --bundle-out DIR  تسجيل قائمة روابط رسمية (رابط في كل سطر) وملفات PDF داخل صفحاتها، دون إدخالها
  python scripts/collect.py import-bundle DIR          استيراد حزمة سُجلت على جهاز آخر (تحقق من بصمة كل ملف ثم المسار نفسه)
  python scripts/collect.py fill-amended [DIR ...]      النص القديم ونص التعديل للمواد المحجوبة في مكتبة حُمّلت قبل هذه الميزة
  python scripts/collect.py adopt-amendments [--apply]  فحص المواد المعدلة التي وافق عليها المالك، ثم اعتمادها مع --apply بعد نسخة احتياطية
  python scripts/collect.py recheck-held               بلا اتصال: ما حُجب لأن العمل به لم يبدأ يُعاد فحصه من أصله المحفوظ
  python scripts/collect.py restore-originals DIR ...   إعادة حفظ الأصول التي لا تُفتح (مفتاح ضائع) من ملفات الحزمة بعد مطابقة بصمتها
  python scripts/collect.py report [--json F] [--md F] أرقام فعلية من قاعدة البيانات
ما يُنزّل يُعتمد آلياً فقط إن اجتاز شروط AUTO_APPROVAL_POLICY=official_source (app/auto_approval.py)، ويوسم
«اعتُمد آلياً من المصدر الرسمي — لم يراجعه محامٍ». غير ذلك يبقى «قيد المراجعة» مع السبب."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import run_local  # noqa: E402
from app import adoption, amended, bundle, collector, db, library, seed  # noqa: E402
from app.config import settings  # noqa: E402

SAVES_ORIGINALS = ("fetch", "import-bundle", "restore-originals")


def _arg(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


def to_markdown(rep: dict) -> str:
    t = rep["totals"]
    L = [f"# {rep['label']} — لقطة من قاعدة البيانات", "", f"تاريخ التوليد: {rep['generated_at']}", "", "| البند | العدد |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in t.items()]
    L += ["", "## التغطية حسب القطاع", "", "| القطاع | مستهدفة | نُزّلت | وثائق | معتمدة |", "|---|---|---|---|---|"]
    L += [f"| {s['name_ar']} | {s['targets']} | {s['downloaded']} | {s['documents']} | {s['approved']} |" for s in rep["by_sector"]]
    L += ["", "## الجهات ونتيجة آخر فحص وصول", "", "| الجهة | النطاق | النتيجة | التفصيل |", "|---|---|---|---|"]
    L += [f"| {s['name_ar']} | {s['allowed_domain']} | {s['last_check_result'] or 'لم يُفحص'} | {(s['last_check_detail'] or '').replace('|', '/')[:120]} |" for s in rep["sources"]]
    L += ["", "## الوثائق المستهدفة غير المجموعة (حسب الأولوية)", "", "| # | الأولوية | الوثيقة | القطاع | الحالة | السبب |", "|---|---|---|---|---|---|"]
    L += [f"| {g['id']} | {g['priority']} | {g['title']} | {g['sector']} | {g['status']} | {(g['last_error'] or '').replace('|', '/')[:120]} |" for g in rep["gaps_by_priority"]]
    L += ["", "## الإخفاقات المسجلة", "", "| النوع | النتيجة | العدد |", "|---|---|---|"]
    L += [f"| {f['kind']} | {f['outcome']} | {f['n']} |" for f in rep["failures"]]
    return "\n".join(L) + "\n"


def main(argv):
    for stream in (sys.stdout, sys.stderr):  # ويندوز يكتب إلى ملف بترميز لا يحمل العربية
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    cmd = argv[1] if len(argv) > 1 else "report"
    if cmd in ("--help", "-h", "help"):
        print(__doc__)
        return 0
    # الأصول تُشفر عند الحفظ: لا يُحفظ أصل إلا بمفتاح باقٍ، وعلى جهاز المستخدم بمفتاح المنصة نفسه وبلا بيانات تجريبية
    keys = Path(settings.db_path).resolve().parent / "local-secrets.json"
    if settings.env != "production" and (keys.exists() or (cmd in SAVES_ORIGINALS and not os.environ.get("FILE_ENCRYPTION_KEY"))):
        run_local.apply_local_settings()
    db.migrate()
    seed.seed()
    if cmd == "sync":
        print(collector.sync_registry())
    elif cmd == "check-sources":
        print(json.dumps(collector.check_sources(delay=float(_arg(argv, "--delay", "0.5"))), ensure_ascii=False))
    elif cmd == "fetch":
        out = _arg(argv, "--bundle-out")
        fetcher = bundle.RecordingFetcher(out) if out else None
        print(json.dumps(collector.fetch_pending(fetcher, limit=int(_arg(argv, "--limit", "200")),
                                                 delay=float(_arg(argv, "--delay", "1.0"))), ensure_ascii=False))
        if out:
            print(f"الحزمة: {out} — انقل المجلد كاملاً (manifest.json و files/) ثم: python scripts/collect.py import-bundle <المجلد>")
    elif cmd == "record":
        out = _arg(argv, "--bundle-out")
        if len(argv) < 3 or not out:
            print("المطلوب: record FILE --bundle-out DIR")
            return 2
        collector.sync_registry()
        urls = [u.strip() for u in Path(argv[2]).read_text(encoding="utf-8").splitlines() if u.strip() and not u.startswith("#")]
        print(json.dumps(bundle.record_urls(urls, out, delay=float(_arg(argv, "--delay", "3"))), ensure_ascii=False, indent=1))
    elif cmd == "import-bundle":
        if len(argv) < 3:
            print("حدد مجلد الحزمة")
            return 2
        print(json.dumps(collector.fetch_pending(bundle.ReplayFetcher(argv[2]), limit=int(_arg(argv, "--limit", "500")), delay=0,
                                                 acquired_via="bundle"), ensure_ascii=False))
    elif cmd == "fill-amended":
        print(json.dumps(amended.fill([Path(a) for a in argv[2:]]), ensure_ascii=False))
    elif cmd == "adopt-amendments":
        try:
            print(json.dumps(adoption.run_all(["batch1", "batch2"], apply="--apply" in argv), ensure_ascii=False, indent=1))
        except adoption.Mismatch as e:
            print(f"توقفت العملية ولم يتغير شيء في المكتبة: {e}")
            return 1
    elif cmd == "recheck-held":
        print(json.dumps(collector.recheck_held(), ensure_ascii=False, indent=1))
    elif cmd == "restore-originals":
        print(json.dumps(library.restore_originals([Path(a) for a in argv[2:]]), ensure_ascii=False))
    elif cmd == "report":
        rep = collector.status_report()
        if _arg(argv, "--json"):
            Path(_arg(argv, "--json")).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        if _arg(argv, "--md"):
            Path(_arg(argv, "--md")).write_text(to_markdown(rep), encoding="utf-8")
        print(json.dumps(rep["totals"], ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
