-- موضوع إجراء القضية صار يشمل خدمة طُلبت باسمها. القيم المقبولة يفحصها التطبيق، فقائمة الخدمات تكبر.
CREATE TABLE case_procedures_new (
    case_id INTEGER PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    answers_json TEXT NOT NULL DEFAULT '{}',
    topic TEXT NOT NULL DEFAULT 'money_claim',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO case_procedures_new SELECT case_id, answers_json, topic, updated_at FROM case_procedures;
DROP TABLE case_procedures;
ALTER TABLE case_procedures_new RENAME TO case_procedures;
