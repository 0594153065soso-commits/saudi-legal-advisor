"""إثبات حالة النفاذ من مصدر رسمي ثانٍ (app/adoptions/status.json).

الوثيقة التي لم يحسم مصدرها حالتها (unverified) لا تدخل الإجابات إلا إذا أثبت مصدر رسمي آخر أنها النص الساري،
ويُسجل رابطه وتاريخه وبصمته. الإثبات مربوط ببصمة النص أو الملف الذي قورن، فلا ينتقل إلى نص غيره.
يُطبق وقت القراءة: لا يغيّر صفوف المكتبة، فلا يحتاج تحديث البرنامج إلى تعديل بياناتها."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .db import q

MODE = "status_proven"
LABEL = "نص الجهة الرسمية، وتحققنا من حالته من مصدر رسمي ثانٍ — لم يراجعه محامٍ"
FILE = Path(__file__).parent / "adoptions" / "status.json"
ENTRIES: dict[str, dict] = {e["url"]: e for e in json.loads(FILE.read_text("utf-8"))["documents"]}


def today() -> str:
    """التاريخ بتوقيت المملكة."""
    return (datetime.now(timezone.utc) + timedelta(hours=3)).date().isoformat()


def proven() -> dict[int, dict]:
    """وثائق المكتبة العامة غير المحسومة التي يطابق نصها الحالي نصاً ثبتت حالته."""
    if not ENTRIES:
        return {}
    out = {}
    for r in q(f"""SELECT d.id, d.official_url, v.sha256, v.original_sha256 FROM documents d JOIN document_versions v ON v.id=d.current_version_id
                   WHERE d.org_id IS NULL AND d.legal_status='unverified' AND d.official_url IN ({','.join('?' * len(ENTRIES))})""", list(ENTRIES)):
        e = ENTRIES[r["official_url"]]
        if e.get("valid_until") and today() >= e["valid_until"]:  # يوم يبدأ العمل بما حل محلها
            continue
        if r["sha256"] == e["text_sha256"] or (e["original_sha256"] and r["original_sha256"] == e["original_sha256"]):
            out[r["id"]] = e
    return out


def answer_clause() -> str:
    """ما يُبنى عليه جواب: حالة مثبتة، أو مكتبة المؤسسة نفسها، أو بيانات تجريبية موسومة (والوضع الصارم يمنعها)."""
    ids = ",".join(map(str, proven()))
    return f" AND (d.org_id IS NOT NULL OR d.is_demo=1 OR d.legal_status IN ('in_force','amended') OR d.id IN ({ids}))"


def settle(row: dict, known: dict[int, dict] | None = None, key: str = "document_id") -> dict:
    """يعرض الوثيقة المثبتة بحالتها وسندها بدل تنبيه «غير محسومة»."""
    e = (proven() if known is None else known).get(row[key])
    if e and row["legal_status"] == "unverified":
        row["legal_status"], row["approval_mode"] = "in_force", MODE
        row["status_proof"] = {"text": f"{e['authority']}: «{e['quote']}» (اطلعنا عليه في {e['checked_on']})", "url": e["second_url"]}
    return row
