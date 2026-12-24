"""يقيس هل تظهر المادة التي تجيب عن السؤال في أول النتائج، لا النظام وحده. محلي بالكامل.

DATABASE_PATH=... STRICT_SOURCES=true python scripts/eval_articles.py [tune|test] [--details]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import analysis  # noqa: E402


def rank(found: list[dict], wanted: dict[str, list[int]]) -> int:
    return next((i for i, r in enumerate(found, 1) if r["article_no"] in wanted.get(r["title"], ())), 0)


def main() -> None:
    data = json.loads((ROOT / "eval" / "article_questions.json").read_text(encoding="utf-8"))
    paths = {"تحليل القضية": lambda q: analysis.retrieve(q, [d["code"] for d in analysis.classify(q)]),
             "البحث المتقدم": lambda q: analysis.search_page(q, limit=8)}
    for part in [a for a in sys.argv[1:] if not a.startswith("--")] or ["tune", "test"]:
        for name, find in paths.items():
            ranks = []
            for case in data[part]:
                found = find(case["q"])
                ranks.append(rank(found, case["articles"]))
                if "--details" in sys.argv and ranks[-1] != 1:
                    print(ranks[-1], "|", case["q"], "|", list(case["articles"].values()), "| جاء:", "، ".join(f"{r['title'][:22]} {r['article_no']}" for r in found[:5]))
            n = len(ranks)
            print(f"== {part} · {name}: المادة أولاً {ranks.count(1)} من {n}، ضمن أول ثلاث {sum(0 < r <= 3 for r in ranks)}، ضمن أول ثمان {sum(r > 0 for r in ranks)}")


if __name__ == "__main__":
    main()
