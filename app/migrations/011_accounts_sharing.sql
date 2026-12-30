-- 011_accounts_sharing.sql — إبطال الجلسات، كلمة مرور مؤقتة، إلغاء روابط المشاركة، وقفل محاولات الدخول.
ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0;
ALTER TABLE analyses ADD COLUMN share_version INTEGER NOT NULL DEFAULT 0;
-- المفتاح بصمة البريد لا البريد نفسه، ويُحسب للعناوين غير المسجلة أيضاً كي لا يكشف القفل وجود حساب
CREATE TABLE IF NOT EXISTS login_failures (
    email_hash TEXT PRIMARY KEY,
    failures INTEGER NOT NULL,
    last_at INTEGER NOT NULL
);
-- قراءة مواد إصدار واحد كانت تمسح جدول المواد كله
CREATE INDEX IF NOT EXISTS idx_articles_version ON articles(version_id);
