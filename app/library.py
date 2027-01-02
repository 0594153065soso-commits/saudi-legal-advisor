"""مكتبة الوثائق: الاستيراد، الإصدارات، المراجعة، الفهرسة، البحث النصي والدلالي."""
import difflib
import hashlib
import heapq
import json
import math
import re
import threading
import uuid
from array import array
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from typing import NamedTuple

from . import article_guide, arabic, competence, legal_registry, meaning, status_proof, understand
from .config import settings
from .db import q, q1, rows, tx

DOC_TYPES = {
    "law": "نظام", "exec_reg": "لائحة تنفيذية", "org_reg": "لائحة تنظيمية", "decision": "قرار",
    "royal_decree": "مرسوم ملكي", "royal_order": "أمر سامٍ", "circular": "تعميم", "rule": "قاعدة أو ضابط",
    "guide": "دليل إرشادي", "form": "نموذج رسمي", "judgment": "حكم قضائي منشور", "principle": "مبدأ قضائي",
    "code": "مدونة قضائية", "draft": "مشروع نظام أو لائحة", "treaty": "اتفاقية أو معاهدة", "faq": "سؤال وجواب رسمي",
}

LEGAL_STATUS = {
    "in_force": "نافذة", "amended": "معدلة", "repealed": "ملغاة", "draft": "مشروع (غير نافذ)",
    "expired": "منتهية", "unverified": "حالة النفاذ غير محسومة",
}

REVIEW_STATUS = {"pending": "قيد المراجعة", "approved": "معتمدة", "rejected": "مرفوضة", "superseded": "إصدار سابق"}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ الاستيراد والإصدارات
def create_document(meta: dict, full_text: str, submitted_by: int | None) -> dict:
    """ينشئ وثيقة جديدة بإصدار أول «قيد المراجعة». لا تستخدم في الإجابات حتى الاعتماد."""
    if meta.get("legal_status") in ("in_force", "amended"):
        # الحالة النظامية لا تثبت بالإدخال؛ تُوثق لاحقاً عبر تحقق رسمي مسجل (record_official_check)
        meta["legal_status"] = "unverified"
    if meta.get("doc_type") == "draft":
        meta["legal_status"] = "draft"
    fields = ["title", "doc_type", "issuer", "doc_number", "source_id", "country", "jurisdiction", "domain_code",
              "issued_at", "published_at", "effective_at", "amended_at", "legal_status", "status_evidence",
              "official_url", "file_url", "keywords", "usage_rights", "is_demo", "org_id"]
    vals = {k: meta.get(k) for k in fields if meta.get(k) is not None}
    vals["uid"] = "DOC-" + uuid.uuid4().hex[:12].upper()
    if submitted_by:
        vals["entered_by"] = submitted_by
    with tx() as c:
        cols = ",".join(vals)
        cur = c.execute(f"INSERT INTO documents({cols}) VALUES ({','.join('?' * len(vals))})", list(vals.values()))
        doc_id = cur.lastrowid
    vid = add_version(doc_id, full_text, submitted_by, "الإصدار الأول")
    return {"document_id": doc_id, "version_id": vid, "uid": vals["uid"]}


def add_version(doc_id: int, full_text: str, submitted_by: int | None, change_summary: str = "") -> int | None:
    """يضيف إصداراً جديداً إن تغيرت البصمة الرقمية. الإصدار السابق لا يُستبدل بصمت."""
    full_text = full_text.replace("\r\n", "\n").strip()
    h = sha256(full_text)
    last = q1("SELECT id, version_no, sha256 FROM document_versions WHERE document_id=? ORDER BY version_no DESC LIMIT 1", (doc_id,))
    if last and last["sha256"] == h:
        return None
    vno = (last["version_no"] + 1) if last else 1
    with tx() as c:
        cur = c.execute(
            "INSERT INTO document_versions(document_id, version_no, full_text, sha256, submitted_by, change_summary) VALUES (?,?,?,?,?,?)",
            (doc_id, vno, full_text, h, submitted_by, change_summary),
        )
        vid = cur.lastrowid
        for pos, a in enumerate(arabic.split_articles(full_text)):
            norm = arabic.normalize(a["text"])
            stemmed = " ".join(arabic.tokens(a["text"]))
            ac = c.execute(
                "INSERT INTO articles(version_id, document_id, article_no, label, text, norm_text, position) VALUES (?,?,?,?,?,?,?)",
                (vid, doc_id, a["article_no"], a["label"], a["text"], norm + " " + stemmed, pos),
            )
            c.execute("INSERT INTO articles_fts(rowid, norm_text) VALUES (?,?)", (ac.lastrowid, norm + " " + stemmed))
    _INDEX.invalidate()
    return vid


LIBRARY_DIR = "library"


def attach_original(version_id: int, filename: str, mime: str, data: bytes, method: str) -> dict:
    """يحفظ الملف الأصلي للإصدار كما هو (مشفراً) مع بصمته SHA-256. لا يُعدّل الأصل أبداً."""
    from pathlib import Path
    from .security import encrypt
    digest = hashlib.sha256(data).hexdigest()
    d = Path(settings.storage_dir) / LIBRARY_DIR
    d.mkdir(parents=True, exist_ok=True)
    key = f"{LIBRARY_DIR}/{digest}.bin"
    p = Path(settings.storage_dir) / key
    if not p.exists():
        p.write_bytes(encrypt(data))
    with tx() as c:
        c.execute("""UPDATE document_versions SET original_filename=?, original_mime=?, original_size=?, original_sha256=?,
                     original_storage=?, extraction_method=?, extraction_quality='needs_review' WHERE id=?""",
                  (filename[:200], mime, len(data), digest, key, method, version_id))
    return {"original_sha256": digest, "original_size": len(data), "extraction_quality": "needs_review"}


def read_original(version_id: int) -> tuple[dict, bytes]:
    """يعيد الأصل بعد التحقق من أن بصمته لم تتغير منذ الحفظ."""
    from pathlib import Path
    from .security import decrypt
    v = q1("SELECT original_filename, original_mime, original_sha256, original_storage FROM document_versions WHERE id=?", (version_id,))
    if not v or not v["original_storage"]:
        raise LookupError("لا يوجد ملف أصلي لهذا الإصدار")
    data = decrypt((Path(settings.storage_dir) / v["original_storage"]).read_bytes())
    if hashlib.sha256(data).hexdigest() != v["original_sha256"]:
        raise RuntimeError("بصمة الملف الأصلي لا تطابق المسجلة؛ قد يكون الملف تغير أو تلف")
    return dict(v), data


def restore_originals(bundle_dirs: list) -> dict:
    """يعيد حفظ أصل لا يُفتح (مفقود أو مشفر بمفتاح ضاع) من ملفات الحزمة، إن طابقت بصمته المسجلة. ما يُفتح لا يُمس."""
    from pathlib import Path
    from .security import encrypt
    out = {"readable": 0, "restored": 0, "missing": []}
    for v in q("SELECT v.id, v.original_sha256 sha, v.original_storage key, d.title FROM document_versions v "
               "JOIN documents d ON d.id=v.document_id WHERE v.original_storage IS NOT NULL"):
        try:
            read_original(v["id"])
            out["readable"] += 1
            continue
        except Exception:  # noqa: BLE001 — أي سبب يمنع فتحه يعالج بالطريقة نفسها
            pass
        data = next((p.read_bytes() for d in bundle_dirs if (p := Path(d) / "files" / str(v["sha"])).is_file()), None)
        if data is None or hashlib.sha256(data).hexdigest() != v["sha"]:
            out["missing"].append(v["title"])
            continue
        path = Path(settings.storage_dir) / v["key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_suffix(".new")
        fresh.write_bytes(encrypt(data))
        fresh.replace(path)
        out["restored"] += 1
    return out


EXTRACTION_QUALITY = {"unknown": "غير مقيّمة", "good": "جيدة (طابقها إنسان بالأصل)", "needs_review": "تحتاج مراجعة", "poor": "ضعيفة"}


def set_extraction_quality(version_id: int, quality: str, notes: str) -> None:
    if quality not in EXTRACTION_QUALITY:
        raise ValueError("تقييم غير معروف")
    v = q1("SELECT review_status FROM document_versions WHERE id=?", (version_id,))
    if not v:
        raise LookupError("الإصدار غير موجود")
    if v["review_status"] != "pending":
        raise ValueError("لا يُعدل تقييم إصدار تمت مراجعته")
    with tx() as c:
        c.execute("UPDATE document_versions SET extraction_quality=?, extraction_notes=? WHERE id=?", (quality, notes, version_id))


def review_version(version_id: int, reviewer_id: int, approve: bool, notes: str = "") -> dict:
    v = q1("SELECT * FROM document_versions WHERE id=?", (version_id,))
    if not v:
        raise ValueError("الإصدار غير موجود")
    if v["review_status"] != "pending":
        raise ValueError("هذا الإصدار تمت مراجعته سابقاً")
    if v["submitted_by"] and v["submitted_by"] == reviewer_id:
        raise PermissionError("لا يجوز اعتماد إصدار قدّمته بنفسك (مبدأ الفصل بين المهام)")
    if approve and v["original_sha256"] and v["extraction_quality"] != "good":
        # نص مستخرج آلياً من ملف (PDF/DOCX/OCR): لا اعتماد قبل أن يقارن إنسان النص بالأصل ويحكم بجودته
        raise ValueError("لا يمكن اعتماد نص مستخرج من ملف قبل تقييم جودة الاستخراج بـ«جيدة» بعد مقارنته بالأصل")
    with tx() as c:
        if approve:
            c.execute("UPDATE document_versions SET review_status='superseded' WHERE document_id=? AND review_status='approved'", (v["document_id"],))
            c.execute("UPDATE document_versions SET review_status='approved', reviewed_by=?, reviewed_at=?, review_notes=? WHERE id=?",
                      (reviewer_id, now_iso(), notes, version_id))
            # الاعتماد مراجعة داخلية للنص المقدم، وليس تحققاً من المصدر الرسمي (لا نحدّث last_verified_at هنا)
            c.execute("UPDATE documents SET current_version_id=?, last_internal_review_at=? WHERE id=?", (version_id, now_iso(), v["document_id"]))
        else:
            c.execute("UPDATE document_versions SET review_status='rejected', reviewed_by=?, reviewed_at=?, review_notes=? WHERE id=?",
                      (reviewer_id, now_iso(), notes, version_id))
    if approve and v["version_no"] > 1:
        d = q1("SELECT title, domain_code FROM documents WHERE id=?", (v["document_id"],))
        with tx() as c:
            c.execute("INSERT INTO alerts(domain_code, document_id, title, body) VALUES (?,?,?,?)",
                      (d["domain_code"], v["document_id"], f"تحديث: {d['title']}",
                       f"اعتُمد الإصدار {v['version_no']} من الوثيقة. {v['change_summary'] or ''}".strip()))
    _INDEX.invalidate()
    return {"version_id": version_id, "approved": approve}


def record_official_check(doc_id: int, checker_id: int, matches: bool, notes: str, status_confirmed: str | None = None) -> dict:
    """يسجل مقارنة موثقة بالنص المنشور رسمياً. وحده يحدّث «آخر تحقق من المصدر»."""
    d = q1("SELECT id, current_version_id, official_url, source_id FROM documents WHERE id=?", (doc_id,))
    if not d:
        raise ValueError("الوثيقة غير موجودة")
    if not d["official_url"] or not d["source_id"]:
        raise ValueError("لا يمكن التحقق دون مصدر مسجل ورابط رسمي")
    ts = now_iso()
    with tx() as c:
        c.execute("INSERT INTO source_verifications(document_id, version_id, checked_by, checked_at, official_url, matches, status_confirmed, notes) VALUES (?,?,?,?,?,?,?,?)",
                  (doc_id, d["current_version_id"], checker_id, ts, d["official_url"], 1 if matches else 0, status_confirmed, notes))
        if matches:
            c.execute("UPDATE documents SET last_verified_at=? WHERE id=?", (ts, doc_id))
            if status_confirmed in ("in_force", "amended"):
                c.execute("UPDATE documents SET legal_status=?, status_verified_by=?, status_verified_at=? WHERE id=?",
                          (status_confirmed, checker_id, ts, doc_id))
                # تحقق إنسان من الحالة الحالية، فلم يعد تنبيه أم القرى صحيحاً
                c.execute("UPDATE documents SET approval_mode='auto_official' WHERE id=? AND approval_mode IN ('auto_gazette','auto_consolidated','auto_ocr')", (doc_id,))
        else:
            # عدم المطابقة يوقف الوثيقة فوراً حتى تُصحح
            c.execute("UPDATE documents SET is_enabled=0 WHERE id=?", (doc_id,))
    _INDEX.invalidate()
    return {"document_id": doc_id, "matches": matches, "checked_at": ts}


def diff_versions(old_vid: int, new_vid: int) -> dict:
    a = q1("SELECT full_text, version_no FROM document_versions WHERE id=?", (old_vid,))
    b = q1("SELECT full_text, version_no FROM document_versions WHERE id=?", (new_vid,))
    if not a or not b:
        raise ValueError("إصدار غير موجود")
    ops = []
    sm = difflib.SequenceMatcher(None, a["full_text"].split("\n"), b["full_text"].split("\n"))
    al, bl = a["full_text"].split("\n"), b["full_text"].split("\n")
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            ops.append({"op": "equal", "text": "\n".join(al[i1:i2])})
        else:
            if i2 > i1:
                ops.append({"op": "removed", "text": "\n".join(al[i1:i2])})
            if j2 > j1:
                ops.append({"op": "added", "text": "\n".join(bl[j1:j2])})
    return {"old_version": a["version_no"], "new_version": b["version_no"], "ops": ops}


def diff_texts(a: str, b: str) -> list[dict]:
    ops = []
    al, bl = a.split("\n"), b.split("\n")
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, al, bl).get_opcodes():
        if tag == "equal":
            ops.append({"op": "equal", "text": "\n".join(al[i1:i2])})
        else:
            if i2 > i1:
                ops.append({"op": "removed", "text": "\n".join(al[i1:i2])})
            if j2 > j1:
                ops.append({"op": "added", "text": "\n".join(bl[j1:j2])})
    return ops


# ------------------------------------------------------------------ البحث
class Article(NamedTuple):
    id: int
    article_no: int | None
    label: str
    norm_text: str
    formal: bool


class SemanticIndex:
    """بحث دلالي خفيف (متجهات n-gram حرفية مع TF-IDF). قابل للاستبدال بمزود تضمين ومتجهات خارجي."""

    def __init__(self):
        self._lock = threading.RLock()  # البناء مرة واحدة وإن تزامنت أول الأسئلة
        self._generation = 0
        self._postings: dict[str, tuple[array, array]] | None = None  # جزء الكلمة ← المواد التي فيها ووزنه في كل منها
        self._idf: dict[str, float] = {}
        self._speller: understand.Speller | None = None
        self._meaning: meaning.Library | None = None
        self._texts: dict[str, dict[int, str]] = {}
        # لكل نظام عند الحاجة إليه: طول كل مادة بالكلمات، والكلمة ← مواده وعدد مرات ورودها فيها
        self._laws: dict[str, tuple[dict[int, int], dict[str, dict[int, float]]]] = {}
        self._versions: dict[int, list[Article]] = {}

    def invalidate(self):
        # بلا قفل عمداً: يُستدعى أحياناً والقاعدة مقفلة، والباني ينتظر القاعدة وهو يمسك قفل الفهرس
        self._generation += 1
        self._postings = self._speller = self._meaning = None
        self._laws, self._texts, self._versions = {}, {}, {}

    def articles(self, version_ids: list[int]) -> dict[int, list[Article]]:
        """مواد كل إصدار بلا نصوصها الأصلية. الأهلية تُقرأ من القاعدة في كل بحث، ومواد الإصدار المعتمد لا تتغير."""
        with self._lock:
            held = self._versions
            missing = [v for v in version_ids if v not in held]
            for i in range(0, len(missing), 500):
                part = missing[i:i + 500]
                found: dict[int, list[Article]] = {v: [] for v in part}
                for r in q(f"SELECT id, version_id, article_no, label, norm_text, substr(text, 1, 200) AS head FROM articles WHERE version_id IN ({','.join('?' * len(part))})", part):
                    found[r["version_id"]].append(Article(r["id"], r["article_no"], r["label"], r["norm_text"], _formal(arabic.normalize(r["head"]))))
                held.update(found)
            return {v: held[v] for v in version_ids}

    def meaning(self) -> meaning.Library:
        held = self._meaning
        if held is None:
            held = self._meaning = meaning.Library(current_articles() if meaning.model() else [])
        return held

    def speller(self) -> understand.Speller:
        """مصحح إملاء كلماته الصحيحة هي كلمات المكتبة نفسها."""
        speller = self._speller
        if speller is None:
            speller = self._speller = understand.Speller(Counter(w for r in q("SELECT a.text FROM articles a JOIN documents d ON d.current_version_id=a.version_id")
                                                       for w in arabic.normalize(r["text"]).split()))
        return speller

    @staticmethod
    def _grams(text: str) -> Counter:
        toks = arabic.tokens(text, expand=False)
        c: Counter = Counter()
        for t in toks:
            c["w:" + t] += 2
            p = f"#{t}#"
            for i in range(len(p) - 2):
                c[p[i:i + 3]] += 1
        return c

    def texts(self, title: str) -> dict[int, str]:
        texts = self._texts.get(title)
        if texts is None:
            texts = self._texts[title] = {r["id"]: arabic.normalize(r["text"]) for r in
                                  q("SELECT a.id, a.text FROM articles a JOIN documents d ON d.current_version_id=a.version_id WHERE d.title=?", (title,))}
        return texts

    def within(self, title: str, terms: dict[str, float]) -> dict[int, float]:
        """ترتيب مواد نظام واحد بألفاظ السؤال: اللفظ النادر في النظام نفسه أدل من لفظ في كل مواده. من 0 إلى 1."""
        law = self._laws.get(title)
        if law is None:
            rs = q("SELECT a.id, a.text FROM articles a JOIN documents d ON d.current_version_id=a.version_id WHERE d.title=?", (title,))
            arts = {r["id"]: arabic.tokens(r["text"]) for r in rs}
            spread: dict[str, dict[int, float]] = {}
            for aid, toks in arts.items():
                for i, t in enumerate(toks):
                    at = spread.setdefault(t, {})
                    at[aid] = at.get(aid, 0) + 1.0 + (i < LEAD)
            law = self._laws[title] = {aid: len(toks) for aid, toks in arts.items()}, spread
        arts, spread = law
        size = sum(arts.values()) / (len(arts) or 1) or 1
        scores: Counter = Counter()
        for term, weight in terms.items():
            count: dict[int, float] = {}
            for t, at in spread.items():
                if t == term or (len(term) >= 3 and len(t) - len(term) <= 2 and t.startswith(term)):
                    for aid, n in at.items():
                        count[aid] = count.get(aid, 0) + n
            hits = {aid: n / (n + 1.2 * (0.4 + 0.6 * arts[aid] / size)) for aid, n in count.items()}
            rare = math.log(1 + (len(arts) - len(hits) + 0.5) / (len(hits) + 0.5))
            for aid, tf in hits.items():
                scores[aid] += weight * rare * tf
        top = max(scores.values(), default=0)
        return {aid: s / top for aid, s in scores.items()} if top else {}

    def _build(self) -> dict[str, tuple[array, array]]:
        generation = self._generation
        rs = q("""SELECT a.id, a.text FROM articles a JOIN documents d ON d.id=a.document_id
                  WHERE a.version_id = d.current_version_id""")
        grams = {r["id"]: self._grams(r["text"]) for r in rs}
        df: Counter = Counter()
        for g in grams.values():
            df.update(g.keys())
        n = max(len(grams), 1)
        self._idf = {k: math.log((n + 1) / (v + 0.5)) for k, v in df.items()}
        postings: dict[str, tuple[array, array]] = {}
        for aid in list(grams):
            for k, w in self._weigh(grams.pop(aid)).items():
                ids, weights = postings.setdefault(k, (array("q"), array("d")))
                ids.append(aid)
                weights.append(w)
        if generation == self._generation:
            self._postings = postings
        return postings

    def _weigh(self, g: Counter) -> dict[str, float]:
        v = {k: (1 + math.log(c)) * self._idf.get(k, 0.0) for k, c in g.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {k: x / norm for k, x in v.items()}

    def query(self, text: str, candidate_ids: set[int] | None = None) -> dict[int, float]:
        with self._lock:
            postings = self._postings or self._build()
        out: dict[int, float] = {}
        for k, w in self._weigh(self._grams(text)).items():
            for aid, v in zip(*postings.get(k, ((), ()))):
                out[aid] = out.get(aid, 0.0) + w * v
        return {aid: s for aid, s in out.items() if s > 0 and (candidate_ids is None or aid in candidate_ids)}


_INDEX = SemanticIndex()


def eligibility_clause(strict: bool | None = None) -> str:
    """شرط أهلية الوثيقة للعرض في البحث. الإجابات تشترط فوقه حالة مثبتة: answer_clause.
    يتطلب جدولي d (documents) و s (sources، بربط LEFT JOIN)."""
    base = ("d.is_enabled=1 AND d.country='SA' AND d.doc_type!='draft' "
            "AND d.legal_status NOT IN ('draft','repealed','expired') AND d.superseded_by_document_id IS NULL "
            "AND d.repealed_by_document_id IS NULL AND (s.id IS NULL OR s.status!='stopped')")
    today = now_iso()[:10]
    base += "".join(f" AND COALESCE(d.official_url,'')!='{url}'" for url, day in legal_registry.REPLACED_FROM.items() if day <= today)
    if settings.strict_sources if strict is None else strict:
        # الوضع الصارم (إلزامي في الإنتاج): مصدر رسمي نشط + رابط رسمي + حالة نظامية موثقة بسجل تحقق، ولا بيانات تجريبية.
        # مكتبة المؤسسة الخاصة مستثناة لأنها سياسات المؤسسة نفسها وتبقى معزولة بـ org_id.
        base += (" AND (d.org_id IS NOT NULL OR (d.is_demo=0 AND (s.status='active' OR (d.approval_mode IN ('auto_official','auto_gazette','auto_consolidated','auto_ocr') AND s.status='needs_review'))"
                 " AND d.official_url IS NOT NULL"
                 " AND ((d.legal_status IN ('in_force','amended') AND d.status_verified_at IS NOT NULL)"
                 # نصوص رسمية لم تُحسم حالتها: للبحث بتنبيه ظاهر، ولا تدخل الإجابات إلا بإثبات (answer_clause)
                 " OR (d.approval_mode IN ('auto_gazette','auto_consolidated','auto_ocr') AND d.legal_status='unverified'))))")
    return base


def answer_clause(strict: bool | None = None) -> str:
    """شرط دخول الوثيقة في الإجابات والاستشهاد: أهليتها للبحث، وحالة نفاذ مثبتة (app/status_proof.py)."""
    return eligibility_clause(strict) + status_proof.answer_clause()


def not_settled_now(article_ids: list[int]) -> list[str]:
    """أسماء الوثائق التي لم تعد تصلح سنداً لجواب من بين مواد استُشهد بها سابقاً: لم تُثبت حالتها، أو انتهت، أو أُلغيت."""
    ids = ",".join(str(int(i)) for i in article_ids)
    return [r["title"] for r in q(f"""SELECT DISTINCT d.title FROM articles a JOIN document_versions v ON v.id=a.version_id JOIN documents d ON d.id=v.document_id
                                      LEFT JOIN sources s ON s.id=d.source_id WHERE a.id IN ({ids}) AND COALESCE(({answer_clause()}), 0)=0""")]


def _eligible_filter(include_unapproved: bool, org_id: int | None, include_drafts: bool, answers: bool = False) -> tuple[str, list]:
    where = ["d.is_enabled=1", "d.country='SA'"]
    params: list = []
    if not include_unapproved:
        where.append("v.review_status='approved' AND v.id=d.current_version_id")
    else:
        where.append("v.id = (SELECT MAX(id) FROM document_versions WHERE document_id=d.id)")
    if not include_drafts:
        where.append(answer_clause() if answers else eligibility_clause())
    if org_id:
        where.append("(d.org_id IS NULL OR d.org_id=?)")
        params.append(org_id)
    else:
        where.append("d.org_id IS NULL")
    return " AND ".join(where), params


def is_staff(user: dict | None) -> bool:
    return bool(user) and user["role"] in ("admin", "reviewer", "content_manager")


def article_for_viewer(article_id: int, user: dict | None) -> dict | None:
    """سياسة عرض موحدة للمواد (العرض، المجاورات، المقارنة):
    غير الموظفين لا يرون إلا مواد إصدار معتمد أو سابق معتمد، لوثيقة مفعّلة، ضمن مكتبتهم."""
    a = q1("""SELECT a.*, d.org_id, d.is_enabled, d.current_version_id, v.review_status
              FROM articles a JOIN documents d ON d.id=a.document_id JOIN document_versions v ON v.id=a.version_id
              WHERE a.id=?""", (article_id,))
    if not a:
        return None
    if a["org_id"] and (not user or user.get("org_id") != a["org_id"]):
        return None
    if not is_staff(user) and (a["review_status"] not in ("approved", "superseded") or not a["is_enabled"]):
        return None
    return dict(a)


TITLE_WEIGHT = 0.8  # سؤال فيه اسم النظام كله تقريباً
LAW_WEIGHT = 1.8    # النظام الذي يحكم موضوع السؤال، عند أقوى دلالة (app/plain_speech.py وapp/saudi_lexicon.py)
MEANING_WEIGHT = 0.4  # قرب المادة من معنى السؤال بالنموذج المحلي (app/meaning.py)، صفر بلا نموذج
GUIDE_WEIGHT = 2.5     # المادة التي يدل عليها دليل المواقف الشائعة (app/article_guide.py)
ARTICLE_WEIGHT = 1.0  # ترتيب المادة داخل النظام الذي يحكم الموضوع (SemanticIndex.within)
OWN_WORD = 0.7        # كلمة السائل نفسها، ولفظ القاموس المقابل لها 1
LEAD = 25             # أول المادة يذكر موضوعها
LAW_BONUS = 0.3     # يرفع مواده وإن كُتبت بغير ألفاظ السائل، والدلالة الصريحة أضعاف الظنية (تكعيب القوة)
RARE_IN_TITLES = 6  # كلمة لا ترد إلا في أسماء قليلة («التدخين») تدل على النظام وحدها، بخلاف «العمل» و«الخاصة»


WIDE_WORD = 0.5     # لفظ من ألفاظ النظام كلها، حين يُعرف النظام من شبه السؤال بموقف لا من كلمة فيه
FORMAL = 0.5        # مواد التعاريف والأهداف والنفاذ لا تتقدم على ما يقرر الحكم
_FORMAL_RX = re.compile(r"^\W*(?:\d+\W+)?(?:لاغراض |في تطبيق |لغرض )?(?:.{0,40})?(?:يقصد ب(?:ال)?(?:الفاظ|عبار|كلم|مصطلح|مفرد|تعبير)|(?:يكون|تكون) لل?(?:الفاظ|كلم|عبار|مصطلح)|تدل (?:ال)?(?:الفاظ|كلم|عبار|مصطلح))"
                        r"|^\W*(?:\d+\W+)?(?:يهدف (?:هذا )?(?:ال)?(?:نظام|لايحه)|تهدف (?:هذه )?(?:ال)?(?:لايحه|احكام)|يعمل بهذ|يعمل بال(?:نظام|لايحه)|ينشر هذا|(?:يصدر|تصدر|يضع|يعد) \S+(?: \S+){0,6} (?:ال)?(?:لايحه|لوايح))")
_ASKS_MEANING_RX = re.compile(r"تعريف|معني|(?:ال)?مقصود|يقصد|يعني|(?:وش|ايش|ما|شنو) (?:هو|هي) (?!(?:ال)?(?:حقوق|عقوب|شروط|غرام|مده|مهله|اجراء|رسوم))|يعتبر .{0,20}(?:ولا|او) ")


def _formal(norm_text: str) -> bool:
    """مادة تعاريف أو أهداف أو نفاذ. «يقصد بجريمة التحرش…» ليست منها: تعرّف فعلاً لا ألفاظ النظام."""
    return bool(_FORMAL_RX.search(norm_text[:160]))


def current_articles() -> list[tuple[int, str, str]]:
    return [(r["id"], r["title"], r["text"]) for r in q("SELECT a.id, d.title, a.text FROM articles a JOIN documents d ON d.current_version_id=a.version_id")]


def understand_question(text: str) -> understand.Understanding:
    return understand.read(text, _INDEX.speller(), _INDEX.meaning().ask, meaning.other_subject)


def domains_of(titles: list[str]) -> list[str]:
    if not titles:
        return []
    return [r["domain_code"] for r in q(f"SELECT DISTINCT domain_code FROM documents WHERE domain_code IS NOT NULL AND title IN ({','.join('?' * len(titles))})", tuple(titles))]


@lru_cache(maxsize=4096)
def _title_words(title: str) -> frozenset[str]:
    return frozenset(w for w in arabic.tokens(title) if len(w) > 2)


def title_match(query: str, titles: set[str]) -> tuple[dict[str, float], set[str]]:
    """نصيب كل اسم وثيقة من كلمات السؤال موزوناً بندرة الكلمة (0 إلى 1)، والأسماء التي فيها كلمة نادرة من السؤال."""
    asked = set(arabic.tokens(query)) - arabic.QUERY_FILLER
    words = {t: _title_words(t) for t in titles}
    df = Counter(w for ws in words.values() for w in ws)
    share, named = {}, set()
    for title, ws in words.items():
        if not (hit := ws & asked):
            continue
        weight = {w: math.log((len(titles) + 1) / df[w]) for w in ws}
        share[title] = sum(weight[w] for w in hit) / (sum(weight.values()) or 1)
        if share[title] >= 0.3 and any(df[w] <= RARE_IN_TITLES and len(w) > 3 for w in hit) and len(titles) > 50:
            named.add(title)
    return share, named


def search_articles(query: str, *, limit: int = 8, domain: str | None = None, doc_type: str | None = None,
                    status: str | None = None, org_id: int | None = None, include_unapproved: bool = False,
                    include_drafts: bool = False, domains_boost: list[str] | None = None,
                    domains_only: list[str] | None = None, topics: list | None = None,
                    closeness: dict[int, float] | None = None, answers: bool = False) -> list[dict]:
    """بحث هجين: نصي (FTS5/BM25) + دلالي، مع فلاتر الدولة والنوع والحالة، وإعادة ترتيب حسب الجودة والنفاذ.
    answers: لما يُبنى عليه جواب، فلا يدخل إلا ما ثبتت حالته."""
    toks = list(dict.fromkeys(arabic.tokens(query, expand=True)))
    laws: dict[str, float] = {}
    for t in topics or []:
        for law in t.laws:
            laws[law] = max(laws.get(law, 0), t.weight)
    guided = article_guide.articles(query, _INDEX.texts) if topics is not None else {}
    if topics is not None:
        guided |= competence.articles(query, sorted(laws, key=lambda law: -laws[law]), _INDEX.texts)
    topics = topics or []
    ruling = laws.keys() | {law for law, _ in guided.values()}
    titles, named = title_match(query, {r["title"] for r in q("SELECT DISTINCT title FROM documents")})
    toks = list(dict.fromkeys([arabic.light_stem(arabic.normalize(w)) for t in topics for w in t.terms] + toks))
    if not toks:
        return []
    where, params = _eligible_filter(include_unapproved, org_id, include_drafts, answers)
    proven = status_proof.proven()
    if domain:
        where += " AND d.domain_code=?"
        params.append(domain)
    if domains_only:
        where += (f" AND (d.domain_code IS NULL OR d.domain_code IN ({','.join('?' * len(domains_only))})"
                  f" OR d.title IN ({','.join('?' * len(ruling | named))}))")
        params.extend([*domains_only, *(ruling | named)])
    if doc_type:
        where += " AND d.doc_type=?"
        params.append(doc_type)
    if status:
        ids = ",".join(map(str, proven))
        where += f" AND CASE WHEN d.id IN ({ids}) THEN 'in_force' ELSE d.legal_status END=?"
        params.append(status)
    docs = rows(q(f"""SELECT d.id AS document_id, v.id AS version_id, d.title, d.issuer, d.doc_type,
                             d.legal_status, d.official_url, d.last_verified_at, d.is_demo, d.domain_code, d.uid, d.approval_mode, v.version_no,
                             v.review_status
                      FROM documents d JOIN document_versions v ON v.document_id=d.id
                      LEFT JOIN sources s ON s.id=d.source_id
                      WHERE {where}""", params))
    for d in docs:
        status_proof.settle(d, proven)
    held = _INDEX.articles([d["version_id"] for d in docs])
    eligible = {a.id: (a, d) for d in docs for a in held[d["version_id"]]}
    if not eligible:
        return []
    ref = arabic.parse_article_ref(query)
    exact: set[int] = set()
    if ref:
        for aid, (a, d) in eligible.items():
            if a.article_no != ref["article_no"]:
                continue
            title_toks = set(arabic.tokens(d["title"]))
            if not ref["title_hint"] or all(t in title_toks for t in ref["title_hint"]):
                exact.add(aid)
    fts_q = " OR ".join('"' + t.replace('"', "") + '"*' for t in toks[:40])
    bm = {}
    try:
        for r in q("SELECT rowid, bm25(articles_fts) AS s FROM articles_fts WHERE articles_fts MATCH ?", (fts_q,)):
            if r["rowid"] in eligible:
                bm[r["rowid"]] = -r["s"]
    except Exception:
        bm = {}
    sem = _INDEX.query(" ".join(toks) + " " + query, set(eligible) if include_unapproved is False else None)
    sem = {k: v for k, v in sem.items() if k in eligible}
    closeness = {k: v for k, v in (closeness or {}).items() if k in eligible}
    own = {w: OWN_WORD for w in arabic.tokens(query) if w not in arabic.QUERY_FILLER}
    inside: dict[int, float] = {}
    for law in laws:
        spoken = {arabic.light_stem(arabic.normalize(w)): 1.0 for t in topics if law in t.laws for w in t.terms}
        general = {} if spoken else {arabic.light_stem(arabic.normalize(w)): WIDE_WORD for t in topics if law in t.laws for w in t.wide}
        for aid, s in _INDEX.within(law, general | own | spoken).items():
            if aid in eligible:
                inside[aid] = s
    max_bm = max(bm.values(), default=0) or 1.0
    meaning_asked = bool(_ASKS_MEANING_RX.search(arabic.normalize(query)))

    def score(aid: int, covered: float) -> float:
        s = 0.55 * (bm.get(aid, 0) / max_bm) + 0.45 * sem.get(aid, 0) + MEANING_WEIGHT * closeness.get(aid, 0)
        if aid in exact:
            s = max(s, 0.5) + 1.0   # طلب صريح لمادة بعينها يتقدم على التشابه
        a, r = eligible[aid]
        # تكافؤ ما يُستخدم: لا نمنح الأحدث مرتبة أعلى تلقائياً؛ نعطي وزناً خفيفاً لحالة النفاذ المؤكدة والمجال
        if r["legal_status"] == "in_force":
            s *= 1.1
        if domains_boost and r["domain_code"] in domains_boost:
            s *= 1.25
        s *= 0.7 + 0.3 * covered
        s *= 1 + TITLE_WEIGHT * titles.get(r["title"], 0.0)
        if r["title"] in laws:
            s = s * (1 + (LAW_WEIGHT - 1) * laws[r["title"]]) + LAW_BONUS * laws[r["title"]] ** 3
            s += ARTICLE_WEIGHT * laws[r["title"]] * inside.get(aid, 0)
        if aid in guided:
            s += GUIDE_WEIGHT * guided[aid][1]
        if a.article_no == 0 and a.label == "الديباجة":
            s *= 0.5
        elif not meaning_asked and aid not in guided and aid not in exact and a.formal:
            s *= FORMAL
        return s

    def covered(aid: int) -> float:
        """تغطية ألفاظ السؤال في المادة."""
        text = eligible[aid][0].norm_text
        return min(sum(1 for t in toks if t in text) / len(toks) * 3, 1)

    # عدّ الألفاظ هو الأبطأ: نرتب بأعلى درجة ممكنة لكل مادة، ونعدّ حتى لا يبقى ما يمكن أن يدخل النتائج
    found = set(bm) | set(sem) | set(closeness) | set(inside) | {a for a in guided if a in eligible} | exact
    best: list[tuple[float, int]] = []
    for most, aid in sorted(((score(aid, 1), aid) for aid in found), reverse=True):
        if len(best) == limit and most < best[0][0]:
            break
        heapq.heappush(best, (score(aid, covered(aid)), aid))
        if len(best) > limit:
            heapq.heappop(best)
    scored = sorted(best, reverse=True)
    ids = [aid for _, aid in scored]
    texts = {r["id"]: r["text"] for r in q(f"SELECT a.id, a.text FROM articles a WHERE a.id IN ({','.join('?' * len(ids))})", ids)}
    out = []
    for s, aid in scored:
        a, d = eligible[aid]
        r = {"id": a.id, "article_no": a.article_no, "label": a.label, "text": texts[aid], **d}
        r["score"] = round(s, 4)
        r["guided"] = aid in guided
        r["closeness"] = closeness.get(aid, 0)
        r["named_in_query"] = r["title"] in named
        r["match_reasons"] = _match_reasons(r, toks, aid in exact, ref, bm.get(aid, 0) > 0, sem.get(aid, 0) > 0, domains_boost)
        out.append(r)
    return out


def _match_reasons(r: dict, toks: list[str], is_exact: bool, ref: dict | None, by_text: bool, by_sem: bool,
                   domains_boost: list[str] | None) -> list[str]:
    """سبب اختيار المصدر، معروضاً للمستخدم (القسم 6 من الرسالة الثانية)."""
    reasons = []
    if is_exact:
        reasons.append(f"رقم المادة المطلوب ({ref['article_no']})" + (" واسم الوثيقة" if ref and ref["title_hint"] else ""))
    norm = arabic.normalize(r["text"]) + " " + " ".join(arabic.tokens(r["text"]))
    hits = [t for t in toks if len(t) > 2 and t in norm][:4]
    if by_text and hits:
        reasons.append("كلمات مطابقة: " + "، ".join(hits))
    if by_sem:
        reasons.append("تقارب في المعنى مع سؤالك")
    if domains_boost and r.get("domain_code") in domains_boost:
        reasons.append("من مجال المسألة")
    if r.get("legal_status") == "in_force":
        reasons.append("حالتها نافذة بتحقق مسجل")
    elif r.get("legal_status") == "unverified":
        reasons.append("حالة نفاذها غير محسومة: تحقق منها في المصدر الرسمي قبل الاستناد إليها")
    return reasons or ["أقرب نتيجة متاحة"]


def neighbours(article: dict) -> list[dict]:
    """المواد المجاورة لتوفير السياق."""
    return rows(q("SELECT id, article_no, label, text FROM articles WHERE version_id=? AND position IN (SELECT position-1 FROM articles WHERE id=? UNION SELECT position+1 FROM articles WHERE id=?)",
                  (article["version_id"], article["id"], article["id"])))


def search_judgments(query: str, limit: int = 5, domain: str | None = None, include_unapproved: bool = False) -> list[dict]:
    toks = set(arabic.tokens(query, expand=True))
    if not toks:
        return []
    sql = "SELECT j.* FROM judgments j LEFT JOIN sources s ON s.id=j.source_id WHERE j.country='SA'"
    if settings.strict_sources:
        sql += " AND j.is_demo=0 AND s.status='active' AND j.publication_ref IS NOT NULL"
    params: list = []
    if not include_unapproved:
        sql += " AND j.review_status='approved'"
    if domain:
        sql += " AND j.domain_code=?"
        params.append(domain)
    out = []
    for r in q(sql, params):
        jt = set(r["norm_text"].split())
        common = toks & jt
        if not common:
            continue
        score = len(common) / math.sqrt(len(toks) * max(len(jt), 1))
        d = dict(r)
        d["score"] = round(score, 4)
        d["matched_terms"] = sorted(common)
        out.append(d)
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def judgment_norm(j: dict) -> str:
    return " ".join(arabic.tokens(" ".join(str(j.get(k) or "") for k in ("dispute_type", "facts", "claims", "legal_issues", "principle", "ruling"))))


def document_detail(doc_id: int, version_id: int | None = None) -> dict | None:
    d = q1("SELECT d.*, s.name_ar AS source_name FROM documents d LEFT JOIN sources s ON s.id=d.source_id WHERE d.id=?", (doc_id,))
    if not d:
        return None
    d = dict(d)
    vid = version_id or d["current_version_id"]
    d["versions"] = rows(q("SELECT id, version_no, sha256, review_status, change_summary, created_at, reviewed_at FROM document_versions WHERE document_id=? ORDER BY version_no DESC", (doc_id,)))
    d["articles"] = rows(q("SELECT id, article_no, label, text FROM articles WHERE version_id=? ORDER BY position", (vid,))) if vid else []
    d["shown_version_id"] = vid
    d["links"] = rows(q("""SELECT l.relation, d2.id, d2.title FROM document_links l JOIN documents d2 ON d2.id=l.to_document_id WHERE l.from_document_id=?
                          UNION SELECT l.relation, d2.id, d2.title FROM document_links l JOIN documents d2 ON d2.id=l.from_document_id WHERE l.to_document_id=?""", (doc_id, doc_id)))
    d["doc_type_ar"] = DOC_TYPES.get(d["doc_type"], d["doc_type"])
    d["legal_status_ar"] = LEGAL_STATUS.get(d["legal_status"], d["legal_status"])
    d["chain"] = document_chain(doc_id)
    return d


CHAIN_LABELS = {"amends": "تعدّل", "amended_by": "عُدّلت بـ", "repealed_by": "أُلغيت بـ", "repeals": "تلغي",
                "superseded_by": "حلّت محلها", "supersedes": "تحل محل"}


def document_chain(doc_id: int) -> list[dict]:
    """سلسلة التعديل والإلغاء والاستبدال في الاتجاهين، لتتبع أي نص هو الساري (القسم 6)."""
    d = q1("SELECT amends_document_id, repealed_by_document_id, superseded_by_document_id FROM documents WHERE id=?", (doc_id,))
    if not d:
        return []
    out = []

    def add(rel, rs):
        for r in rs:
            if r and r["id"] != doc_id:
                out.append({"relation": rel, "relation_ar": CHAIN_LABELS[rel], "id": r["id"], "title": r["title"],
                            "legal_status": r["legal_status"], "legal_status_ar": LEGAL_STATUS.get(r["legal_status"])})
    one = lambda i: [q1("SELECT id, title, legal_status FROM documents WHERE id=? AND is_enabled=1 AND org_id IS NULL", (i,))] if i else []
    many = lambda col: rows(q(f"SELECT id, title, legal_status FROM documents WHERE {col}=? AND is_enabled=1 AND org_id IS NULL", (doc_id,)))
    add("amends", one(d["amends_document_id"]))
    add("amended_by", many("amends_document_id"))
    add("repealed_by", one(d["repealed_by_document_id"]))
    add("repeals", many("repealed_by_document_id"))
    add("superseded_by", one(d["superseded_by_document_id"]))
    add("supersedes", many("superseded_by_document_id"))
    return out


def to_json(x) -> str:
    return json.dumps(x, ensure_ascii=False)
