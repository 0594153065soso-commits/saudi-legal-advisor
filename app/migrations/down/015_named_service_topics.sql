-- إجابات الخدمات المطلوبة باسمها لا مكان لها في الشكل القديم، فتسقط مع التراجع. غيرها يبقى.
CREATE TABLE case_procedures_old (
    case_id INTEGER PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    answers_json TEXT NOT NULL DEFAULT '{}',
    topic TEXT NOT NULL DEFAULT 'money_claim' CHECK (topic IN ('money_claim','enforcement','lawsuit')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO case_procedures_old SELECT case_id, answers_json, topic, updated_at FROM case_procedures WHERE topic IN ('money_claim','enforcement','lawsuit');
DROP TABLE case_procedures;
ALTER TABLE case_procedures_old RENAME TO case_procedures;
