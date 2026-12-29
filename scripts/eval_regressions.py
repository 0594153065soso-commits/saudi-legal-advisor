"""يعيد قياس الأسئلة التي تراجعت (eval/regressions.json) على المكتبة الحقيقية، ويفشل إن ساءت رتبتها أكثر.

    DATABASE_PATH=… python scripts/eval_regressions.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]


def verdict(rank: int, before: int, worst: int) -> str:
    if not rank or rank > worst:
        return "فشل"
    return "تراجع قائم" if rank > before else "عاد إلى رتبته"


def main() -> int:
    from eval_quality import ask, ranks
    failed = 0
    for case in json.loads((ROOT / "eval/regressions.json").read_text(encoding="utf-8"))["questions"]:
        rank = ranks(ask(("تراجع", 0, case["q"]))["case"], case["articles"])[1]
        state = verdict(rank, case["before"], case["worst"])
        failed += state == "فشل"
        print(f"{state} | {case['q']} | قبل {case['before']}، الآن {rank or 'لم تظهر'}، الحد {case['worst']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
