-- 013_services_guide.sql — دليل الخدمات والإجراءات: الخدمات وخطواتها ومصادرها وتواريخ التحقق منها.
-- منفصل عن المكتبة القانونية: لا يغيّر نصاً نظامياً ولا حالة نفاذ.
CREATE TABLE IF NOT EXISTS services (
    code TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authority TEXT NOT NULL,
    platform TEXT NOT NULL,
    service_url TEXT NOT NULL,
    notes_json TEXT NOT NULL DEFAULT '[]', -- ملاحظات عن فروق المصادر نفسها
    content_sha TEXT NOT NULL,          -- بصمة المحتوى والأدلة المحمّلة
    loaded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS service_sources (
    service_code TEXT NOT NULL REFERENCES services(code) ON DELETE CASCADE,
    key TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('page','guide','gazette')),
    published TEXT,                     -- تاريخ التحديث كما أعلنته الجهة
    captured_on TEXT NOT NULL,          -- تاريخ أخذ النص من المصدر
    method TEXT NOT NULL,
    sha256 TEXT,                        -- بصمة الملف الأصلي إن كان ملفاً
    evidence TEXT NOT NULL,             -- النص كما ورد في المصدر
    PRIMARY KEY (service_code, key)
);
CREATE TABLE IF NOT EXISTS service_items (
    id INTEGER PRIMARY KEY,
    service_code TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('about','step','condition','document','know','fee','duration','channel','after','basis')),
    position INTEGER NOT NULL,
    stage TEXT,
    text TEXT NOT NULL,
    source_key TEXT NOT NULL,
    page INTEGER,
    FOREIGN KEY (service_code, source_key) REFERENCES service_sources(service_code, key) ON DELETE CASCADE,
    UNIQUE (service_code, kind, position)
);
CREATE TABLE IF NOT EXISTS service_checks (
    id INTEGER PRIMARY KEY,
    service_code TEXT NOT NULL,
    checked_on TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('verified','changed','unreachable')),
    note TEXT,
    actor_id INTEGER REFERENCES users(id), -- فارغ: التحقق عند جمع المحتوى، أو حساب موظف حُذف
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS case_procedures (
    case_id INTEGER PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    answers_json TEXT NOT NULL DEFAULT '{}',
    topic TEXT NOT NULL DEFAULT 'money_claim' CHECK (topic IN ('money_claim','enforcement','lawsuit')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
