-- 005_legal_collection.sql — المرحلة الأولى من «البرومبت الشامل القانوني»: حصر المصادر الرسمية وجمعها وفهرستها.
-- إضافات فقط، لا حذف ولا تعديل لبيانات قائمة. التراجع: migrations/down/005_legal_collection.sql

-- بطاقة امتثال لكل موقع مصدر (لا تُفترض سياسة موحدة؛ كل حقل فارغ = لم يُراجَع بعد)
ALTER TABLE sources ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'regulator';   -- legislative | judicial | regulator | platform | gazette | archive
ALTER TABLE sources ADD COLUMN terms_url TEXT;
ALTER TABLE sources ADD COLUMN privacy_url TEXT;
ALTER TABLE sources ADD COLUMN cookies_url TEXT;
ALTER TABLE sources ADD COLUMN copyright_notes TEXT;          -- حقوق النشر وإعادة الاستخدام كما وردت في الموقع
ALTER TABLE sources ADD COLUMN automation_policy TEXT;        -- آلية الوصول الآلي / robots.txt / حدود الواجهة
ALTER TABLE sources ADD COLUMN site_last_updated TEXT;        -- آخر تحديث ظاهر في الموقع
ALTER TABLE sources ADD COLUMN owner_entity TEXT;             -- المسؤول عن المصدر
ALTER TABLE sources ADD COLUMN error_report_channel TEXT;     -- وسيلة الإبلاغ عن خطأ
ALTER TABLE sources ADD COLUMN compliance_checked_at TEXT;    -- تاريخ مراجعة البطاقة فعلاً (NULL = لم تُراجع)
ALTER TABLE sources ADD COLUMN last_check_at TEXT;            -- آخر محاولة وصول فعلية
ALTER TABLE sources ADD COLUMN last_check_result TEXT;        -- reachable | unreachable | blocked_by_network | robots_disallow | error
ALTER TABLE sources ADD COLUMN last_check_detail TEXT;

-- تصنيف القطاعات القانونية (مستقل عن مجالات تصنيف القضايا حتى لا يتغير سلوك التحليل)
CREATE TABLE IF NOT EXISTS legal_sectors (
    code TEXT PRIMARY KEY,
    name_ar TEXT NOT NULL,
    parent_code TEXT REFERENCES legal_sectors(code),
    case_domain_code TEXT REFERENCES domains(code),   -- المجال المقابل في محرك القضايا إن وجد
    sort_order INTEGER NOT NULL DEFAULT 0
);

-- سجل الوثائق المستهدفة: ما يجب جمعه. وجود سطر هنا ليس دليلاً على الجمع.
CREATE TABLE IF NOT EXISTS collection_targets (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,                       -- الاسم كما ورد في سجل الأولويات (ليس بالضرورة العنوان الرسمي)
    sector_code TEXT NOT NULL REFERENCES legal_sectors(code),
    expected_class TEXT NOT NULL DEFAULT 'binding_law',
    expected_doc_type TEXT NOT NULL DEFAULT 'law',
    source_domain TEXT NOT NULL,               -- النطاق الرسمي المتوقع للنص
    official_url TEXT,                         -- رابط صفحة الوثيقة إن عُرف من مرجع رسمي (لا يُخمَّن)
    priority INTEGER NOT NULL DEFAULT 3,       -- 1 أعلى
    origin TEXT NOT NULL,                      -- من أين جاء الهدف (ملف التأسيس / البرومبت / اكتشاف)
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','url_unknown','downloaded','failed','duplicate','skipped_terms')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    last_error TEXT,
    document_id INTEGER REFERENCES documents(id),
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (title, source_domain)
);
CREATE INDEX IF NOT EXISTS idx_targets_status ON collection_targets(status);
CREATE INDEX IF NOT EXISTS idx_targets_sector ON collection_targets(sector_code);

-- الفصل الإلزامي بين طبقات الوثائق (القسم 4 من البرومبت) + بيانات إضافية للنموذج الموحد (القسم 5)
ALTER TABLE documents ADD COLUMN doc_class TEXT NOT NULL DEFAULT 'unclassified';
    -- binding_law | regulation | decision_circular | admin_policy | service_guide | awareness | judicial | unclassified
ALTER TABLE documents ADD COLUMN sector_code TEXT REFERENCES legal_sectors(code);
ALTER TABLE documents ADD COLUMN publisher TEXT;                  -- الجهة الناشرة (قد تختلف عن المصدرة)
ALTER TABLE documents ADD COLUMN superseded_by_document_id INTEGER REFERENCES documents(id);
ALTER TABLE documents ADD COLUMN application_scope TEXT;
ALTER TABLE documents ADD COLUMN exceptions_note TEXT;
ALTER TABLE documents ADD COLUMN collection_target_id INTEGER REFERENCES collection_targets(id);
ALTER TABLE documents ADD COLUMN procedure_basis TEXT;            -- للإجراءات: direct_binding | admin_published | unknown

-- سجل كل محاولة وصول أو تنزيل (دليل قابل للفحص، لا يُحذف)
CREATE TABLE IF NOT EXISTS collection_attempts (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,                        -- source_check | robots | download | extract
    source_id INTEGER REFERENCES sources(id),
    target_id INTEGER REFERENCES collection_targets(id),
    url TEXT NOT NULL,
    outcome TEXT NOT NULL,                     -- ok | blocked_by_network | http_error | robots_disallow | not_allowed_domain | timeout | error | duplicate | extract_failed
    http_status INTEGER,
    detail TEXT,
    bytes INTEGER,
    sha256 TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_attempts_run ON collection_attempts(run_id);
