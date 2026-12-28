"""قراءات محفوظة لملفات PDF رسمية مصورة، أو خطها لا يعطي نصاً عربياً سليماً.

لا يقرأ التطبيق الصور بنفسه. قُرئت كل صفحة مرة واحدة بأدوات مجانية محلية (scripts/read_scans.py): نص الصفحة من نموذج قراءة
عربي مفتوح، ثم قورن كلمة كلمة بقارئين مستقلين. الكلمة التي لم يؤيدها قارئ آخر تُتبع بعلامة DOUBT، والمادة التي فيها رقم أو نفي
لم يتأكد يُحجب نصها ويُكتب مكانه WITHHELD، فلا يُبنى عليها جواب.

كل ملف في app/readings اسمه بصمة ملف PDF الذي قُرئ، فلا تُستعمل قراءة إلا مع الملف نفسه، ولو غيّرت الجهة الملف سقطت القراءة.
"""
import json
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parent / "readings"
METHOD = "ocr-checked"
DOUBT = "[؟]"
WITHHELD = "(في هذه المادة رقم أو نفي لم نتأكد من قراءته من صورة الملف؛ راجع نصها في الملف الرسمي)"
MAX_DOUBT = 0.03      # أكثر من هذا من كلمات الوثيقة بلا تأييد: القراءة كلها لا يوثق بها
MAX_WITHHELD = 0.34   # أكثر من ثلث المواد محجوب: تبقى الوثيقة قيد المراجعة


@lru_cache(maxsize=1)
def catalog() -> dict[str, dict]:
    """{البصمة: القراءة بلا نصها}. القائمة مغلقة على الملفات المرفقة بالتطبيق."""
    out = {}
    for p in sorted(DIR.glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        r.pop("text")
        out[p.stem] = r
    return out


def urls() -> set[str]:
    return {r["url"] for r in catalog().values()}


def read(url: str, sha256: str) -> dict | None:
    """قراءة هذا الملف بعينه: الرابط والبصمة معاً."""
    meta = catalog().get(sha256)
    if not meta or meta["url"] != url:
        return None
    return json.loads((DIR / f"{sha256}.json").read_text(encoding="utf-8"))


def check(text: str) -> tuple[bool, str]:
    words = text.split()
    doubt = sum(w.startswith(DOUBT) or DOUBT in w for w in words)
    from . import arabic
    articles = [a for a in arabic.split_articles(text) if a["article_no"] > 0]
    withheld = sum(WITHHELD in a["text"] for a in articles)
    ok = bool(words) and doubt / len(words) <= MAX_DOUBT and withheld <= MAX_WITHHELD * max(len(articles), 1)
    return ok, f"{doubt} كلمة غير مؤكدة من {len(words)}، و{withheld} مادة محجوبة من {len(articles)}"
