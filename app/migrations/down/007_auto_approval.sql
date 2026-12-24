-- تراجع 007 (يتطلب SQLite 3.35+). خذ نسخة احتياطية أولاً.
ALTER TABLE collection_targets DROP COLUMN auto_result;
ALTER TABLE document_versions DROP COLUMN auto_checks;
ALTER TABLE documents DROP COLUMN acquired_via;
ALTER TABLE documents DROP COLUMN approval_mode;
