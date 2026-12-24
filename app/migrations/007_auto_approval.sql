-- 007_auto_approval.sql — قرار المالك D1 (2026-12-22): الوثائق المأخوذة من المصدر الحكومي الرسمي تُعتمد دون مراجع قانوني بشري،
-- بشروط آلية صارمة. إضافات فقط. لا يُسجَّل أي اعتماد آلي على أنه مراجعة بشرية.

-- طريقة الاعتماد: human (مراجع بشري) أو auto_official (اعتماد آلي من المصدر الرسمي — لم يراجعه محامٍ)
ALTER TABLE documents ADD COLUMN approval_mode TEXT NOT NULL DEFAULT 'human';
-- طريقة الحصول على الأصل: direct (تنزيل مباشر من هذا الخادم) أو bundle (حزمة نُزّلت على جهاز آخر وتحقق من بصمتها)
ALTER TABLE documents ADD COLUMN acquired_via TEXT;
-- نتيجة الفحوص الآلية (JSON) لكل إصدار، معتمداً كان أو لا
ALTER TABLE document_versions ADD COLUMN auto_checks TEXT;
-- سبب عدم الاعتماد الآلي لهدف الجمع (للحصر)
ALTER TABLE collection_targets ADD COLUMN auto_result TEXT;
