-- 001_init.sql — المخطط الأساسي للمنصة
-- كل جدول يحمل حقل الدولة/الاختصاص حيث ينطبق، لدعم التوسع لاحقاً دون خلط الأنظمة.

CREATE TABLE IF NOT EXISTS organizations (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('law_firm','company')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS plans (
    code TEXT PRIMARY KEY,
    name_ar TEXT NOT NULL,
    monthly_analyses INTEGER,          -- NULL = غير محدود
    monthly_searches INTEGER,
    max_uploads INTEGER,
    can_compare INTEGER NOT NULL DEFAULT 0,
    can_save_cases INTEGER NOT NULL DEFAULT 0,
    multi_user INTEGER NOT NULL DEFAULT 0,
    private_library INTEGER NOT NULL DEFAULT 0,
    price_sar_monthly REAL,            -- NULL = لم يحدد بعد (لا نضع أسعاراً من عندنا)
    vat_percent REAL,
    discount_percent REAL,
    active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('individual','pro','lawyer','company','content_manager','reviewer','admin')),
    org_id INTEGER REFERENCES organizations(id),
    plan_code TEXT NOT NULL DEFAULT 'free' REFERENCES plans(code),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- التصنيف الهرمي للمجالات القانونية (قابل للتعديل من لوحة الإدارة)
CREATE TABLE IF NOT EXISTS domains (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    parent_id INTEGER REFERENCES domains(id),
    name_ar TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT '',   -- كلمات مفصولة بفواصل للتصنيف
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_mvp INTEGER NOT NULL DEFAULT 0
);

-- سجل المصادر الرسمية
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    name_ar TEXT NOT NULL,
    category TEXT NOT NULL,
    allowed_domain TEXT NOT NULL,
    home_url TEXT NOT NULL,
    legislation_url TEXT,
    doc_types TEXT NOT NULL DEFAULT '',
    access_method TEXT NOT NULL DEFAULT 'manual'
        CHECK (access_method IN ('official_api','manual_download','rss','public_web','manual_entry','manual')),
    terms_notes TEXT NOT NULL DEFAULT 'شروط الاستخدام وإعادة النشر لم تراجع بعد',
    country TEXT NOT NULL DEFAULT 'SA',
    status TEXT NOT NULL DEFAULT 'needs_review' CHECK (status IN ('active','needs_review','stopped')),
    reviewer TEXT,
    access_notes TEXT NOT NULL DEFAULT '',
    last_verified_at TEXT,
    last_sync_at TEXT,
    last_sync_result TEXT
);

-- الوثيقة المنطقية (تتعدد إصداراتها في document_versions)
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    uid TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    issuer TEXT NOT NULL,
    doc_number TEXT,
    source_id INTEGER REFERENCES sources(id),
    country TEXT NOT NULL DEFAULT 'SA',
    jurisdiction TEXT NOT NULL DEFAULT 'المملكة العربية السعودية',
    domain_code TEXT REFERENCES domains(code),
    issued_at TEXT,
    published_at TEXT,
    effective_at TEXT,
    amended_at TEXT,
    last_verified_at TEXT,
    legal_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (legal_status IN ('in_force','amended','repealed','draft','expired','unverified')),
    status_evidence TEXT,                -- السند الذي يؤيد حالة النفاذ
    official_url TEXT,
    file_url TEXT,
    keywords TEXT NOT NULL DEFAULT '',
    usage_rights TEXT NOT NULL DEFAULT 'لم تحدد',
    is_demo INTEGER NOT NULL DEFAULT 0,  -- بيانات تجريبية
    org_id INTEGER REFERENCES organizations(id),  -- NULL = مكتبة عامة، وإلا مكتبة خاصة لمؤسسة
    amends_document_id INTEGER REFERENCES documents(id),
    repealed_by_document_id INTEGER REFERENCES documents(id),
    current_version_id INTEGER,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS document_versions (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    version_no INTEGER NOT NULL,
    full_text TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (review_status IN ('pending','approved','rejected','superseded')),
    submitted_by INTEGER REFERENCES users(id),
    reviewed_by INTEGER REFERENCES users(id),
    reviewed_at TEXT,
    review_notes TEXT,
    change_summary TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (document_id, version_no)
);

CREATE TABLE IF NOT EXISTS document_links (
    id INTEGER PRIMARY KEY,
    from_document_id INTEGER NOT NULL REFERENCES documents(id),
    to_document_id INTEGER NOT NULL REFERENCES documents(id),
    relation TEXT NOT NULL   -- implements | amends | repeals | related
);

-- المواد والفقرات المفهرسة لكل إصدار
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY,
    version_id INTEGER NOT NULL REFERENCES document_versions(id),
    document_id INTEGER NOT NULL REFERENCES documents(id),
    article_no INTEGER NOT NULL,
    label TEXT NOT NULL,         -- «المادة (5)»
    text TEXT NOT NULL,
    norm_text TEXT NOT NULL,
    position INTEGER NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    norm_text, content='articles', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);

-- الأحكام والمبادئ القضائية المنشورة
CREATE TABLE IF NOT EXISTS judgments (
    id INTEGER PRIMARY KEY,
    court TEXT NOT NULL,
    circuit TEXT,
    case_number TEXT,
    judgment_date TEXT,
    dispute_type TEXT NOT NULL,
    domain_code TEXT REFERENCES domains(code),
    facts TEXT NOT NULL,
    claims TEXT,
    legal_issues TEXT,
    relied_texts TEXT,
    principle TEXT,
    ruling TEXT,
    outcome_direction TEXT,     -- لصالح المدعي / لصالح المدعى عليه / جزئي / غير معلوم
    source_url TEXT,
    publication_status TEXT NOT NULL DEFAULT 'published',
    finality TEXT,              -- NULL ما لم تكن معلومة من مصدر موثوق
    country TEXT NOT NULL DEFAULT 'SA',
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected')),
    is_demo INTEGER NOT NULL DEFAULT 0,
    norm_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- القضايا والتحليلات
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    org_id INTEGER REFERENCES organizations(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    chosen_domain TEXT,
    detected_domains TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'collecting' CHECK (status IN ('collecting','analyzed','archived')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS case_answers (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    question_key TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS case_events (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS user_files (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    case_id INTEGER REFERENCES cases(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    storage_key TEXT NOT NULL,          -- الملف مشفّر على القرص
    extracted_text_enc BLOB,            -- النص المستخرج مشفّر
    extraction_method TEXT,
    user_confirmed_text INTEGER NOT NULL DEFAULT 0,
    external_processing_consent INTEGER NOT NULL DEFAULT 0,
    retention_until TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    result_json TEXT NOT NULL,
    assessment TEXT NOT NULL,
    lawyer_notes TEXT,
    lawyer_approved_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- سجل تدقيق كل إجابة: السؤال، المصادر المسترجعة، إصدارات الوثائق، النموذج المستخدم
CREATE TABLE IF NOT EXISTS answer_audit (
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    case_id INTEGER,
    kind TEXT NOT NULL,                -- analysis | search
    question_sha256 TEXT NOT NULL,     -- لا نخزن نص القضية في سجل التدقيق
    retrieved TEXT NOT NULL,           -- JSON: [{article_id, document_id, version_id, score}]
    cited TEXT NOT NULL,               -- JSON
    rejected_citations TEXT NOT NULL DEFAULT '[]',
    model TEXT NOT NULL,
    outcome TEXT NOT NULL,             -- answered | insufficient_sources | refused
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    actor_id INTEGER REFERENCES users(id),
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS usage_counters (
    user_id INTEGER NOT NULL REFERENCES users(id),
    period TEXT NOT NULL,              -- YYYY-MM
    kind TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, period, kind)
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    domain_code TEXT,
    document_id INTEGER REFERENCES documents(id),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS user_interests (
    user_id INTEGER NOT NULL REFERENCES users(id),
    domain_code TEXT NOT NULL,
    PRIMARY KEY (user_id, domain_code)
);

CREATE TABLE IF NOT EXISTS citation_reports (
    id INTEGER PRIMARY KEY,
    analysis_id INTEGER REFERENCES analyses(id),
    article_id INTEGER REFERENCES articles(id),
    reporter_id INTEGER REFERENCES users(id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','dismissed')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS glossary (
    id INTEGER PRIMARY KEY,
    term TEXT NOT NULL UNIQUE,
    explanation TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS authorities (
    id INTEGER PRIMARY KEY,
    name_ar TEXT NOT NULL,
    domain_code TEXT,
    role_ar TEXT NOT NULL,
    url TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_articles_doc ON articles(document_id, version_id);
CREATE INDEX IF NOT EXISTS idx_cases_owner ON cases(owner_id);
CREATE INDEX IF NOT EXISTS idx_files_owner ON user_files(owner_id);
CREATE INDEX IF NOT EXISTS idx_analyses_case ON analyses(case_id);
