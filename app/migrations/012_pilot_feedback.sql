-- 012_pilot_feedback.sql — تقييمات التجربة المحدودة. لا عمود فيها يدل على صاحب التقييم، واليوم بلا ساعة عمداً.
CREATE TABLE IF NOT EXISTS pilot_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    rating TEXT NOT NULL,
    reason TEXT,
    question TEXT NOT NULL,
    note TEXT,
    shown TEXT NOT NULL,
    app_version TEXT NOT NULL
);
