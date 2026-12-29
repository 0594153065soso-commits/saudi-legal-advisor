"""فهم السؤال المكتوب بالعامية داخل التطبيق، بلا اتصال بأي خدمة: تصحيح الإملاء، ثم رد الكلمة إلى أصلها، ثم ربطها بالنظام الذي يحكمها.

المخرج يرشد البحث وحده: نص مصحح تُبحث به المكتبة، وأنظمة مرجحة بقوة دلالة الكلمات عليها. لا يُعرض منه شيء على أنه حكم.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from functools import lru_cache
from typing import NamedTuple

from . import arabic, article_guide, competence, question_bank, saudi_lexicon as lexicon

ENOUGH = 0.55      # مجموع دلالة الكلمات على نظام حتى يُرجَّح: كلمة صريحة أو كلمتان متوسطتان
NEAR_TOP = 0.65    # ما دون هذه النسبة من أقوى نظام يُهمل
MAX_LAWS = 5
MODEL_FROM, MODEL_SLOPE = 3.0, 0.15
OTHER_SUBJECT = 0.0       # السؤال أقرب إلى كلام غير نظامي منه إلى موقف قانوني
UNSURE = -0.036           # بينهما، فلا يُجاب إلا بلفظ نظامي أو كلمة من القاموس
WINDOW = 12        # كلمات المقطع الواحد عند قراءة وصف طويل
SIMILAR = 0.20     # قرب من موقف معروف دونه لا يُعتد به
KNOWN_WORD = 3     # كلمة وردت بهذا العدد في المكتبة صحيحة، فلا تُصحح
COMMON_WORD = 25   # كلمة شائعة في المكتبة تصلح تصحيحاً لكلمة غريبة


class Understanding(NamedTuple):
    text: str                      # السؤال بعد تصحيح الإملاء
    laws: dict[str, float]         # النظام وقوة الدلالة عليه (0 إلى 1)
    terms: dict[str, set[str]]     # ألفاظ الموضوع في كل نظام: ما ذكره السؤال نفسه
    wide: dict[str, set[str]]      # ألفاظ النظام كلها في القاموس إن عُرف من المعنى لا من كلمة
    corrections: dict[str, str]    # ما صُحح من الكلمات
    legal: bool                    # في السؤال لفظ نظامي أو دلالة على نظام
    outside: bool                  # سؤال عن نظام دولة أخرى أو عن غير الأنظمة، فلا سند له في المكتبة
    closeness: dict[int, float]    # قرب المواد من معنى السؤال (نموذج المعنى إن وُجد)
    foreign: bool = False          # والسبب أنه عن دولة أخرى


# ---------------------------------------------------------------- رد الكلمة إلى أصلها
_CONJUNCTION = ("", "و", "ف")
_PREFIXES = ("", "ال", "بال", "لل", "هال", "عال", "ب", "ل", "ه", "ي", "ت", "ن", "ا", "م", "بي", "بت", "بن", "با", "حي", "حت", "حن", "سي", "ست", "مت", "ان", "لي", "لا")
_SUFFIXES = ("", "ه", "ي", "ك", "ني", "نا", "ها", "هم", "كم", "ت", "ات", "ين", "ون", "ان", "و", "وا", "وه", "وني", "ونا", "وها", "وهم", "ونه", "ونها", "ونهم", "ونني", "تي", "ته", "تك", "تني", "تنا",
             "تها", "تهم", "توا", "تو", "توني", "وك", "ينا", "يني", "ناه", "نه", "يت", "يته", "يتها", "اتي", "اته", "انه", "يه")
_PARTS = sorted(((c + p, s) for c in _CONJUNCTION for p in _PREFIXES for s in _SUFFIXES), key=lambda x: (len(x[0]) + len(x[1]), len(x[1])))


_SHORT_WORDS = {"صك"}  # أصل من حرفين يُقبل بعد حرف الجر: «بصك»


@lru_cache(maxsize=20000)
def forms(word: str) -> tuple[tuple[str, str, str], ...]:
    """(السابقة، الأصل، اللاحقة) من الأقل حذفاً إلى الأكثر. «بيفصلوني» فيها «فصل»."""
    out, seen = [], set()
    for p, s in _PARTS:
        # «الصك»: الأصل من حرفين لا يُقبل إلا بعد أداة التعريف
        least = 2 if p.endswith("ال") and not s or word[len(p):] in _SHORT_WORDS else 3
        if len(word) - len(p) - len(s) >= least and word.startswith(p) and word.endswith(s):
            core = word[len(p):len(word) - len(s)]
            # تاء الإضافة أصلها هاء: «شركتي» من «شركه»
            for c, end in ([(core + "ه", s[1:])] if s[:1] == "ت" else []) + [(core, s)]:
                if c not in seen:
                    seen.add(c)
                    out.append((p, c, end))
    return tuple(out) or (("", word, ""),)


def _bare(word: str) -> str:
    word = word[2:] if word.startswith("ال") and len(word) > 4 else word
    return word[:-1] if word.endswith("ه") and len(word) > 3 else word


_WORDS: dict[str, list[lexicon.Entry]] = defaultdict(list)
for _w, _entries in lexicon.WORDS.items():
    for _key in {_w, _w[2:] if _w.startswith("ال") and len(_w) > 4 else _w}:
        _WORDS[_key].extend(_entries)
# ألفاظ كل نظام في القاموس كله، لموضوع عُرف من المعنى لا من كلمة بعينها
_LAW_TERMS: dict[str, set[str]] = defaultdict(set)
for _e in [e for es in lexicon.WORDS.values() for e in es] + [e for _, e in lexicon.PHRASES]:
    for _law, _ in _e.laws:
        _LAW_TERMS[_law].update(_e.terms)
_PHRASES = sorted(((tuple(_bare(w) for w in p.split()), e) for p, e in lexicon.PHRASES), key=lambda x: -len(x[0]))
_COUNTRIES = "مصر|القاهره|كويت|امارات|دبي|ابوظبي|بحرين|قطر|عمان|سلطنه عمان|اردن|لبنان|سوريا|عراق|يمن|سودان|مغرب|تونس|جزاير|ليبيا|تركيا|امريكا|بريطانيا|لندن|فرنسا|المانيا|كندا|هند|باكستان|اسبانيا|ايطاليا|استراليا|صين|يابان|ماليزيا|اوروبا|فلسطين|ايران|السويد|سويد|هولندا|بلجيكا|سويسرا|النمسا|نمسا|اليونان|يونان|روسيا|اندونيسيا|فلبين|بنغلاديش|سيريلانكا|اثيوبيا|برازيل|كوريا|سنغافوره|نيوزيلندا|ايرلندا|نرويج|دنمارك|الشارقه|شارقه|عجمان|دوحه|منامه|مسقط|بيروت|دمشق|بغداد|صنعاء|خرطوم|رباط|دار البيضاء|انقره|اسطنبول|باريس|برلين|نيويورك|كاليفورنيا|تورونتو|سيدني|مدريد|روما|طوكيو|بكين|كوالالمبور|الاسكندريه|اسكندريه"
_PLAIN = lexicon.FILLER | set(_COUNTRIES.split("|")) | arabic.STOPWORDS | arabic.QUERY_FILLER
_OFFICIAL = {w for es in lexicon.WORDS.values() for e in es for w in e.terms}
_LEXICON_VOCAB = lexicon.COMMON | {w for said, _, _ in article_guide.ENTRIES for s in said for w in s} | {w for _, said in question_bank.examples() for w in arabic.normalize(said).split()} | _OFFICIAL | set(lexicon.WORDS) | {w for p, _ in lexicon.PHRASES for w in p.split()} | set(arabic.SYNONYMS)


def _known(word: str, library: Counter) -> bool:
    return len(word) < 3 or word in _PLAIN or word in lexicon.PROTECTED or word in _LEXICON_VOCAB or library[word] >= KNOWN_WORD or word.isdigit()


def _recognised(word: str, library: Counter) -> bool:
    """الكلمة صحيحة كما كُتبت، أو تصريف قريب لكلمة معروفة."""
    if _known(word, library):
        return True
    # الألف تسقط من أول الفعل في المضارع: «نحتاج» من «احتاج»، و«يستاجر» من «استاجر»
    if any(p[-1:] in _VERBAL and len(core) >= 4 and ("ا" + core in lexicon.PROTECTED or "ا" + core in _LEXICON_VOCAB or "ا" + core in _PLAIN or library["ا" + core] >= KNOWN_WORD) for p, core, s in forms(word)):
        return True
    return any(core in _LEXICON_VOCAB or core in _PLAIN or core in lexicon.PROTECTED and p != "م" or library[core] >= COMMON_WORD for p, core, s in forms(word) if len(core) >= 4 or len(p) <= 1)


# ---------------------------------------------------------------- الإملاء
_CONFUSED = {frozenset(p) for p in ("ضظ", "ذز", "ذد", "ثس", "ثت", "سص", "تط", "قغ", "قج", "كق", "هي", "حه", "اع", "جي", "زظ", "صز", "كج")}
_VERBAL = ("ي", "ت", "ن")  # حروف المضارع
_TRIPLED = re.compile(r"(.)\1{2,}")


def _deletes(word: str) -> set[str]:
    return {word} | {word[:i] + word[i + 1:] for i in range(len(word))}


def _cost(a: str, b: str) -> float:
    """كلفة خطأ واحد بين الكلمتين: الأقرب ما يكثر الخلط فيه. أكثر من خطأ لا يُقبل."""
    if a == b:
        return 0.0
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return 0.35 if frozenset((a[diff[0]], b[diff[0]])) in _CONFUSED else 1.0
        if len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]:
            return 0.5
        return 9.0
    long, short = (a, b) if len(a) > len(b) else (b, a)
    if len(long) - len(short) != 1:
        return 9.0
    for i in range(len(long)):
        if long[:i] + long[i + 1:] == short:
            return 0.3 if i and long[i] == long[i - 1] else 0.6 if long[i] in "اوي" else 0.75
    return 9.0


class Speller:
    def __init__(self, library: Counter):
        self.library = library
        vocab = {w for w in _LEXICON_VOCAB | _PLAIN if len(w) >= 3} | {w for w, n in library.items() if n >= COMMON_WORD and 3 <= len(w) <= 14}
        self._near: dict[str, list[str]] = defaultdict(list)
        for w in vocab:
            for d in _deletes(w):
                self._near[d].append(w)

    def fix(self, word: str) -> str:
        word = _TRIPLED.sub(r"\1", word)
        if word.endswith("هه") and not _known(word, self.library):  # «ضريبهه»، بخلاف «وجهه»
            word = word[:-1]
        return word if _recognised(word, self.library) else re.sub("هه$", "ه", self._nearest(word))

    def _nearest(self, word: str) -> str:
        if _recognised(word, self.library):
            return word
        for i in range(1, len(word)):  # حرف مكرر سهواً: «قضيية»
            if word[i] == word[i - 1] and len(word) > 4 and _recognised(word[:i] + word[i + 1:], self.library):
                return word[:i] + word[i + 1:]
        best: tuple[float, str] | None = None
        for p, core, s in forms(word):
            if len(p) + len(s) > 4:
                break
            for cand in {c for d in _deletes(core) for c in self._near.get(d, ())}:
                # «اروح» لا تصير «ايروح»، ولا «نحتاج» «ناحتاج»: لا يجتمع حرفا مضارعة، ولا تثبت الألف بعد حرف المضارعة
                if p[-1:] in (*_VERBAL, "ا") and p[-2:] != "ال" and p != "با" and cand[0] in (*_VERBAL, "ا", "م") and cand[0] != core[0]:
                    continue
                cost = _cost(core, cand)
                if cost > 1.0 or (min(len(core), len(cand)) < 4 and cost > 0.6):
                    continue
                cost += 0.12 * (len(p) + len(s)) - (0.15 if cand in _LEXICON_VOCAB or cand in _PLAIN else 0) + (0.25 if core[0] != cand[0] else 0) + 0.3 / len(core)
                if best is None or (cost, cand) < best:
                    # الهاء تعود تاء قبل الضمير: «عقوبه» و«عقوبتهم»
                    best = (cost, p + (cand[:-1] + "ت" if cand.endswith("ه") and s else cand) + s)
        if best and best[0] <= 1.05:
            return best[1]
        # كلمتان ملتصقتان: «صاحبالعمل»، «بدونسبب»
        for i in range(3, len(word) - 2):
            if _known(word[:i], self.library) and _known(word[i:], self.library) and len(word) >= 7:
                return word[:i] + " " + word[i:]
        return word


# ---------------------------------------------------------------- المعنى: أقرب المواقف المكتوبة إلى السؤال
def _features(words: list[str]) -> Counter:
    """الكلمة وأصولها القريبة، فتلتقي «سرقوا» و«انسرقت» و«سرقة». كلام السؤال العام («ابي»، «كيف») لا يُحسب."""
    out: Counter = Counter()
    for w in words:
        if w in _PLAIN or len(w) < 2:
            continue
        for rank, (_, core, _) in enumerate(forms(w)[:7]):
            if core not in _PLAIN:
                out[core] = max(out[core], 1.0 if rank == 0 else 0.7)
    return out


class Situations:
    """مواقف app/question_bank.py مفهرسة بأصول كلماتها."""

    def __init__(self):
        self.laws: list[tuple[str, ...]] = []
        grams = []
        for laws, said in question_bank.examples():
            self.laws.append(laws)
            grams.append(_features(arabic.normalize(said).split()))
        df = Counter(k for g in grams for k in g)
        self.idf = {k: math.log((len(grams) + 1) / n) for k, n in df.items()}
        self.rare = math.log(len(grams) + 1)
        self.index: dict[str, list[tuple[int, float]]] = defaultdict(list)
        for i, g in enumerate(grams):
            for k, v in self._unit(g).items():
                self.index[k].append((i, v))

    def _unit(self, g: Counter) -> dict[str, float]:
        v = {k: c * self.idf.get(k, self.rare) for k, c in g.items()}
        size = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {k: x / size for k, x in v.items()}

    def closest(self, words: list[str]) -> dict[str, float]:
        """قرب كل نظام من السؤال (0 إلى 1): أقرب موقف فيه، ويزيده موقف ثانٍ قريب."""
        # وصف القضية الطويل يُقرأ مقطعاً مقطعاً، وإلا ضاع الموقف بين كلماته
        parts = [words[i:i + WINDOW] for i in range(0, max(len(words) - WINDOW // 2, 1), WINDOW // 2)] if len(words) > WINDOW * 1.5 else [words]
        best: dict[str, float] = {}
        for part in parts:
            near: dict[int, float] = defaultdict(float)
            met: dict[int, set[int]] = defaultdict(set)
            word_of = {core: n for n, w in enumerate(part) for _, core, _ in forms(w)[:7]}
            for k, v in self._unit(_features(part)).items():
                for i, x in self.index.get(k, ()):
                    near[i] += v * x
                    met[i].add(word_of[k])
            # كلمة مشتركة واحدة لا تكفي: «متى رمضان» ليس سؤالاً عن دوام رمضان
            near = {i: s if len(met[i]) > 1 else s * 0.4 for i, s in near.items()}
            by_law: dict[str, list[float]] = defaultdict(list)
            for i, sim in near.items():
                for law in self.laws[i]:
                    by_law[law].append(sim)
            for law, sims in by_law.items():
                sims.sort(reverse=True)
                best[law] = max(best.get(law, 0), sims[0] + 0.25 * sum(sims[1:3]))
        return best


_SITUATIONS = Situations()


def _meaning_weight(sim: float) -> float:
    return 0.0 if sim < SIMILAR else min(0.8, 0.4 + (sim - SIMILAR))


# ---------------------------------------------------------------- ما لا سند له في المكتبة
_NATIONAL = ("مصري|كويتي|اماراتي|بحريني|قطري|عماني|اردني|لبناني|سوري|عراقي|يمني|سوداني|مغربي|تونسي|جزايري|ليبي|تركي|امريكي|بريطاني|انجليزي|فرنسي|الماني|كندي|هندي|"
             "باكستاني|اسباني|ايطالي|استرالي|صيني|ياباني|ماليزي|اوروبي|فلسطيني|ايراني|سويدي|هولندي|بلجيكي|سويسري|نمساوي|يوناني|روسي|اندونيسي|فلبيني|بنغلاديشي|سيريلانكي|اثيوبي|برازيلي|كوري|سنغافوري|نيوزيلندي|ايرلندي|نرويجي|دنماركي")
_RULES = "قانون|قوانين|نظام|انظمه|دستور|تشريع|تشريعات|محاكم|محكمه|ضريبه|ضرايب|عقوبه|عقوبات|اقامه|جنسيه|جواز|تاشيره|فيزا|لجوء|هجره"
_AT = r"(?:و|ف)?(?:في |فى |ب|داخل |ل|من )(?:دوله |مدينه )?(?:ال)?"
_OPEN = r"(?<!\w)(?:و|ف|ب|ل|ك|بال|وال|فال|كال|لل|ال)?"
# «عقوبة تشغيل مصري بدون إقامة»: الجنسية هنا صفة شخص لا صفة قانون
_PERSON = "(?:ال|ل|ب)?(?:عامل|عمال|تشغيل|زوج|زواج|رجل|واحد|وافد|مقيم|شغال|خادم|سايق|سواق|موظف|ام |امه|اب |ابوه|ابو|ولد|بنت|اجنبي|شخص|مره|مراه|حرمه|كفيل)"
_FOREIGN = re.compile(
    # «القانون الأردني»، «بالقانون المصري»، «حسب نظام العمل الكويتي»
    rf"{_OPEN}(?:{_RULES})(?: (?!{_PERSON})\S+){{0,3}} (?:ال)?(?:{_NATIONAL})ه?(?!\w)"
    # «قانون مصر»، «شروط الإقامة في كندا»
    rf"|{_OPEN}(?:{_RULES}|شروط|اجراءات|رخصه|حقوق|حقوقي|حقي)(?: \S+){{0,3}} (?:{_AT})?(?:ال)?(?:{_COUNTRIES})(?!\w)")
# الواقعة نفسها في بلد آخر: «طردوني من شغلي في دبي»، «مستأجر في لندن»
_ABROAD = re.compile(
    rf"(?<!\w)(?:في |ب)(?:دوله |مدينه )?(?:ال)?(?:{_COUNTRIES})(?!\w)")
# ما يحكمه النظام السعودي وإن ذُكر فيه بلد آخر: صلة بالمملكة، أو سعودي في الخارج، أو شيء جاء من الخارج إلى هنا
_HERE = re.compile(r"وانا (?:في|ب)|سعودي|المملكه|الرياض|جده|الدمام|مكه|المدينه المنوره|القصيم|تبوك|ابها|الخبر|الطايف|حايل|جازان|نجران"
                   r"|(?<!\w)(?:هنا|عندنا|استورد\w*|استيراد|شحن\w*|جمارك|جمرك|حكم اجنبي|توثيق|تصديق|معادله|ابتعاث|مبتعث\w*|انتداب|انتدبوني|اوثق\w*|اصدق\w*|سياره من|طلبت من|شريت من|اشتريت من)(?!\w)")
# قريب السائل في الخارج والسائل هنا: «زوجي يدرس في أمريكا وما يصرف علي»
_KIN = re.compile(r"(?<!\w)(?:و)?(?:زوجي|زوجتي|طليقي|طليقتي|ابوي|والدي|امي|والدتي|ولدي|بنتي|اخوي|اختي|عيالي|اولادي|شريكي|خطيبي)(?!\w)")


def foreign(asked: str) -> bool:
    """السؤال عن قانون دولة أخرى أو واقعة فيها، ولا صلة مذكورة له بالمملكة. المكتبة أنظمة سعودية فلا يُجاب منها."""
    if _HERE.search(asked):
        return False
    return bool(_FOREIGN.search(asked)) or bool(_ABROAD.search(asked)) and not _KIN.search(asked)


_NOT_LEGAL = re.compile(
    r"(?<!\w)(?:كم سعر|سعر (?:ال)?\S+ اليوم|(?:وش|ايش|ما|من|مين) (?:هو |هي )?(?:افضل|احسن)|افضل|احسن|وصفه|طريقه (?:عمل|طبخ)|(?:اكتب|اكتبي|الف) (?:لي )?(?:قصيده|قصه|شعر|نكته|رساله حب)|قصيده|نكته|اتعلم|مباراه|الطقس|درجه الحراره|"
    r"ترجم|معني اسم|مسلسل|فيلم|برج|توقعات|تفسير حلم|حلمت|رجيم|تمارين|لعبه جديده|العاب|عاصمه|رقم (?:ال)?(?:جوال|هاتف|تلفون)|افرمت|فرمته|(?:حكم|كيفيه|قضاء) (?:\S+ ){0,2}(?:ال)?(?:صلاه|صلاتين|صيام|وضوء)|انصحني (?:ب|في))(?!\w)")
SHORT = 15
_LEGAL_CUE = re.compile(r"(?<!\w)(?:و|ف|ب|ل)?(?:ال)?(?:حقي|حقوق|حقه|يحق|نظام|نظامي|قانون|لايحه|لوايح|ماده|عقوب|غرام|جزاء|محكم|قضي|دعو|شكو|اشتك|بلاغ|ابلغ|عقد|عقود|ترخيص|رخص|تصريح|ممنوع|يجوز|مسموح|يمنع|تعويض|مخالف|"
                        r"التزام|يلزم|ملزم|ملزوم|مسوول|حكم|شروط|اشتراط|مده|مهله|رسوم|رسم|تسجيل|قيد|اعتراض|تظلم|ملكي|اثبات|وثيق|مستند|اختصاص|حمايه|استحق|التزامات|واجب|تعريف|صلاحي|لجن|هيي|وزار|جهه|مجلس|ضوابط|قواعد|تنظيم)\w*")
SURE = 0.9        # سؤال في ظاهره غير نظامي لا يُجاب إلا إن دل على نظام دلالة صريحة


def _phrase_hits(words: list[str]) -> tuple[list[lexicon.Entry], set[int]]:
    cores = [{_bare(w), w} | {core for p, core, s in forms(w)[:12]} for w in words]
    found, used = [], set()
    for phrase, entry in _PHRASES:
        for start in range(len(words)):
            at, spots = start, []
            for target in phrase:
                # يجوز أن تفصل كلمة واحدة بين كلمتي التعبير: «رفض المدير الاستقالة»
                step = next((j for j in range(at, min(at + (2 if spots else 1), len(words))) if target in cores[j] or target in {_bare(c) for c in cores[j]}), None)
                if step is None:
                    break
                spots.append(step)
                at = step + 1
            else:
                if not set(spots) <= used:
                    found.append(entry)
                    used.update(spots)
                break
    return found, used


# كلمات تصف أين وقع الأمر أو مع من، ولا تدل وحدها على موضوع السؤال
_SETTING = {arabic.normalize(w) for w in "شركة شركتي مؤسسة موظف مدير شغل دوام عمل سيارة سيارتي بنك متجر محل مستشفى مستوصف عيادة شقة بيت عمارة مدرسة جامعة بلدية تطبيق موقع جوال واتساب رسالة رسايل سناب بقالة مطعم فندق كفيل راتب".split()}
GUIDED = 0.9  # قوة النظام الذي يحكم موقفاً معروفاً


def _model_weight(evidence: float) -> float:
    """دلالة نموذج المعنى (app/meaning.py) بعد ردها إلى ميزان القاموس."""
    return min(0.85, max(0.0, (evidence - MODEL_FROM) * MODEL_SLOPE))


def read(question: str, speller: Speller, meaning=lambda text: ({}, {}), other_subject=lambda text: 0.0) -> Understanding:
    original = arabic.normalize(question).split()
    fixed = [speller.fix(w) for w in original]
    text = " ".join(fixed)
    words = text.split()
    entries, used = _phrase_hits(words)
    setting: set[int] = set()  # ما جاء من كلمة تصف المكان أو الطرف وحده
    for i, w in enumerate(words):
        if i in used or (w in _PLAIN and w not in _WORDS):
            continue
        if hit := next(((core, _WORDS[core]) for _, core, _ in forms(w) if core in _WORDS), None):
            entries.extend({id(e): e for e in hit[1]}.values())
            if hit[0] in _SETTING:
                setting.update(id(e) for e in hit[1])
    missing: dict[str, float] = {}
    terms: dict[str, set[str]] = defaultdict(set)  # ألفاظ ما ذكره السؤال نفسه: بها تُرتب المواد
    wide: dict[str, set[str]] = defaultdict(set)   # ألفاظ النظام كلها: لقبول المادة لا لترتيبها
    said = Counter(id(e) for e in entries)
    guided = article_guide.governing(text)
    # «الشركة ضيعت شحنتي»: الشركة طرف في الواقعة، والشحنة موضوعها. كلمة المكان لا تسبق كلمة الموضوع
    subject = bool(guided) or any(weight >= 0.5 for e in entries if id(e) not in setting for _, weight in e.laws)
    for entry in {id(e): e for e in entries}.values():
        for law, weight in entry.laws:
            if subject and id(entry) in setting and said[id(entry)] == 1:
                weight *= 0.5
            if guided and law not in guided:
                weight *= 0.8  # الموقف الموصوف أصرح من الكلمة المفردة
            missing[law] = missing.get(law, 1.0) * (1 - weight * 0.97)
            if said[id(entry)] > 1:  # كلمة ثانية من الموضوع نفسه تؤكده: «أسعار» و«عروض»
                missing[law] *= 1 - weight / 2
            terms[law].update(entry.terms)
    for law, sim in _SITUATIONS.closest(words).items():
        if weight := _meaning_weight(sim):
            missing[law] = missing.get(law, 1.0) * (1 - weight)
            wide[law].update(_LAW_TERMS.get(law, ()), arabic.tokens(law))
    for law, weight in guided.items():
        missing[law] = missing.get(law, 1.0) * (1 - GUIDED * weight)
        wide[law].update(_LAW_TERMS.get(law, ()), arabic.tokens(law))
    by_words = 1 - min(missing.values(), default=1.0)
    by_model, closeness = meaning(text)
    for law, evidence in by_model.items():
        if weight := _model_weight(evidence):
            missing[law] = missing.get(law, 1.0) * (1 - weight)
            wide[law].update(_LAW_TERMS.get(law, ()), arabic.tokens(law))
    scores = {law: 1 - m for law, m in missing.items()}
    top = max(scores.values(), default=0)
    strong = sorted((law for law, s in scores.items() if s >= ENOUGH and s >= NEAR_TOP * top), key=lambda law: -scores[law])
    # الحد على عدد الموضوعات لا على عدد الوثائق: النظام ولائحته متساويان في القوة
    limit = scores[strong[MAX_LAWS - 1]] if len(strong) > MAX_LAWS else 0
    laws = {law: round(scores[law], 3) for law in strong if scores[law] >= limit}
    # يخص الأسئلة القصيرة: وصف قضية طويل قد يذكر بلداً أو كلمة «أفضل» عرضاً
    asked = " ".join(original)
    abroad = len(original) <= SHORT and foreign(asked)
    outside = abroad or len(original) <= SHORT and (bool(_NOT_LEGAL.search(asked)) and by_words < SURE)
    other = other_subject(text) if len(original) <= SHORT else -1.0
    cue = bool(_LEGAL_CUE.search(asked)) or len(original) > SHORT
    if not outside and (article_guide.describes(text) or competence.asks(text)):
        cue = True  # موقف معروف من دليل المواد: لا يُعد خارج الأنظمة لمجرد بعد كلماته عن المعجم
    else:
        outside = outside or other > OTHER_SUBJECT and by_words < SURE or other > UNSURE and by_words < ENOUGH and not cue
    return Understanding(text, {} if outside else laws, {law: terms[law] for law in laws}, {law: wide[law] for law in laws}, {a: b for a, b in zip(original, fixed) if a != b},
                         bool(laws) or cue, outside, closeness, abroad)
