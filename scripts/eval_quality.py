"""يقيس وصول السؤال العامي إلى نظامه ومادته على المكتبة الحقيقية: كما كُتب، وبأخطاء إملائية، وبصياغة بديلة، وأسئلة الجهة، والامتناع. محلي بالكامل.

    DATABASE_PATH=… python scripts/eval_quality.py eval/quality_dev.json [--details]

eval/quality_dev.json مجموعة تطوير ضُبط البحث عليها، فأرقامها ليست دليلاً على الجودة.
eval/quality_independent.json كُتبت قبل المعالجة وقيست مرة قبلها ومرة بعدها. إن ضُبط شيء عليها صارت مجموعة تطوير ولزم غيرها.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]


def ask(job: tuple) -> dict:
    from app import analysis
    kind, qid, text = job
    domains = [d["code"] for d in analysis.classify(text)]
    slim = lambda found: [{"title": r["title"], "article": r["article_no"], "status": r["legal_status"]} for r in found]
    return {"kind": kind, "id": qid, "q": text, "case": slim(analysis.retrieve(text, domains)), "search": slim(analysis.search_page(text, limit=8))}


def ranks(found: list[dict], gold: dict[str, list[int]]) -> tuple[int, int]:
    law = next((i for i, r in enumerate(found, 1) if r["title"] in gold), 0)
    return law, next((i for i, r in enumerate(found, 1) if r["article"] in gold.get(r["title"], ())), 0)


def report(data: dict, answers: list[dict], details: bool) -> None:
    gold = {q["id"]: q for q in data["questions"]}
    for page, name in (("case", "تحليل القضية"), ("search", "البحث المتقدم")):
        for kind in ("كما كُتبت", "أخطاء إملائية", "صياغة بديلة"):
            rs = [ranks(a[page], gold[a["id"]]["articles"]) for a in answers if a["kind"] == kind]
            print(f"== {name} · {kind} ({len(rs)}): النظام أولاً {sum(l == 1 for l, _ in rs)}، ضمن خمسة {sum(0 < l <= 5 for l, _ in rs)} | "
                  f"المادة أولاً {sum(a == 1 for _, a in rs)}، ضمن ثلاث {sum(0 < a <= 3 for _, a in rs)}، ضمن ثمان {sum(0 < a <= 8 for _, a in rs)} | "
                  f"بلا نتائج {sum(not a[page] for a in answers if a['kind'] == kind)}")
        where = [ranks(a[page], gold[a["id"]]["articles"])[1] for a in answers if a["kind"] == "كما كُتبت" and gold[a["id"]].get("kind") == "جهة"]
        print(f"== {name} · أسئلة الجهة: المادة أولاً {sum(r == 1 for r in where)} من {len(where)}")
        none = [a for a in answers if a["kind"] == "امتناع"]
        print(f"== {name} · امتنع عن {sum(not a[page] for a in none)} من {len(none)}")
    if details:
        for a in answers:
            if a["kind"] == "امتناع":
                if a["case"]:
                    print("لم يمتنع |", a["q"], "|", a["case"][0])
            elif (r := ranks(a["case"], gold[a["id"]]["articles"]))[1] != 1:
                print(a["kind"], a["id"], "|", a["q"], "| النظام", r[0], "المادة", r[1], "|", a["case"][:2])


def main() -> None:
    from eval_search import misspell
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    jobs = [(kind, q["id"], text) for q in data["questions"] for kind, text in (("كما كُتبت", q["q"]), ("أخطاء إملائية", misspell(q["q"])), ("صياغة بديلة", q.get("alt"))) if text]
    jobs += [("امتناع", i, q) for i, q in enumerate(data["abstain"], 1)]
    with ProcessPoolExecutor() as pool:
        report(data, list(pool.map(ask, jobs, chunksize=6)), "--details" in sys.argv)


if __name__ == "__main__":
    main()
