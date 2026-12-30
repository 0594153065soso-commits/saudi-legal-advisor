-- تراجع 011. يعيد صلاحية روابط المشاركة والجلسات الملغاة التي لم تنته مدتها. خذ نسخة احتياطية أولاً.
DROP INDEX IF EXISTS idx_articles_version;
DROP TABLE IF EXISTS login_failures;
ALTER TABLE analyses DROP COLUMN share_version;
ALTER TABLE users DROP COLUMN must_change_password;
ALTER TABLE users DROP COLUMN token_version;
