-- 006_release_hardening.sql — المرحلة الثانية. إضافات فقط.

-- رموز استرداد التحقق بخطوتين (D10): تُعرض مرة واحدة، تُخزن مجزأة، وكل رمز يُستخدم مرة واحدة
CREATE TABLE IF NOT EXISTS mfa_recovery_codes (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_mfa_rc_user ON mfa_recovery_codes(user_id);

-- حد الطلبات المشترك بين العمليات (RATE_LIMIT_BACKEND=db). نافذة دقيقة لكل مفتاح.
CREATE TABLE IF NOT EXISTS rate_limit_hits (
    key TEXT NOT NULL,
    window_start INTEGER NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key, window_start)
);
