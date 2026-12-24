"""يقيس وصول الأسئلة العادية إلى نظامها على مكتبة حقيقية: DATABASE_PATH=... STRICT_SOURCES=true python scripts/eval_search.py [dev|held_out|fresh|blind]"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import analysis  # noqa: E402


def main() -> None:
    data = json.loads((ROOT / "eval" / "search_questions.json").read_text(encoding="utf-8"))
    for part in sys.argv[1:] or ["dev", "held_out", "fresh", "blind"]:
        first = used = 0
        for case in data[part]:
            found = analysis.retrieve(case["q"], [d["code"] for d in analysis.classify(case["q"])])
            hits = [i for i, r in enumerate(found, 1) if any(law in r["title"] for law in case["laws"])]
            first += hits[:1] == [1]
            used += bool(hits)
            if hits[:1] != [1]:
                print(f"{'متأخر' if hits else 'لم يصل'} | {case['q']} | المنتظر: {case['laws'][0]} | جاء: "
                      + "، ".join(dict.fromkeys(r["title"][:45] for r in found[:4])))
        print(f"== {part}: وصل {used} من {len(data[part])}، وأول نتيجة صحيحة في {first}\n")
    for question in data["off_topic"]:
        found = analysis.retrieve(question, [d["code"] for d in analysis.classify(question)])
        if found:
            print(f"سؤال غير قانوني وجد نتائج | {question} | " + "، ".join(r["title"][:45] for r in found[:3]))


if __name__ == "__main__":
    main()
