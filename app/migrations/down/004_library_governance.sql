-- تراجع 004. يفقد: بيانات الملفات الأصلية، مراجعات الشروح، سجل الاستهلاك، إعداد MFA. خذ نسخة احتياطية أولاً.
DROP TABLE IF EXISTS llm_usage;
DROP TABLE IF EXISTS explanation_reviews;
ALTER TABLE users DROP COLUMN mfa_last_step;
ALTER TABLE users DROP COLUMN mfa_enabled_at;
ALTER TABLE users DROP COLUMN mfa_enabled;
ALTER TABLE users DROP COLUMN mfa_secret_enc;
ALTER TABLE documents DROP COLUMN entered_by;
ALTER TABLE document_versions DROP COLUMN text_encoding;
ALTER TABLE document_versions DROP COLUMN language;
ALTER TABLE document_versions DROP COLUMN extraction_notes;
ALTER TABLE document_versions DROP COLUMN extraction_quality;
ALTER TABLE document_versions DROP COLUMN extraction_method;
ALTER TABLE document_versions DROP COLUMN original_storage;
ALTER TABLE document_versions DROP COLUMN original_sha256;
ALTER TABLE document_versions DROP COLUMN original_size;
ALTER TABLE document_versions DROP COLUMN original_mime;
ALTER TABLE document_versions DROP COLUMN original_filename;
