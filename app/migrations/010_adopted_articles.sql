-- 010_adopted_articles.sql — سجل مراجعة المواد المعدلة التي اعتمد المالك نصها بعد مطابقته بمصدرين رسميين.
-- النص السابق محفوظ هنا وفي الإصدار السابق من الوثيقة، فلا يضيع بالاعتماد.
CREATE TABLE IF NOT EXISTS adopted_articles (
    id INTEGER PRIMARY KEY,
    version_id INTEGER NOT NULL REFERENCES document_versions(id),
    label TEXT NOT NULL,
    old_text TEXT NOT NULL,
    instrument TEXT NOT NULL,        -- أداة التعديل ورقمها وتاريخها
    published TEXT NOT NULL,
    effective TEXT NOT NULL,         -- تاريخ النفاذ وسنده، ومنه أنه مستنتج
    sources TEXT NOT NULL,           -- قائمة JSON: الاسم والرابط والبصمة
    note TEXT,
    approved_on TEXT NOT NULL,       -- تاريخ موافقة المالك
    UNIQUE (version_id, label)
);
