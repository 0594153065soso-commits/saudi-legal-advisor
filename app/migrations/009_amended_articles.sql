-- 009_amended_articles.sql — مواد حُجب نصها لأن تعديلها لم يُدمج: نصها قبل التعديل ونص التعديل، للاطلاع فقط.
-- جدول مستقل عن articles عمداً: لا يدخله البحث الذي تُبنى عليه الإجابات ولا يُستشهد به.
CREATE TABLE IF NOT EXISTS amended_articles (
    id INTEGER PRIMARY KEY,
    version_id INTEGER NOT NULL REFERENCES document_versions(id),
    label TEXT NOT NULL,
    old_text TEXT NOT NULL,
    notes TEXT NOT NULL,             -- قائمة JSON بنصوص التعديلات بترتيبها
    UNIQUE (version_id, label)
);
