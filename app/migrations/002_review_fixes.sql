-- 002_review_fixes.sql — إصلاحات تقرير المراجعة (المرحلة الأولى)

-- 4.3 تأكيد نص المستند: بصمة النص المؤكد ومن أكده ومتى
ALTER TABLE user_files ADD COLUMN confirmed_sha256 TEXT;
ALTER TABLE user_files ADD COLUMN confirmed_at TEXT;
ALTER TABLE user_files ADD COLUMN confirmed_by INTEGER REFERENCES users(id);

-- 4.6 موافقة مستقلة على إرسال بيانات القضية لمزود خارجي
ALTER TABLE cases ADD COLUMN external_ai_consent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE cases ADD COLUMN external_ai_consent_at TEXT;
ALTER TABLE cases ADD COLUMN external_ai_provider TEXT;

-- 4.5 و4.9: فصل المراجعة الداخلية عن التحقق من المصدر الرسمي، وتوثيق التحقق من الحالة النظامية
ALTER TABLE documents ADD COLUMN last_internal_review_at TEXT;
ALTER TABLE documents ADD COLUMN status_verified_by INTEGER REFERENCES users(id);
ALTER TABLE documents ADD COLUMN status_verified_at TEXT;

-- سجل التحقق من المصدر الرسمي (مقارنة موثقة بالنص المنشور رسمياً)
CREATE TABLE IF NOT EXISTS source_verifications (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    version_id INTEGER REFERENCES document_versions(id),
    checked_by INTEGER REFERENCES users(id),
    checked_at TEXT NOT NULL DEFAULT (datetime('now')),
    official_url TEXT,
    matches INTEGER NOT NULL,
    status_confirmed TEXT,
    notes TEXT NOT NULL DEFAULT ''
);

-- 4.10 حوكمة الأحكام
ALTER TABLE judgments ADD COLUMN source_id INTEGER REFERENCES sources(id);
ALTER TABLE judgments ADD COLUMN publication_ref TEXT;
ALTER TABLE judgments ADD COLUMN verified_at TEXT;
ALTER TABLE judgments ADD COLUMN verified_by INTEGER REFERENCES users(id);
ALTER TABLE judgments ADD COLUMN usage_rights TEXT NOT NULL DEFAULT 'لم تحدد';

CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source_id);
CREATE INDEX IF NOT EXISTS idx_versions_doc ON document_versions(document_id, review_status);
CREATE INDEX IF NOT EXISTS idx_judgments_domain ON judgments(domain_code, review_status);
