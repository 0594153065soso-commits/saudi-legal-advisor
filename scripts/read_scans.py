#!/usr/bin/env python
"""يقرأ ملف PDF رسمياً مصوراً (أو خطه تالف) بأدوات مجانية على الجهاز نفسه، ويحفظ قراءته في app/readings بعد مقارنتها.

    python scripts/read_scans.py read FILE.pdf --work DIR [--pages 14-23]     # بطيء، يُستأنف إن انقطع
    python scripts/read_scans.py text --work DIR                              # يعرض النص بعد المقارنة وما لم يتأكد منه
    python scripts/read_scans.py save FILE.pdf --work DIR --url URL --title T --sector labor --type exec_reg --note N [--from "نص أول سطر"]

القراء ثلاثة مستقلون: tesseract، وقارئ أسطر عربي (PP-OCRv5 بصيغة onnx)، ونموذج رؤية عربي (Nuqta) يشغله llama.cpp محلياً. نص الوثيقة من
الثالث لأنه أدقها في الكلمات والأرقام، ولا تُعتمد منه كلمة إلا إن أيدها قارئ آخر. لا يُثبت شيء من هذا على جهاز المستخدم: التطبيق
يقرأ القراءات المحفوظة فقط. طريقة التجهيز والنتائج في docs/24-scanned-documents.md.
"""
import argparse
import base64
import csv
import glob
import hashlib
import io
import json
import os
import pickle
import re
import subprocess
import sys
import unicodedata
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import arabic, pdf_articles, pdf_layout, readings  # noqa: E402

DPI = 300
RISK = "[!]"      # رقم أو نفي لم يتأكد: تُحجب مادته
ABSENT = "[-]"    # كلمة لم يرها غير النموذج: تُحذف
START = "\ue000"  # بداية عنوان مادة وجده النموذج في وسط سطره
SERVER = os.environ.get("OCR_SERVER", "http://127.0.0.1:8099")
PROMPT = "Transcribe the Arabic text in this image without any diacritics."
NEGATIONS = {"لا", "لم", "لن", "ليس", "ليست", "غير", "دون", "الا", "عدا", "سوي", "ولا", "ولم", "فلا"}
# كلمة عدد: «سبع» و«تسع» و«سنة» و«ستة» تفصل بينها نقاط، والخطأ فيها يغير الحكم كخطأ الرقم
_COUNT = re.compile(r"[وبلف]?(ال)?((واحد|ثلاث|اربع|خمس|ست|سبع|ثمان|تسع|عشر)(ه|ي|يه|ون|ين|مائه|مئه)?|ا?ثن(ان|ين|تان|تين|تا)|(مائ|مئ)(ه|تا|تي|تان|تين)|الف|الفي|الفا|الاف|نصف|ربع|ثلث|ثلثي|ثلثا|سنه)")
_MARKS = re.compile("[\u064b-\u065f\u0670]")


# ---------- مفاتيح المقارنة ----------

def key(word: str) -> str:
    w = unicodedata.normalize("NFKC", word.replace(START, "")).translate(arabic.ARABIC_DIGITS)
    w = re.sub("[\u064b-\u065f\u0670ـ\u200e\u200f\u202a-\u202e]", "", w)
    w = re.sub("[أإآ]", "ا", w).replace("ى", "ي").replace("ة", "ه")
    k = re.sub(r"[^\w/]", "", w).strip("/")
    if "/" in k and re.fullmatch(r"[\d/]+ه?", k):          # التاريخ واحد وإن عُكس ترتيبه
        p = k.rstrip("ه").split("/")
        return "/".join(x.lstrip("0") for x in (p[::-1] if len(p) == 3 and len(p[0]) == 4 else p))
    return re.sub(r"(?<=\d)ه$", "", k)


def _join_dates(s: str) -> str:
    return re.sub(r"(\d)\s*/\s*(?=\d)", r"\1/", s.translate(arabic.ARABIC_DIGITS))


def words(s: str) -> list[str]:
    return [w for w in re.sub(r"([،؛:.()])", r" \1 ", _join_dates(s)).split() if key(w)]


def _has_digit(k: str) -> bool:
    return bool(re.search(r"\d", k))


def _sensitive(k: str) -> bool:
    return k in NEGATIONS or bool(_COUNT.fullmatch(k))


def _ops(a, b):
    from rapidfuzz.distance import Levenshtein
    return Levenshtein.opcodes(a, b)


def _distance(a: str, b: str) -> int:
    from rapidfuzz.distance import Levenshtein
    return Levenshtein.distance(a, b)


def align(a: list[str], b: list[str]) -> dict[int, int]:
    return {x.src_start + d: x.dest_start + d for x in _ops(a, b) if x.tag == "equal" for d in range(x.src_end - x.src_start)}


# ---------- القراء ----------

def _tesseract(page: str) -> None:
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    data = ["--tessdata-dir", os.environ["OCR_TESSDATA"]] if os.environ.get("OCR_TESSDATA") else []
    subprocess.run(["tesseract", page + ".png", page, *data, "-l", "ara", "--psm", "4", "-c", "tessedit_create_tsv=1"],
                   check=True, capture_output=True, env=env)


def _tesseract_lines(page: str) -> list[dict]:
    lines: dict = {}
    with open(page + ".tsv", encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            k = tuple(int(r[x]) for x in ("block_num", "par_num", "line_num"))
            box = [int(r[x]) for x in ("left", "top", "width", "height")]
            if r["level"] == "4":
                lines[k] = {"box": box, "words": [], "boxes": []}
            elif r["level"] == "5" and r["text"].strip():
                lines[k]["words"].append(r["text"])
                lines[k]["boxes"].append(box)
    return [v for v in lines.values() if v["words"]]


class LineReader:
    """قارئ الأسطر PP-OCRv5 العربي بصيغة onnx."""

    def __init__(self, model: str, config: str):
        import onnxruntime
        import yaml
        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads = 2
        self.session = onnxruntime.InferenceSession(model, o)
        names = yaml.safe_load(Path(config).read_text(encoding="utf-8"))["PostProcess"]["character_dict"]
        self.chars = [""] + [str(c) for c in names] + [" "]

    def __call__(self, im) -> str:
        import numpy as np
        from PIL import Image
        w = max(16, round(im.width * 48 / im.height))
        a = np.asarray(im.convert("RGB").resize((w, 48), Image.BILINEAR), np.float32)[:, :, ::-1]
        x = ((a / 255 - .5) / .5).transpose(2, 0, 1)[None].astype(np.float32)
        best = self.session.run(None, {self.session.get_inputs()[0].name: x})[0][0].argmax(1)
        s = "".join(self.chars[c] for i, c in enumerate(best) if c and (i == 0 or c != best[i - 1]))
        # يكتب السطر كما تراه العين من اليسار، والأرقام داخله سليمة الترتيب
        s = s[::-1].translate(str.maketrans("()[]«»", ")(][»«"))
        return re.sub(r"[0-9A-Za-z٠-٩][0-9A-Za-z٠-٩./:-]*[0-9A-Za-z٠-٩]", lambda m: m[0][::-1], s)


def _missed_lines(image, lines: list[dict], reader) -> list[dict]:
    """أسطر فيها حبر لم يرها tesseract: لولاها لظُن كلام النموذج فيها زيادة من عنده فحُذف."""
    import numpy as np
    if len(lines) < 4:
        return []
    ink = np.asarray(image) < 140
    h = sorted(ln["box"][3] for ln in lines)[len(lines) // 2]
    for ln in lines:
        x, y, w, k = ln["box"]
        # صندوق ابتلع سطرين: تُستر كلماته المقروءة وحدها
        boxes = [(b, 12) for b in ln["boxes"] if b[3] <= 1.8 * h] if k > 1.8 * h else [((x, y, w, k), 6)]
        for (a, b, c, d), m in boxes:
            ink[max(0, b - m):b + d + m, max(0, a - 20):a + c + 20] = False
    height, width = ink.shape
    ink[:, :int(width * .04)] = False
    ink[:, int(width * .96):] = False
    run = int(3.5 * h)                                      # خطوط الإطار الرأسية الطويلة ليست كلاماً
    total = np.cumsum(np.vstack([np.zeros((1, width), np.int32), ink]), 0)
    ruled = (total[run:] - total[:-run]) >= .97 * run
    clean = ink.copy()
    for k in range(0, run, max(1, h // 3)):
        clean[k:k + ruled.shape[0]] &= ~ruled
    rows, out, y = clean.sum(1) > 3, [], 0
    while y < height:
        if not rows[y]:
            y += 1
            continue
        last = e = y
        while e < height and e - last < 4:
            last = e if rows[e] else last
            e += 1
        if .35 * h <= last - y <= 2.6 * h:
            cols = np.flatnonzero(clean[y:last + 1].any(0))
            x0, x1 = int(cols[0]), int(cols[-1])
            if x1 - x0 >= 2.5 * h and .03 < clean[y:last + 1, x0:x1 + 1].mean() < .45:
                q = max(4, h // 8)
                text = reader(image.crop((max(0, x0 - q), max(0, y - q), x1 + q, last + q)))
                if len(re.findall("[\u0621-\u064a]", text)) >= 6:
                    out.append({"box": [x0, y, x1 - x0 + 1, last - y + 1], "first": text, "second": ""})
        y = last + 1
    return out


def ask_model(image) -> str:
    b = io.BytesIO()
    image.save(b, "PNG")
    body = {"temperature": 0, "max_tokens": 1800, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()}},
        {"type": "text", "text": PROMPT}]}]}
    req = urllib.request.Request(SERVER + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # الخادم على الجهاز نفسه، ولا تخرج الصورة منه
    with opener.open(req, timeout=900) as r:
        text = json.load(r)["choices"][0]["message"]["content"]
    return re.sub(r"<think>.*?</think>\s*", "", text, flags=re.S)


def _strips(image, n: int = 3, pixels: float = 2.4e6) -> list:
    """يقسم الصفحة عند الفراغات: صورة أصغر تُقرأ أسرع وأدق."""
    import numpy as np
    from PIL import Image
    k = (pixels / (image.width * image.height)) ** .5
    im = image.resize((round(image.width * k), round(image.height * k)), Image.LANCZOS)
    ink, H, cuts = (np.asarray(im) < 140).sum(1), im.height, [0]
    for j in range(1, n):
        c = round(H * j / n)
        span = range(max(cuts[-1] + 80, c - H // 12), min(H - 60, c + H // 12))
        low = min(ink[y] for y in span)
        cuts.append(min((y for y in span if ink[y] <= low + 1), key=lambda y: abs(y - c)))
    out = []
    for y0, y1 in zip(cuts, cuts[1:] + [H]):
        rows = np.flatnonzero(ink[y0:y1] > 2)
        if len(rows) > 8:
            out.append(im.crop((0, max(0, y0 + int(rows[0]) - 8), im.width, min(H, y0 + int(rows[-1]) + 8))))
    return out


def _write(path: str, text: str) -> None:
    Path(path + ".tmp").write_text(text, encoding="utf-8")
    os.replace(path + ".tmp", path)


def _load(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_page(pdf_page, page: str, reader) -> None:
    """يقرأ صفحة بالقراء الثلاثة. كل ناتج يُحفظ وحده فلا يُعاد."""
    from PIL import Image
    if not os.path.exists(page + ".png"):
        pdf_page.render(scale=DPI / 72, grayscale=True).to_pil().save(page + ".png")
    image = Image.open(page + ".png").convert("L")
    if not os.path.exists(page + ".tsv"):
        _tesseract(page)
    if not os.path.exists(page + ".lines"):
        lines = _tesseract_lines(page)
        for ln in lines:
            x, y, w, h = ln["box"]
            m = max(4, h // 8)
            ln["first"], ln["second"] = " ".join(ln["words"]), reader(image.crop((max(0, x - m), max(0, y - m), x + w + m, y + h + m)))
        for extra in _missed_lines(image, lines, reader):
            at = next((i for i, ln in enumerate(lines) if ln["box"][1] > extra["box"][1] + extra["box"][3] // 2), len(lines))
            lines.insert(at, extra)
        _write(page + ".lines", json.dumps([{k: ln[k] for k in ("box", "first", "second")} for ln in lines], ensure_ascii=False))
    if not os.path.exists(page + ".model"):
        _write(page + ".model", "\f".join(ask_model(s) for s in _strips(image)))


def recheck_page(page: str, lexicon: Counter) -> int:
    """يعيد قراءة كل سطر فيه كلمة لم تتأكد، مقصوصاً وحده."""
    from PIL import Image
    if os.path.exists(page + ".again"):
        return 0
    image, out = Image.open(page + ".png").convert("L"), []
    for box, tokens in page_lines(page, lexicon)[0]:
        if any(v in ("risk", "doubt") for _, v in tokens):
            x, y, w, h = box
            m = max(8, h // 4)
            out.append({"box": box, "text": ask_model(image.crop((max(0, x - m), max(0, y - m), x + w + m, y + h + m)))})
    _write(page + ".again", json.dumps(out, ensure_ascii=False))
    return len(out)


# ---------- المقارنة ----------

def judge(model: list[str], readers: list[list[str]], lexicon: Counter) -> list[tuple[str, str]]:
    """الحكم على كل كلمة قرأها النموذج:
    ok أيدها قارئ، fix اتفق القارئان على غيرها وهو أشيع، lex غيرها عندهما ليس كلمة، doubt/risk لم تتأكد، absent لا أثر لها."""
    keys, maps, glued = [key(w) for w in model], [], set()
    for raw in readers:
        r, m = [key(w) for w in raw], {}
        for x in _ops(keys, r):
            if x.tag == "equal" or (x.tag == "replace" and x.src_end - x.src_start == x.dest_end - x.dest_start):
                for d in range(x.src_end - x.src_start):
                    m[x.src_start + d] = (r[x.dest_start + d], raw[x.dest_start + d])
        maps.append(m)
        one, two = set(r), {a + b for a, b in zip(r, r[1:])}
        for i, k in enumerate(keys):                        # «مالم» عند قارئ و«ما لم» عند آخر: الكلام نفسه
            if len(k) > 2 and not _has_digit(k) and k in two and k not in one:
                glued.add(i)
            if i + 1 < len(keys) and len(k + keys[i + 1]) > 3 and not _has_digit(k + keys[i + 1]) and k + keys[i + 1] in one:
                glued |= {i, i + 1}
    out = []
    for i, (k, w) in enumerate(zip(keys, model)):
        seen = [m[i] for m in maps if i in m]
        others, raw = [a for a, _ in seen], dict(seen)
        if k in others or i in glued:
            out.append((w, "ok"))
        elif not others:
            out.append((w, "absent"))
        elif (k == "في" and all(len(x) <= 2 for x in others)) or (k == "اولا" and all(x in ("الا", "ولا", "لا") for x in others)):
            out.append((w, "lex"))                          # غلطتان معروفتان عند القارئين
        elif _has_digit(k):
            out.append((w, "risk"))
        else:
            real = [x for x in others if x and not _has_digit(x)]
            agreed = next((x for x in real if real.count(x) > 1), None)
            near = [x for x in real if lexicon[x] >= 3 and _distance(x, k) <= 2]
            if agreed and lexicon[agreed] >= max(3, lexicon[k]):
                out.append((raw[agreed], "risk" if _sensitive(agreed) or _sensitive(k) else "fix"))
            elif lexicon[k] >= 3 and not any(lexicon[x] >= 3 for x in real):
                out.append((w, "risk" if _sensitive(k) else "lex"))
            elif lexicon[k] < 1 and near and not _sensitive(near[0]) and not _sensitive(k):
                out.append((raw[near[0]], "fix"))
            else:
                out.append((w, "risk" if _sensitive(k) or any(_sensitive(x) for x in real) else "doubt"))
    return out


_ONES = "واحد اثنان ثلاث اربع خمس ست سبع ثمان تسع عشر".split()
_TENS = {20: "عشر", 30: "ثلاث", 40: "اربع", 50: "خمس", 60: "ست", 70: "سبع", 80: "ثمان", 90: "تسع"}


def spelled_out(n: int, near: list[str]) -> bool:
    """هل كُتب الرقم بالحروف بجواره؟ «(300) ثلاثمائة»"""
    if 3 <= n <= 10:
        rx = _ONES[n - 1] + "(ه|يه|ي)?"
    elif n in _TENS:
        rx = _TENS[n] + "(ون|ين)"
    elif n in (100, 200, 1000):
        rx = {100: "مائه|مئه", 200: "(مائت|مئت)(ا|ان|ي|ين)", 1000: "الف"}[n]
    elif n % 100 == 0 and 300 <= n <= 900:
        rx = _ONES[n // 100 - 1] + "(مائه|مئه)"
    else:
        return False
    return any(re.fullmatch(rx, w) for w in near)


_HEADING = re.compile(r"(?<!\S)ال?ماد\w{0,3}\s+(" + arabic._ORDINAL + r")\s*:")
_NUMBERED = re.compile(r"(?<!\S)مادة\s*\(\s*(\d+)\s*\)")    # بلا «ال»: عنوان، أما الإحالة فتُكتب «المادة (3)»
_STOP = re.compile(r"(?<=[ء-ي)])[ \t]*0(?:\[!\])?(?=\s|\.|$)")   # نقطة آخر الجملة في الطباعة القديمة تُقرأ صفراً
_ITEM = re.compile(r"(\d{1,2}|[أ-ي]|هـ)[.)-]")
_RANK = {v: i for i, v in enumerate(("ok", "fix", "lex", "doubt", "risk", "absent"))}


def page_lines(page: str, lexicon: Counter) -> tuple[list, tuple[int, int]]:
    """[(صندوق السطر، [(كلمة، حكمها)])] ومقاس الصورة. النموذج لا يحفظ الأسطر، فمواضعها من القارئ الأول."""
    from PIL import Image
    text = _MARKS.sub("", Path(page + ".model").read_text(encoding="utf-8"))
    text = re.sub(r"([ء-ي]{2}\.)\d{1,3}(?=\s|$)", r"\1", text)      # رقم الحاشية ملتصق بآخر الجملة
    text = _HEADING.sub(lambda m: f" {START}المادة {m[1]}: ", _join_dates(text.replace("\f", "\n")))
    tokens = _STOP.sub(".", _NUMBERED.sub(lambda m: f" {START}مادة ({m[1]}) ", text)).split()
    model, owner = [], []
    for i, tok in enumerate(tokens):
        for w in words(tok):
            model.append(w)
            owner.append(i)
    lines = _load(page + ".lines")
    first, first_line = [], []
    for n, ln in enumerate(lines):
        for w in words(ln["first"]):
            first.append(w)
            first_line.append(n)
    second = [w for ln in lines for w in words(ln["second"])]
    verdicts = judge(model, [first, second], lexicon)

    found = align([key(w) for w in model], [key(w) for w in first])
    at: list = [None] * len(model)
    for i, j in found.items():
        at[i] = first_line[j]
    for i in range(len(model)):
        if at[i] is None:
            at[i] = at[i - 1] if i else None
    parts: dict[int, list[int]] = {}
    for i, o in enumerate(owner):
        parts.setdefault(o, []).append(i)
    for o, tok in enumerate(tokens):    # كلمة لم يرها القارئ الأول بين سطرين تبدأ الثاني إن كانت علامة بند، أو سبقتها نهاية جملة
        mine = parts.get(o)
        if not mine or not mine[0] or any(i in found for i in mine) or mine[0] - 1 not in found and at[mine[0]] is None:
            continue
        end = next((i for i in range(mine[0], len(model)) if i in found), len(model))
        after = at[end] if end < len(model) else at[-1]
        ended = bool(re.search("[.:؛،)]$", tokens[o - 1]))
        if (_ITEM.fullmatch(tok) and (ended or after != at[mine[0] - 1])) or (ended and after != at[mine[0] - 1] and end - mine[0] <= 3):
            at[mine[0]:end] = [None] * (end - mine[0])
    # كلمة اتفق عليها القارئان في سطرها ولا مقابل لها عند النموذج في موضعها: نقص في قراءته
    second_by_line = [{key(w) for w in words(ln["second"])} for ln in lines]
    model_keys, first_keys, missing = [key(w) for w in model], [key(w) for w in first], Counter()
    for x in _ops(first_keys, model_keys):
        for j in range(x.src_start, x.src_end) if x.tag == "delete" else ():
            k = first_keys[j]
            around = model_keys[max(0, x.dest_start - 3):x.dest_start + 3]
            if len(k) > 2 and k in second_by_line[first_line[j]] and lexicon[k] >= 3 and not any(k in q or _distance(k, q) <= 1 for q in around):
                missing[first_line[j]] += 1
    following = None
    for i in range(len(model) - 1, -1, -1):
        if at[i] is None:
            at[i] = following if following is not None else (at[i - 1] if i else 0) or 0
        following = at[i]

    judged, line_of = [], []
    for o, tok in enumerate(tokens):
        verdict, base = "ok", tok
        for i in parts.get(o, []):
            w, v = verdicts[i]
            if v == "fix":
                base = base.replace(model[i], w, 1)
            verdict = v if _RANK[v] > _RANK[verdict] else verdict
        judged.append((base, verdict))
        line_of.append(at[parts[o][0]] if o in parts else line_of[-1] if o else at[0] if at else 0)
    for o, tok in enumerate(tokens[:-1]):                   # شرطة البند مع ما بعدها
        if o not in parts and tok in "-–•" and re.search("[.:؛،]$", tokens[o - 1] if o else ""):
            line_of[o] = line_of[o + 1]

    if os.path.exists(page + ".again"):
        _apply_recheck(_load(page + ".again"), lines, tokens, judged, line_of, {key(w) for w in first + second}, lexicon)
    _keep_likely_words(judged, line_of, lexicon)
    for o, (w, v) in enumerate(judged):
        if v != "risk":
            continue
        if _ITEM.fullmatch(w) and w[0].isdigit():           # رقم بند يلي ما قبله
            n = int(re.match(r"\d+", w)[0])
            before = [int(re.match(r"\d+", t)[0]) for t in tokens[:o] if _ITEM.fullmatch(t) and t[0].isdigit()]
            if n == 1 or (before and before[-1] == n - 1):
                judged[o] = (w, "ok")
        elif (m := re.fullmatch(r"\(?(\d+)\)?[.،]?", w)) and spelled_out(int(m[1]), [key(x) for x in tokens[max(0, o - 3):o] + tokens[o + 1:o + 4]]):
            judged[o] = (w, "ok")
    for n in missing:
        last = max((o for o in range(len(tokens)) if line_of[o] == n), default=None)
        if last is not None:
            judged[last] = (judged[last][0] + " …", "risk")
        else:                                               # السطر كله غائب
            before = max((o for o in range(len(tokens)) if line_of[o] < n), default=0)
            judged[before] = (judged[before][0] + " …", "risk")
    if os.path.exists(page + ".seen"):                      # أسطر قورنت بصورتها بالعين: نصها يحل محل القراءة كله
        for item in _load(page + ".seen"):
            mine = [o for o in range(len(tokens)) if lines[line_of[o]]["box"] == item["box"]]
            for o in mine:
                judged[o] = ("", "ok")
            judged[mine[0]] = (item["text"], "ok")
    grouped: dict[int, list] = {}
    for o, n in enumerate(line_of):
        grouped.setdefault(n, []).append(judged[o])
    out = [(lines[n]["box"] if lines else [0, 0, 1, 1], [t for t in toks if t[0]]) for n, toks in grouped.items()]
    with Image.open(page + ".png") as im:
        return out, im.size


def _keep_likely_words(judged: list, line_of: list[int], lexicon: Counter) -> None:
    """ليس كل ما انفرد به النموذج زيادة: علامة البند في أول السطر، والكلمة أو الكلمتان في طرفه، كثيراً ما تفوت القارئين.
    تبقى معلَّمة ليُنظر فيها، أما السلاسل الطويلة وأرقام الصفحات فتُحذف."""
    last = 0
    for o, (w, v) in enumerate(judged):                     # رقم بين قوسين لا يُحذف: يُقبل إن تلا ما قبله، ويُحجب غيره
        if m := re.fullmatch(r"[وبلف]?\((\d{1,2})\)[.،:؛]?", w):
            if v == "absent":
                judged[o] = (w, "ok" if int(m[1]) == last + 1 else "risk")
            last = int(m[1])
    o = 0
    while o < len(judged):
        end = o
        while end < len(judged) and judged[end][1] == "absent":
            end += 1
        if end == o:
            o += 1
            continue
        starts = o == 0 or line_of[o - 1] != line_of[o]
        sure = sum(1 for q in range(len(judged)) if line_of[q] == line_of[o] and judged[q][1] != "absent")
        if starts and sure and _ITEM.fullmatch(judged[o][0]):
            w = judged[o][0]
            before = [int(re.match(r"\d+", x)[0]) for x, _ in judged[:o] if _ITEM.fullmatch(x) and x[0].isdigit()]
            judged[o] = (w, "ok" if not w[0].isdigit() or w.startswith("1.") or before and before[-1] == int(re.match(r"\d+", w)[0]) - 1 else "doubt")
        elif end - o <= 3 and sure >= 3 and all(lexicon[key(judged[q][0])] >= 3 and not _has_digit(key(judged[q][0])) for q in range(o, end)):
            for q in range(o, end):
                judged[q] = (judged[q][0], "risk" if _sensitive(key(judged[q][0])) else "doubt")
        o = end


def _apply_recheck(again: list[dict], lines, tokens, judged, line_of, seen: set[str], lexicon: Counter) -> None:
    for item in again:
        mine = [o for o in range(len(tokens)) if lines[line_of[o]]["box"] == item["box"] and words(tokens[o])]
        new = words(item["text"])
        a, b = [key("".join(words(judged[o][0]))) for o in mine], [key(w) for w in new]
        for x in _ops(a, b):
            if x.tag not in ("equal", "replace") or x.src_end - x.src_start != x.dest_end - x.dest_start:
                continue
            for d in range(x.src_end - x.src_start):
                o, n = mine[x.src_start + d], b[x.dest_start + d]
                w, v = judged[o]
                k = key(w)
                if v not in ("risk", "doubt"):
                    continue
                if x.tag == "equal":
                    judged[o] = (w, "ok")
                elif _COUNT.fullmatch(n) and n in seen and lexicon[k] < 3 and _distance(n, k) <= 1:
                    judged[o] = (new[x.dest_start + d] + (re.search("[)،.]*$", w)[0]), "fix")   # «مانة» ثم «مائة»، ورآها قارئ آخر
                elif not _has_digit(n + k) and not _sensitive(n) and not _sensitive(k) and lexicon[n] >= 3 and (n in seen or lexicon[k] < 1):
                    judged[o] = (new[x.dest_start + d] + (re.search("[.،؛:]*$", w)[0]), "fix")


# ---------- نص الوثيقة ----------

_FOOTER = re.compile(r"ص\.ب|هاتف\s*:|فاكس\s*:|www\.|P\.O|\.gov\.sa|Kingdom of|Classification")
_ORDINALS = {arabic._ordinal_to_int(n): n for n in pdf_articles._NAMES}


def fix_headings(text: str) -> str:
    """عنوان مادة أخطأ القارئ في حرف منه يُصحح إلى العدد المنتظر بعد المادة السابقة، ولا يُخترع عنوان لم يُقرأ."""
    out, last = [], 0
    for line in text.split("\n"):
        if (m := re.match(r"\W{0,3}(?:ال)?ماد\w{0,3}\s+([^:؛.\n]{3,40})\s*(?:[:؛.]|$)\s*(.*)", line)) and len(m[1].split()) <= 4:
            n, expected = arabic._ordinal_to_int(re.sub(r"\[.\]", "", m[1]).strip()), _ORDINALS.get(last + 1)
            if n == 1 and last >= 3:                        # انتهى فهرس المحتويات وبدأ النص
                last, expected = 0, _ORDINALS[1]
            if expected and n != last + 1 and (n is None or n <= last) and _distance(key(m[1]), key(expected)) <= 2:
                n = last + 1
            if n in _ORDINALS and last < n <= last + 3:
                line, last = f"المادة {_ORDINALS[n]}:" + (f"\n{m[2]}" if m[2] else ""), n
        elif (m := re.match(r"\W{0,3}(?:ال)?ماد\w{0,3}\s*\(\s*(\d+)\s*\)(?:\[.\])?\s*[:؛.]?\s*(.*)", line)) and int(m[1]) == last + 1:
            last += 1
            line = f"المادة ({last}):" + (f"\n{m[2]}" if m[2] else "")
        out.append(line)
    return "\n".join(out)


def document_text(pages: list[str], lexicon: Counter) -> str:
    from rapidfuzz import fuzz
    read = [page_lines(p, lexicon) for p in pages]

    def bare(tokens) -> str:
        return re.sub(r"\d", "", " ".join(key(w) for w, _ in tokens)).strip()
    edges = [[bare(t) for _, t in lines[:4] + lines[-4:]] for lines, _ in read]

    often = max(3, .4 * len(read))
    header = {w for w, n in Counter(w for page in edges for w in {x for e in page for x in e.split()}).items() if n >= often and len(w) > 3}

    def repeated(k: str) -> bool:
        if len(read) <= 3:
            return False
        return sum(any(fuzz.ratio(k, e) >= 80 for e in page) for page in edges) >= often or set(k.split()) <= header
    out, scale = [], 72 / DPI
    for lines, (_, height) in read:
        fragments = []
        for n, ((x, y, w, h), tokens) in enumerate(lines):
            if n < 4:                                       # خانات الورق الرسمي حين تلتصق بأول السطر
                while tokens and any(key(w) in ("التاريخ", "المرفقات", "الرقم") for w, _ in tokens[:3]) and (key(tokens[0][0]) in ("التاريخ", "المرفقات", "الرقم", "")):
                    tokens = tokens[1:]
                while tokens and n < 4 and tokens[0][0] == ":":
                    tokens = tokens[1:]
            k = bare(tokens)
            line = " ".join(a for a, _ in tokens)
            tail = bool(re.search("[.،؛]$", line)) and not _FOOTER.search(line) or k == "عشره"     # نهاية جملة، لا رأس صفحة
            tail = tail or bool(re.match(r"\W{0,3}(?:ال)?ماد[ةه]\s+(?:ال|\()", line)) and len(line.split()) <= 5     # عنوان مادة في أول الصفحة
            if (n < 4 or n >= len(lines) - 4) and (not k or repeated(k) and not tail or _FOOTER.search(line)):
                continue                                    # رأس الصفحة وذيلها
            flags = {"doubt": readings.DOUBT, "risk": RISK, "absent": ABSENT}
            while n >= len(lines) - 2 and tokens and tokens[-1][1] == "risk" and re.fullmatch(r"\d{1,3}", tokens[-1][0]):
                tokens = tokens[:-1]                        # رقم الصفحة
            fragments.append((x * scale, (x + w) * scale, (y + h) * scale, " ".join(a + flags.get(v, "") for a, v in tokens)))
        out += pdf_layout.lines_from_fragments(fragments, height * scale)
    text = re.sub(rf"\s*{START}", "\n", "\n".join(out))
    text = _STOP.sub(".", text).replace("..", ".")
    text = re.sub(r"(?<!\S)سنة(?:\[.\])?(?= (?:أشهر|أيام|آلاف))", "ستة", text)    # لا يقال «سنة أشهر»
    text = re.sub(r"(?<!\S)ستة(?= (?:سنة|شهر|يوم|أخرى|هجرية|ميلادية|مالية|كاملة|واحدة)\b)", "ستة" + RISK, text)     # «ستة أخرى» هي «سنة أخرى»
    text = re.sub(r"[ \t]*\S+" + re.escape(ABSENT), "", text)
    text = re.sub(r"(?m)^(المادة ال\w+)\n(عشرة?\s*:)", r"\1 \2", text)            # عنوان كُسر على سطرين
    return fix_headings(re.sub(r"\n\s+", "\n", text)).strip()


def _bad_dates(s: str) -> bool:
    years = [a or b for a, b in re.findall(r"(?<![\d/])\d{1,2}/\d{1,2}/(\d{1,4})|(?<![\d/])(\d{3,4})/\d{1,2}/\d{1,2}", s)]
    return any(not (1300 <= int(y) <= 1500 or 1900 <= int(y) <= 2100) for y in years) or bool(re.search(r"\d{1,4}/\d{1,2}/20\d\d ?ه|19\d\d/\d{1,2}/\d{1,2} ?ه", s))


def withhold(text: str) -> str:
    """المادة التي بقي فيها رقم أو نفي لم يتأكد يُكتب مكان نصها تنبيه، وما قبل المادة الأولى لا يبقى منه إلا سطوره المؤكدة."""
    marks = list(arabic._ARTICLE_RE.finditer(text))
    if not marks:
        return "\n".join(ln for ln in text.split("\n") if RISK not in ln)
    out = ["\n".join(ln for ln in text[:marks[0].start()].split("\n") if RISK not in ln and readings.DOUBT not in ln)]
    for m, end in zip(marks, [m.start() for m in marks[1:]] + [len(text)]):
        body = text[m.end():end].strip()
        out.append(f"{m[0].strip()}\n" + (readings.WITHHELD if RISK in m[0] + body or _bad_dates(body) else body))
    return "\n".join(x for x in out if x.strip()).strip() + "\n"


def lexicon_from_library(db: str, skip_title: str = "") -> Counter:
    """كلمات المواد المعتمدة وعددها. تُستثنى الوثيقة نفسها عند قياس الدقة على نص معروف."""
    import sqlite3
    out: Counter = Counter()
    with sqlite3.connect(db) as c:
        for (t, title) in c.execute("SELECT a.text, d.title FROM articles a JOIN documents d ON d.current_version_id=a.version_id WHERE d.is_demo=0"):
            if not skip_title or skip_title not in title:
                out.update(key(w) for w in words(t))
    return out


def _pages(work: Path) -> list[str]:
    return [p[:-6] for p in sorted(glob.glob(str(work / "*.model")))]


def _lexicon(work: Path, db: str | None) -> Counter:
    saved = work / "lexicon.pkl"                             # ملف كتبه هذا السكربت في مجلد العمل
    if db:
        saved.write_bytes(pickle.dumps(lexicon_from_library(db)))
    return pickle.loads(saved.read_bytes())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("read", "text", "save"):
        p = sub.add_parser(name)
        if name != "text":
            p.add_argument("pdf")
        p.add_argument("--work", required=True, type=Path)
        p.add_argument("--from", dest="start", default="", help="يبدأ النص من أول سطر يبدأ بهذا الكلام")
        p.add_argument("--until", default="", help="ينتهي النص قبل أول سطر يبدأ بهذا الكلام (جداول وملاحق بعد آخر مادة)")
    r, s = sub.choices["read"], sub.choices["save"]
    r.add_argument("--pages", default="1-9999")
    r.add_argument("--db", required=True, help="قاعدة المكتبة، تُؤخذ منها كلمات المقارنة")
    r.add_argument("--line-model", required=True, help="ملف onnx لقارئ الأسطر، وبجواره ملفه yml")
    for a in ("--url", "--title", "--sector", "--type", "--note"):
        s.add_argument(a, required=True)
    args = ap.parse_args()

    if args.cmd == "read":
        import pypdfium2
        args.work.mkdir(parents=True, exist_ok=True)
        lexicon = _lexicon(args.work, args.db)
        reader = LineReader(args.line_model, str(Path(args.line_model).with_suffix(".yml")))
        a, b = map(int, args.pages.split("-"))
        pdf = pypdfium2.PdfDocument(args.pdf)
        for n in range(a, min(b, len(pdf)) + 1):
            read_page(pdf[n - 1], str(args.work / f"{n:03d}"), reader)
            print(f"قُرئت الصفحة {n}", flush=True)
        with ThreadPoolExecutor(2) as ex:
            print("أسطر أعيدت قراءتها:", sum(ex.map(lambda p: recheck_page(p, lexicon), _pages(args.work))))
        return 0

    text = document_text(_pages(args.work), _lexicon(args.work, None))
    for wanted in (args.start, args.until):
        at = re.search("^" + re.escape(wanted), text, re.M)
        if not at:
            print("لا سطر يبدأ بهذا الكلام:", wanted)
            return 1
        if wanted:
            text = text[at.start():] if wanted == args.start else text[:at.start()]
    if args.cmd == "text":
        print(text)
        return 0
    text = withhold(text)
    ok, detail = readings.check(text)
    print(detail)
    if not ok:
        print("القراءة دون الحد المقبول، ولم تُحفظ.")
        return 1
    sha = hashlib.sha256(Path(args.pdf).read_bytes()).hexdigest()
    entry = {"title": args.title, "sector": args.sector, "doc_type": args.type, "url": args.url, "note": args.note, "text": text}
    (readings.DIR / f"{sha}.json").write_text(json.dumps(entry, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("حُفظت:", sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
