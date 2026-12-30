"""المعنى بنموذج لغوي مفتوح يعمل على الخادم نفسه: multilingual-e5-base (رخصة MIT)، بلا إنترنت ولا مفتاح ولا رسوم.

النموذج يحول السؤال والمادة إلى أرقام تتقارب بتقارب المعنى، فيلتقي «راعي الشقة» و«المؤجر» بلا كلمة مشتركة. لا يكتب جواباً ولا يولد نصاً.
ملفاته تُنزل مرة واحدة بـ scripts/get_model.py، وأرقام المواد تُحسب مرة بـ scripts/build_meaning_index.py.
إن غاب أحدهما عمل البحث بالقاموس والكلمات وحدهما (app/understand.py).
"""
from __future__ import annotations

import hashlib
import logging
import threading
from functools import lru_cache
from pathlib import Path

from .config import settings
from .question_bank import OTHER_SUBJECTS, examples

log = logging.getLogger(__name__)
REPO = "intfloat/multilingual-e5-base"
REVISION = "d128750597153bb5987e10b1c3493a34e5a4502a"
FILES = {  # الاسم المحلي: (المسار في المستودع، البصمة)
    "model.onnx": ("onnx/model_qint8_avx512_vnni.onnx", "2523551878658b305550d8759443822dbfda9ed9c8012ef2c354ba2c5b9de503"),
    "tokenizer.json": ("tokenizer.json", "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626"),
}
MAX_TOKENS = 128
PAD, END = 1, 2


def model_dir() -> Path:
    return Path(settings.meaning_model_dir)


def vectors_path() -> Path:
    return Path(settings.storage_dir) / "article_vectors.npz"


def key(title: str, text: str) -> str:
    return hashlib.sha1(_passage(title, text).encode(), usedforsecurity=False).hexdigest()


def _passage(title: str, text: str) -> str:
    return f"passage: {title}: {text[:450]}"


class Model:
    def __init__(self, folder: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.session = ort.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def embed(self, texts: list[str], batch: int = 32):
        import numpy as np
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        out = [None] * len(texts)
        for start in range(0, len(order), batch):
            ids = order[start:start + batch]
            coded = [e.ids if len(e.ids) <= MAX_TOKENS else e.ids[:MAX_TOKENS - 1] + [END] for e in self.tokenizer.encode_batch([texts[i] for i in ids])]
            width = max(map(len, coded))
            tokens = np.array([c + [PAD] * (width - len(c)) for c in coded], dtype=np.int64)
            mask = (tokens != PAD).astype(np.int64)
            feed = {"input_ids": tokens, "attention_mask": mask, "token_type_ids": np.zeros_like(tokens)}
            hidden = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
            vectors = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
            for i, v in zip(ids, vectors):
                out[i] = v
        return np.array(out, dtype=np.float32)


_lock = threading.Lock()
_model: Model | None = None
_failed = False


def model() -> Model | None:
    """النموذج إن كانت ملفاته موجودة. لا يُنزل شيئاً بنفسه أبداً."""
    global _model, _failed
    if _model is None and not _failed:
        with _lock:
            if _model is None and not _failed:
                try:
                    if not all((model_dir() / name).exists() for name in FILES):
                        raise FileNotFoundError(f"لا ملفات للنموذج في {model_dir()}")
                    _model = Model(model_dir())
                except Exception as e:  # نقص الملفات أو المكتبتين لا يوقف البحث
                    _failed = True
                    log.warning("البحث يعمل بالقاموس والكلمات بلا نموذج المعنى: %s", e)
    return _model


def build(articles: list[tuple[str, str]], progress=lambda done, total: None) -> int:
    """يحسب أرقام المواد التي لم تُحسب ويحفظها. يعيد عدد ما حُسب."""
    import numpy as np
    m = model()
    if m is None:
        raise RuntimeError("نزّل النموذج أولاً: python scripts/get_model.py")
    have = _stored()
    wanted = {key(t, x): _passage(t, x) for t, x in articles}
    missing = [k for k in wanted if k not in have]
    for start in range(0, len(missing), 1024):
        part = missing[start:start + 1024]
        have.update(zip(part, m.embed([wanted[k] for k in part]).astype(np.float16)))
        progress(min(start + 1024, len(missing)), len(missing))
    keys = [k for k in wanted if k in have]
    path = vectors_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("article_vectors.tmp.npz")
    np.savez(temp, keys=np.array(keys), vectors=np.array([have[k] for k in keys], dtype=np.float16), revision=np.array(REVISION))
    temp.replace(path)
    return len(missing)


def _stored() -> dict:
    import numpy as np
    if not vectors_path().exists():
        return {}
    with np.load(vectors_path()) as z:
        return dict(zip(z["keys"].tolist(), z["vectors"])) if str(z["revision"]) == REVISION else {}


@lru_cache(maxsize=1)
def _situations():
    m = model()
    said = examples()
    return [laws for laws, _ in said], m.embed([f"query: {s}" for _, s in said]), m.embed([f"query: {s}" for s in OTHER_SUBJECTS])


@lru_cache(maxsize=512)
def _question(text: str):
    return model().embed([f"query: {text}"])[0]


def other_subject(text: str) -> float:
    """كم هو أقرب إلى كلام لا شأن له بالأنظمة منه إلى موقف قانوني. موجب: ليس سؤالاً قانونياً."""
    if model() is None:
        return 0.0
    v = _question(text)
    _, legal, other = _situations()
    return float((other @ v).max() - (legal @ v).max())


class Library:
    """أرقام مواد المكتبة الحالية."""

    def __init__(self, articles: list[tuple[int, str, str]]):
        self.ready = False
        if model() is None:  # قبل استيراد numpy: المكتبات الاختيارية قد لا تكون مثبتة
            return
        import numpy as np
        have = _stored()
        found = [(i, title, have[k]) for i, title, text in articles if (k := key(title, text)) in have]
        self.ready = bool(found) and len(found) >= 0.5 * len(articles)
        if self.ready:
            self.ids = [i for i, _, _ in found]
            self.vectors = np.array([v for _, _, v in found], dtype=np.float32)
            self.titles = sorted({t for _, t, _ in found})
            number = {t: n for n, t in enumerate(self.titles)}
            law = np.array([number[t] for _, t, _ in found])
            self.order = np.argsort(law, kind="stable")
            self.starts = np.searchsorted(law[self.order], np.arange(len(self.titles) + 1))
            self.of_situation = [[number[t] for t in laws if t in number] for laws in _situations()[0]]

    def ask(self, text: str) -> tuple[dict[str, float], dict[int, float]]:
        """(دلالة السؤال على كل نظام، قربه من كل مادة 0 إلى 1)."""
        if not self.ready:
            return {}, {}
        import numpy as np
        v = _question(text)
        near = self.vectors @ v
        in_law = near[self.order]
        by_articles = np.array([np.sort(in_law[a:b])[-3:].mean() for a, b in zip(self.starts, self.starts[1:])])
        by_situation = np.zeros(len(self.titles), dtype=np.float32)
        for laws, s in zip(self.of_situation, _situations()[1] @ v):
            for n in laws:
                by_situation[n] = max(by_situation[n], s)
        known = by_situation > 0
        by_situation[~known] = by_situation[known].mean() if known.any() else 0
        spread = lambda x: (x - x.mean()) / (x.std() or 1)
        total = np.maximum(spread(by_situation), 0) + spread(by_articles)
        middle, top = np.median(near), near.max()
        close = np.clip((near - middle) / ((top - middle) or 1), 0, 1)
        return {self.titles[n]: float(total[n]) for n in np.argsort(-total)[:8]}, {i: float(c) for i, c in zip(self.ids, close) if c > 0.5}
