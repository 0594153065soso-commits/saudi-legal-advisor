-- 004_library_governance.sql — الإصدار السادس (البرومبت الشامل). إضافات فقط، لا حذف ولا تعديل لبيانات قائمة.

-- المرحلة 2: الملف الأصلي للوثيقة محفوظاً دون تعديل مع بصمته، وجودة الاستخراج، واللغة والترميز
ALTER TABLE document_versions ADD COLUMN original_filename TEXT;
ALTER TABLE document_versions ADD COLUMN original_mime TEXT;
ALTER TABLE document_versions ADD COLUMN original_size INTEGER;
ALTER TABLE document_versions ADD COLUMN original_sha256 TEXT;      -- بصمة الملف الأصلي (لا النص المستخرج)
ALTER TABLE document_versions ADD COLUMN original_storage TEXT;     -- اسم الملف المشفر في التخزين
ALTER TABLE document_versions ADD COLUMN extraction_method TEXT;    -- manual | pdf_text | docx | txt | ocr
ALTER TABLE document_versions ADD COLUMN extraction_quality TEXT NOT NULL DEFAULT 'unknown'
    CHECK (extraction_quality IN ('unknown','good','needs_review','poor'));
ALTER TABLE document_versions ADD COLUMN extraction_notes TEXT;
ALTER TABLE document_versions ADD COLUMN language TEXT NOT NULL DEFAULT 'ar';
ALTER TABLE document_versions ADD COLUMN text_encoding TEXT NOT NULL DEFAULT 'utf-8';
ALTER TABLE documents ADD COLUMN entered_by INTEGER REFERENCES users(id);

-- المرحلة 3: مراجعة بشرية لشروح النموذج قبل عرضها
CREATE TABLE IF NOT EXISTS explanation_reviews (
    id INTEGER PRIMARY KEY,
    analysis_id INTEGER NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    article_id INTEGER NOT NULL REFERENCES articles(id),
    version_id INTEGER NOT NULL REFERENCES document_versions(id),
    model TEXT NOT NULL,
    generated_text TEXT NOT NULL,          -- شرح النموذج كما ولده (لا يُعرض قبل الاعتماد)
    approved_text TEXT,                    -- النص المعتمد (قد يعدله المراجع)
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','edited','rejected')),
    reviewer_id INTEGER REFERENCES users(id),
    reason TEXT,
    reviewed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_expl_status ON explanation_reviews(status);

-- المرحلة 4: سجل استهلاك المزود الخارجي دون أي محتوى من القضية
CREATE TABLE IF NOT EXISTS llm_usage (
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms INTEGER,
    outcome TEXT NOT NULL,                 -- ok | timeout | rate_limited | invalid_response | error | blocked_quota
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_llm_usage_user_day ON llm_usage(user_id, created_at);

-- المرحلة 5: التحقق بخطوتين (TOTP) للأدوار الحساسة
ALTER TABLE users ADD COLUMN mfa_secret_enc TEXT;   -- السر مشفراً بمفتاح التشفير، لا نصاً صريحاً
ALTER TABLE users ADD COLUMN mfa_enabled INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN mfa_enabled_at TEXT;
ALTER TABLE users ADD COLUMN mfa_last_step INTEGER;  -- آخر خطوة زمنية استُخدمت (يمنع إعادة استخدام الرمز نفسه)
