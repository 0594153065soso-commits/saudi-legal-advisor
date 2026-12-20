"""تشغيل مسار الحصر والجمع من سطر الأوامر (المرحلة الأولى).
  python scripts/collect.py sync                       مزامنة القطاعات والجهات والوثائق المستهدفة (آمن للتكرار)
  python scripts/collect.py check-sources              محاولة وصول فعلية لكل جهة وتسجيل النتيجة
  python scripts/collect.py fetch [--limit N]          تنزيل الوثائق المستهدفة ذات الرابط المعروف (بعد robots.txt)
  python scripts/collect.py report [--json F] [--md F] أرقام فعلية من قاعدة البيانات
لا يعتمد أي وثيقة؛ كل ما يُنزّل يدخل «قيد المراجعة» وحالته «تحتاج إلى تحقق»."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import collector, db, seed  # noqa: E402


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
    cmd = argv[1] if len(argv) > 1 else "report"
    db.migrate()
    seed.seed()
    if cmd == "sync":
        print(collector.sync_registry())
    elif cmd == "check-sources":
        print(json.dumps(collector.check_sources(delay=float(_arg(argv, "--delay", "0.5"))), ensure_ascii=False))
    elif cmd == "fetch":
        print(json.dumps(collector.fetch_pending(limit=int(_arg(argv, "--limit", "50"))), ensure_ascii=False))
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
