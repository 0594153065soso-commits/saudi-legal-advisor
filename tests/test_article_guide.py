"""دليل المواقف الشائعة: يرشد إلى المادة بعبارة من نصها، ولا يعمل إن لم توجد العبارة في المكتبة."""
from app import article_guide as guide, understand


def laws(question):
    return {law for law, _ in guide.wanted(question)}


def test_every_line_is_well_formed():
    for said, law, signs in guide.ENTRIES:
        assert said and law and signs
        assert all(len(s) >= 10 for s in signs), signs


def test_same_meaning_in_other_words_reaches_the_same_article():
    for a, b in (("المستأجر ما يدفع الإيجار", "الساكن عندي ما سدد الإيجار"), ("فصلني المدير بدون سبب", "الشركة استغنوا عني بدون مبرر"),
                 ("صاحب البيت رفع الإيجار", "راعي العمارة زاد علي الإيجار")):
        assert set(guide.wanted(a)) & set(guide.wanted(b)), (a, b)


def test_negation_is_kept_apart():
    paid, unpaid = guide.wanted("المستأجر دفع الإيجار"), guide.wanted("المستأجر ما دفع الإيجار")
    assert unpaid and set(unpaid) - set(paid)


def test_one_word_is_not_a_described_situation():
    assert not guide.describes("كم سعر خلع الضرس")
    assert guide.describes("جاري يأذيني")


def test_article_is_found_by_its_text_only():
    texts = {"نظام العمل": {5: "نص آخر", 6: guide.arabic.normalize("يعد طلب الاستقالة المقدم مقبولاً إذا مضى ثلاثون يوماً")}}
    assert list(guide.articles("قدمت استقالتي", lambda t: texts.get(t, {}))) == [6]
    assert guide.articles("قدمت استقالتي", lambda t: {}) == {}
    assert guide.articles("وش أفضل مطعم", lambda t: texts.get(t, {})) == {}


def test_guide_words_are_known_to_the_speller():
    assert guide.arabic.normalize("يأذيني") in understand._LEXICON_VOCAB


def test_domestic_workers_are_not_answered_from_the_labor_law(client):
    from app import analysis
    regulation = guide._LAWS["منزلية"]
    for said in ("ساعات عمل العامل المنزلي والإجازة", "كم مكافأة نهاية الخدمة للخادمة", "راعي الغنم ما أخذ راتبه"):
        assert not analysis.in_scope(said, "نظام العمل") and analysis.in_scope(said, regulation), said
        assert not any("نظام العمل" in t.laws for t in analysis.read_question(said)[1]), said
    for said in ("راتبي متأخر شهرين", "راتب السواق متأخر", "راعي البيت رفع الإيجار", "وش يقول نظام العمل عن الشغالة"):
        assert analysis.in_scope(said, "نظام العمل"), said
    assert {law for law, _ in guide.wanted("إجازة العاملة المنزلية")} == {regulation}
