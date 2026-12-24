"""يقيس وصول الأسئلة العامية إلى نظامها على مكتبة حقيقية، والامتناع عن الأسئلة التي لا سند لها. محلي بالكامل.

DATABASE_PATH=... STRICT_SOURCES=true python scripts/eval_search.py [dev|held_out|fresh|blind|tune ...]
python scripts/eval_search.py --last [--details]  # آخر أسئلة كُتبت بعد تثبيت البحث كله
python scripts/eval_search.py --final             # أسئلة كُتبت بعد القاموس وقبل نموذج المعنى
python scripts/eval_search.py --sealed            # المجموعة المختومة: العدد فقط، بلا تفاصيل، حتى لا يُضبط البحث عليها
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import analysis  # noqa: E402

_CONFUSED = {"ض": "ظ", "ظ": "ض", "ذ": "ز", "ث": "س", "ق": "غ", "غ": "ق", "ة": "ه", "ى": "ي", "ص": "س", "ط": "ت", "أ": "ا", "ئ": "ي"}


def misspell(question: str) -> str:
    """خطأ في كلمتين من السؤال: حرف ناقص أو مقدَّم أو مكرر أو بديل قريب. ثابت لكل سؤال حتى تصح المقارنة قبل التعديل وبعده."""
    rnd = random.Random(question)
    words = question.split()
    long = [i for i, w in enumerate(words) if len(w) >= 4]
    for i in rnd.sample(long, min(2, len(long))):
        w, k = words[i], rnd.randrange(1, len(words[i]) - 1)
        swaps = [j for j, ch in enumerate(w) if ch in _CONFUSED]
        kind = rnd.choice(["drop", "swap", "double"] + ["confuse"] * 2 * bool(swaps))
        if kind == "drop":
            w = w[:k] + w[k + 1:]
        elif kind == "swap":
            w = w[:k] + w[k + 1] + w[k] + w[k + 2:]
        elif kind == "double":
            w = w[:k] + w[k] * 3 + w[k + 1:]
        else:
            j = rnd.choice(swaps)
            w = w[:j] + _CONFUSED[w[j]] + w[j + 1:]
        words[i] = w
    return " ".join(words)


def ask(question: str) -> list[dict]:
    return analysis.retrieve(question, [d["code"] for d in analysis.classify(question)])


def measure(cases: list[dict], details: bool, change=lambda s: s) -> tuple[int, int]:
    reached = first = 0
    for case in cases:
        question = change(case["q"])
        found = ask(question)
        hits = [i for i, r in enumerate(found, 1) if any(law in r["title"] for law in case["laws"])]
        first += hits[:1] == [1]
        reached += bool(hits)
        if details and hits[:1] != [1]:
            print(f"{'متأخر' if hits else 'لم يصل'} | {question} | المنتظر: {case['laws'][0]} | جاء: "
                  + "، ".join(dict.fromkeys(r["title"][:45] for r in found[:4])))
    return reached, first


def main() -> None:
    sealed = json.loads((ROOT / "eval" / ("search_last.json" if "--last" in sys.argv else "search_final.json" if "--final" in sys.argv else "search_sealed.json")).read_text(encoding="utf-8"))
    data = json.loads((ROOT / "eval" / "search_questions.json").read_text(encoding="utf-8"))
    args = sys.argv[1:]
    ask("تجربة")  # بناء الفهرس خارج حساب الزمن
    started, asked = time.time(), 0
    if {"--sealed", "--final", "--last"} & set(args):
        cases = sealed["sealed"]
        for name, change in (("كما كُتبت", lambda s: s), ("بأخطاء إملائية", misspell)):
            reached, first = measure(cases, "--details" in args, change)
            asked += len(cases)
            print(f"== {name}: وصل {reached} من {len(cases)}، وأول نتيجة صحيحة في {first}")
        silent = sum(not ask(q) for q in sealed["abstain"])
        asked += len(sealed["abstain"])
        print(f"== امتنع عن {silent} من {len(sealed['abstain'])} سؤالاً لا سند له في المكتبة")
    else:
        for part in args or ["dev", "held_out", "fresh", "blind", "tune"]:
            change = misspell if part.endswith("~") else (lambda s: s)
            cases = data[part.rstrip("~")]
            reached, first = measure(cases, True, change)
            asked += len(cases)
            print(f"== {part}: وصل {reached} من {len(cases)}، وأول نتيجة صحيحة في {first}\n")
        for question in data["off_topic"]:
            if found := ask(question):
                print(f"سؤال غير قانوني وجد نتائج | {question} | " + "، ".join(r["title"][:45] for r in found[:3]))
        asked += len(data["off_topic"])
    print(f"متوسط زمن البحث: {(time.time() - started) / asked:.2f} ثانية")


if __name__ == "__main__":
    main()
