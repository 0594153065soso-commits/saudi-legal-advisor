"""أسئلة تراجعت (eval/regressions.json). هنا ما يقاس بلا المكتبة الحقيقية: أن السؤال ما زال يصل إلى نظامه. والرتبة يقيسها scripts/eval_regressions.py."""
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from app import article_guide, understand
from app.understand import Speller

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from eval_regressions import verdict  # noqa: E402

CASES = json.loads((ROOT / "eval/regressions.json").read_text(encoding="utf-8"))["questions"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["q"])
def test_regressed_question_still_reaches_its_law(case):
    assert set(case["articles"]) & set(understand.read(case["q"], Speller(Counter())).laws)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["q"])
def test_regressed_question_is_not_hidden_by_a_tailored_guide_line(case):
    """العلاج يكون بسبب عام لا بسطر كُتب للسؤال نفسه."""
    assert not article_guide.describes(case["q"])


def test_a_worse_rank_fails():
    assert [verdict(r, 3, 4) for r in (0, 5, 4, 3, 1)] == ["فشل", "فشل", "تراجع قائم", "عاد إلى رتبته", "عاد إلى رتبته"]
