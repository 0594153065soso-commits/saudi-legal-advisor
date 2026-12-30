"""السرعة لا تغير النتائج: الفهرس المقلوب يعطي الدرجات نفسها، والوثيقة المعتمدة حديثاً أو الموقوفة تنعكس فوراً."""
from app import library
from app.db import q, tx


def _slow_query(index, text):
    """الحساب المباشر بلا فهرس: متجه لكل مادة."""
    grams = {r["id"]: index._grams(r["text"]) for r in q("SELECT a.id, a.text FROM articles a JOIN documents d ON a.version_id=d.current_version_id")}
    qv = index._weigh(index._grams(text))
    out = {}
    for aid, g in grams.items():
        v = index._weigh(g)
        if (s := sum(w * v.get(k, 0.0) for k, w in qv.items())) > 0:
            out[aid] = s
    return out


def test_inverted_index_gives_the_same_scores(client):
    index = library._INDEX
    for text in ("فصل من العمل بدون سبب", "إيجار الشقة", "كلمة غيرموجودةإطلاقا"):
        fast = index.query(text)
        slow = _slow_query(index, text)
        assert fast.keys() == slow.keys()
        assert all(abs(fast[k] - slow[k]) < 1e-9 for k in slow)


def test_search_reads_texts_only_for_what_it_returns(client, monkeypatch):
    library.search_articles("فصل من العمل", limit=3)  # بناء الفهرس
    fetched = []
    real = library.q
    monkeypatch.setattr(library, "q", lambda sql, params=(): fetched.append((sql, real(sql, params))) or fetched[-1][1])
    found = library.search_articles("فصل من العمل", limit=3)
    assert len(found) == 3 and all(r["text"] for r in found)
    assert max(len(rs) for sql, rs in fetched if "a.text" in sql) <= 3


def test_disabling_a_document_removes_it_at_once(client):
    found = library.search_articles("فصل من العمل", limit=3)
    doc = found[0]["document_id"]
    with tx() as c:
        c.execute("UPDATE documents SET is_enabled=0 WHERE id=?", (doc,))
    try:
        assert doc not in {r["document_id"] for r in library.search_articles("فصل من العمل", limit=50)}
    finally:
        with tx() as c:
            c.execute("UPDATE documents SET is_enabled=1 WHERE id=?", (doc,))
