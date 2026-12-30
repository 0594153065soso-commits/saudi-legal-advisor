"""اعتماد مواد معدلة وافق عليها المالك بعد مطابقتها بمصدرين رسميين. السجل في app/adoptions/.

لا يُكتب نص من عند البرنامج: النص المعتمد يجب أن يرد حرفياً في نص التعديل المحفوظ من الصفحة الرسمية، والنص السابق يجب أن
يطابق نص المكتبة. أي اختلاف يوقف العملية كلها قبل أي كتابة. كل نظام يأخذ إصداراً جديداً، ويبقى إصداره السابق كما هو.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import arabic, boe, legal_registry, library, newer
from .config import settings
from .db import get_conn, q, q1, tx, whole

BATCHES = Path(__file__).parent / "adoptions"


class Mismatch(ValueError):
    """نص المكتبة لا يطابق ما راجعه المالك."""


def load(name: str) -> dict:
    return json.loads((BATCHES / f"{name}.json").read_text(encoding="utf-8"))


def _flat(text: str) -> str:
    return " ".join(text.split())


def _document(entry: dict) -> dict | None:
    d = q1("SELECT id, title, current_version_id, legal_status FROM documents WHERE official_url=? AND org_id IS NULL AND is_demo=0", (entry["url"],))
    if d and d["title"] != entry["law"]:
        raise Mismatch(f"الرابط الرسمي لوثيقة أخرى: {d['title']}")
    return dict(d) if d else None


def _new_text(full_text: str, entry: dict) -> str:
    """المادة محجوبة لأن تعديلها لم يُدمج، أو ظاهرة بنصها السابق (in_place) لأن التعديل أحدث من نسخة المكتبة."""
    current = f"{entry['label']}:\n{entry['old_text'] if entry.get('in_place') else boe.UNMERGED}"
    if full_text.count(current) != 1:
        raise Mismatch(f"{entry['law']}، {entry['label']}: لم توجد المادة بحالتها المتوقعة مرة واحدة")
    return full_text.replace(current, f"{entry['label']}:\n{entry['new_text']}")


def _check(doc: dict, entry: dict) -> None:
    where = f"{entry['law']}، {entry['label']}"
    if entry["effective_on"] > library.now_iso()[:10]:
        raise Mismatch(f"{where}: لم يبدأ نفاذ التعديل بعد")
    if entry.get("in_place"):
        now = q1("SELECT text FROM articles WHERE version_id=? AND label=?", (doc["current_version_id"], entry["label"]))
        if not now or _flat(now["text"]) != _flat(entry["old_text"]):
            raise Mismatch(f"{where}: النص السابق في المكتبة غير الذي رُوجع")
        if not any((n["url"], n["label"], n["change"], n["new_text"]) == (entry["url"], entry["label"], "text", entry["new_text"]) for n in newer.ENTRIES):
            raise Mismatch(f"{where}: النص الجديد لا يرد حرفياً في سجل أم القرى")
        return
    row = q1("SELECT old_text, notes FROM amended_articles WHERE version_id=? AND label=?", (doc["current_version_id"], entry["label"]))
    if not row or _flat(row["old_text"]) != _flat(entry["old_text"]):
        raise Mismatch(f"{where}: النص السابق في المكتبة غير الذي رُوجع")
    notes = _flat(" ".join(json.loads(row["notes"])))
    official = entry["amendment"] if entry["change"] == "heading_only" else entry["new_text"]
    if _flat(official).rstrip(".") not in notes:
        raise Mismatch(f"{where}: النص الجديد لا يرد حرفياً في نص التعديل المحفوظ")
    if entry["change"] == "heading_only" and entry["new_text"] != entry["old_text"]:
        raise Mismatch(f"{where}: التعديل للعنوان وحده، فلا يتغير نص المادة")


def plan(batch: dict) -> dict:
    """يفحص الدفعة كلها دون كتابة. المعتمد سابقاً يُتخطى، والنظام غير الموجود في المكتبة يُذكر."""
    out: dict = {"adopt": [], "replace": [], "done": [], "missing": [], "without_replacement": []}
    laws: dict[str, dict] = {}
    for e in batch["articles"]:
        doc = _document(e)
        if not doc:
            out["missing"].append(f"{e['law']}، {e['label']}")
        elif q1("SELECT 1 FROM adopted_articles WHERE version_id=? AND label=?", (doc["current_version_id"], e["label"])):
            out["done"].append(f"{e['law']}، {e['label']}")
        else:
            _check(doc, e)
            laws.setdefault(e["url"], {"document": doc, "entries": []})["entries"].append(e)
    for law in laws.values():
        old = q1("SELECT full_text FROM document_versions WHERE id=?", (law["document"]["current_version_id"],))["full_text"]
        text = old
        for e in law["entries"]:
            text = _new_text(text, e)
        changed = {e["label"]: e["new_text"] for e in law["entries"]}
        before = [(a["label"], changed.get(a["label"], a["text"])) for a in arabic.split_articles(old)]
        after = [(a["label"], a["text"]) for a in arabic.split_articles(text)]
        if [(n, _flat(t)) for n, t in before] != [(n, _flat(t)) for n, t in after]:
            raise Mismatch(f"{law['document']['title']}: الاعتماد يغيّر مادة أخرى")
        out["adopt"].append({**law, "text": text})
    for e in batch["replaced"]:
        if not legal_registry.is_official(e.get("start_source")):
            raise Mismatch(f"{e['law']}: لا مصدر رسمي مسجل لنفاذ ما حل محله")
        doc = _document(e)
        if not doc:
            out["missing"].append(e["law"])
        elif doc["legal_status"] == "repealed":
            out["done"].append(e["law"])
        else:
            out["replace"].append({"document": doc, "entry": e})
            if not q1("SELECT 1 FROM documents WHERE official_url=? AND org_id IS NULL AND is_demo=0", (e.get("by_url"),)):
                out["without_replacement"].append(e["law"])
    return out


def backup() -> Path:
    """نسخة كاملة من قاعدة البيانات بجانبها قبل أي كتابة. لا تحل محل نسخة موجودة."""
    db = Path(settings.db_path)
    stamp = library.now_iso().replace(":", "").replace("-", "")[:15]
    names = (db.with_name(f"{db.stem}-before-adoption-{stamp}{n}.db") for n in ("", *(f"-{i}" for i in range(2, 100))))
    path = next(p for p in names if not p.exists())
    target = sqlite3.connect(path)
    try:
        get_conn().backup(target)
        if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("النسخة الاحتياطية غير سليمة")
    finally:
        target.close()
    return path


def _adopt(law: dict, batch: dict) -> int:
    doc, old_id, now = law["document"], law["document"]["current_version_id"], library.now_iso()
    names = "، ".join(e["label"] for e in law["entries"])
    vid = library.add_version(doc["id"], law["text"], None, f"اعتماد نص معدل بعد مطابقته بمصدرين رسميين: {names}")
    if vid is None:  # إصدار أضيف في محاولة لم تكتمل
        vid = q1("SELECT id FROM document_versions WHERE document_id=? ORDER BY version_no DESC LIMIT 1", (doc["id"],))["id"]
    labels = {e["label"] for e in law["entries"]}
    with tx() as c:
        c.execute("""UPDATE document_versions SET (original_filename, original_mime, original_size, original_sha256, original_storage, extraction_method,
                     extraction_quality, extraction_notes, language, text_encoding, auto_checks) = (SELECT original_filename, original_mime, original_size,
                     original_sha256, original_storage, extraction_method, extraction_quality, extraction_notes, language, text_encoding, auto_checks
                     FROM document_versions WHERE id=?) WHERE id=?""", (old_id, vid))
        for r in q("SELECT label, old_text, notes FROM amended_articles WHERE version_id=?", (old_id,)):
            if r["label"] not in labels:  # ما لم يُعتمد يبقى محجوباً بجانب تعديله
                c.execute("INSERT OR REPLACE INTO amended_articles(version_id, label, old_text, notes) VALUES (?,?,?,?)",
                          (vid, r["label"], r["old_text"], r["notes"]))
        c.execute("""INSERT OR REPLACE INTO adopted_articles(version_id, label, old_text, instrument, published, effective, sources, note, approved_on)
                     SELECT ?, label, old_text, instrument, published, effective, sources, note, approved_on FROM adopted_articles WHERE version_id=?""",
                  (vid, old_id))
        for e in law["entries"]:
            c.execute("""INSERT OR REPLACE INTO adopted_articles(version_id, label, old_text, instrument, published, effective, sources, note, approved_on)
                         VALUES (?,?,?,?,?,?,?,?,?)""",
                      (vid, e["label"], e["old_text"], e["instrument"], e["published"], e["effective"],
                       json.dumps(e["sources"], ensure_ascii=False), e["note"], batch["approved_on"]))
        c.execute("UPDATE document_versions SET review_status='superseded' WHERE id=?", (old_id,))
        c.execute("UPDATE document_versions SET review_status='approved', reviewed_at=?, review_notes=? WHERE id=?",
                  (now, f"{batch['approval']} التقرير: {batch['report']}", vid))
        c.execute("UPDATE documents SET current_version_id=?, last_internal_review_at=? WHERE id=?", (vid, now, doc["id"]))
    return vid


def run_all(names: list[str], apply: bool = False) -> dict[str, dict]:
    """يفحص كل الدفعات، ثم نسخة احتياطية واحدة، ثم يكتبها كلها معاً. أي اختلاف أو عطل لا يترك منها شيئاً."""
    batches = {n: load(n) for n in names}
    out = {}
    for name, batch in batches.items():
        todo = plan(batch)
        out[name] = {"applied": False, "done_before": todo["done"], "missing": todo["missing"], "without_replacement": todo["without_replacement"], "backup": None,
                     "articles": [f"{e['law']}، {e['label']}" for law in todo["adopt"] for e in law["entries"]],
                     "replaced": [r["entry"]["law"] for r in todo["replace"]], "waiting_for_owner": not batch["approved_on"]}
    ready = [n for n in names if batches[n]["approved_on"] and (out[n]["articles"] or out[n]["replaced"])]
    if not apply or not ready:
        return out
    saved = backup().name
    with whole():
        for name in ready:
            _write(batches[name])
    for name in ready:
        out[name].update(applied=True, backup=saved)
    library._INDEX.invalidate()
    return out


def _write(batch: dict) -> None:
    todo = plan(batch)
    for law in todo["adopt"]:
        _adopt(law, batch)
    with tx() as c:
        for r in todo["replace"]:
            c.execute("""UPDATE documents SET legal_status='repealed', status_evidence=?,
                         superseded_by_document_id=(SELECT id FROM documents WHERE official_url=? AND org_id IS NULL AND is_demo=0) WHERE id=?""",
                      (f"{r['entry']['evidence']} مصدر تاريخ النفاذ: {r['entry']['start_source']}", r["entry"].get("by_url"), r["document"]["id"]))


def run(name: str, apply: bool = False) -> dict:
    return run_all([name], apply)[name]


def of_version(version_id: int) -> dict[str, dict]:
    return {r["label"]: {**dict(r), "sources": json.loads(r["sources"])} for r in q(
        "SELECT label, old_text, instrument, published, effective, sources, note, approved_on FROM adopted_articles WHERE version_id=?", (version_id,))}
