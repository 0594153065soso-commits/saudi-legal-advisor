"""الإعدادات من متغيرات البيئة فقط. لا أسرار داخل الكود."""
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env_file(path: Path) -> None:
    """يقرأ ملف .env إن وُجد. متغيرات البيئة الفعلية مقدمة عليه، والقيمة الفارغة تُترك للافتراضي."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, sep, value = line.partition("=")
        name, value = name.strip().removeprefix("export ").strip(), value.strip()
        if not sep or not name or name.startswith("#"):
            continue
        if value[:1] in ("'", '"') and value.find(value[0], 1) > 0:
            value = value[1:value.index(value[0], 1)]
        else:
            value = "" if value.startswith("#") else re.split(r"\s#", value, maxsplit=1)[0].strip()
        if value:
            os.environ.setdefault(name, value)


load_env_file(Path(os.environ.get("ENV_FILE", BASE_DIR / ".env")))

TERMS_VERSION = "2026-12-30"  # يُسجل مع كل حساب جديد. غيّره عند تغيير نص الشروط أو الخصوصية في static/app.js


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


@dataclass
class Settings:
    env: str = field(default_factory=lambda: _env("APP_ENV", "development"))
    db_path: str = field(default_factory=lambda: _env("DATABASE_PATH", str(BASE_DIR / "data" / "app.db")))
    storage_dir: str = field(default_factory=lambda: _env("STORAGE_DIR", str(BASE_DIR / "data" / "files")))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET") or "")
    file_encryption_key: str = field(default_factory=lambda: _env("FILE_ENCRYPTION_KEY") or "")
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "extractive"))  # extractive | anthropic
    anthropic_api_key: str | None = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-sonnet-5-5"))
    max_upload_mb: int = field(default_factory=lambda: int(_env("MAX_UPLOAD_MB", "10")))
    file_retention_days: int = field(default_factory=lambda: int(_env("FILE_RETENTION_DAYS", "90")))
    rate_limit_per_minute: int = field(default_factory=lambda: int(_env("RATE_LIMIT_PER_MINUTE", "60")))
    # memory: لكل عملية (نسخة واحدة) · db: مشترك بين العمليات على الخادم نفسه عبر قاعدة البيانات
    rate_limit_backend: str = field(default_factory=lambda: _env("RATE_LIMIT_BACKEND", "memory"))
    seed_demo_data: bool = field(default_factory=lambda: _env("SEED_DEMO_DATA", "true").lower() == "true")
    admin_email: str | None = field(default_factory=lambda: _env("ADMIN_EMAIL"))
    admin_password: str | None = field(default_factory=lambda: _env("ADMIN_PASSWORD"))
    # الوضع الصارم: لا تُستخدم في الإجابات إلا وثائق لها مصدر رسمي نشط وحالة نظامية موثقة. إلزامي في الإنتاج.
    strict_sources: bool = field(default_factory=lambda: _env("STRICT_SOURCES", "false").lower() == "true")
    llm_timeout_seconds: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT_SECONDS", "45")))
    llm_daily_limit_per_user: int = field(default_factory=lambda: int(_env("LLM_DAILY_LIMIT_PER_USER", "20")))
    llm_daily_limit_total: int = field(default_factory=lambda: int(_env("LLM_DAILY_LIMIT_TOTAL", "500")))
    # التحقق بخطوتين إلزامي لأدوار الإدارة والمحتوى في الإنتاج (يمكن فرضه في غيره بالمتغير)
    require_mfa_for_staff: bool = field(default_factory=lambda: _env("REQUIRE_MFA_FOR_STAFF", "true" if _env("APP_ENV", "development") == "production" else "false").lower() == "true")
    # سياسة الاعتماد (قرار المالك D1): off = مراجع بشري فقط · official_source = اعتماد آلي لما يُجمع من مصدر حكومي رسمي
    # بعد اجتياز فحوص آلية صارمة، مع وسمه صراحة بأنه لم يراجعه محامٍ. لا يشمل أي إدخال يدوي أو رفع ملف.
    auto_approval_policy: str = field(default_factory=lambda: _env("AUTO_APPROVAL_POLICY", "official_source"))
    # نموذج المعنى المحلي المجاني (اختياري): scripts/get_model.py
    meaning_model_dir: str = field(default_factory=lambda: _env("MEANING_MODEL_DIR", str(BASE_DIR / "data" / "models" / "multilingual-e5-base")))
    # جهاز صاحبه وحده: بلا حدود باقات. لا يعمل في الإنتاج
    personal_use: bool = field(default_factory=lambda: _env("PERSONAL_USE", "false").lower() == "true")
    # صفحة توثيق API تحمّل ملفاتها من شبكة خارجية، فتُغلق في الاستخدام الشخصي وفي الإنتاج
    api_docs: bool = field(default_factory=lambda: _env("API_DOCS", "false" if _env("PERSONAL_USE", "false").lower() == "true" or _env("APP_ENV") == "production" else "true").lower() == "true")
    warm_up: bool = field(default_factory=lambda: _env("WARM_UP", "true" if _env("APP_ENV") == "production" else "false").lower() == "true")
    # تظهر في الشروط والخصوصية والتذييل: من يشغّل المنصة وكيف يُراسل. فارغة = يظهر أنها غير محددة ويمنعها فحص الجاهزية
    operator_name: str = field(default_factory=lambda: (_env("OPERATOR_NAME") or "").strip())
    support_email: str = field(default_factory=lambda: (_env("SUPPORT_EMAIL") or "").strip())
    # التجربة المحدودة: التسجيل برمز دعوة وحتى عدد محدد، ويظهر للمستخدم تقييم النتائج. بلا رمز مضبوط يبقى التسجيل مغلقاً
    pilot_mode: bool = field(default_factory=lambda: _env("PILOT_MODE", "false").lower() == "true")
    pilot_invite_code: str = field(default_factory=lambda: (_env("PILOT_INVITE_CODE") or "").strip())
    pilot_max_users: int = field(default_factory=lambda: int(_env("PILOT_MAX_USERS", "20")))
    min_retrieval_score: float = field(default_factory=lambda: float(_env("MIN_RETRIEVAL_SCORE", "0.08")))

    def __post_init__(self):
        if self.env == "production":
            if len(self.jwt_secret) < 32 or not self.file_encryption_key:
                raise RuntimeError("JWT_SECRET (32+ حرفاً) و FILE_ENCRYPTION_KEY مطلوبة في بيئة الإنتاج")
        if self.env == "production":
            self.strict_sources = True
            self.personal_use = False
            self.seed_demo_data = False  # لا بيانات تجريبية في الإنتاج
        if not self.jwt_secret:
            # مفتاح مؤقت لكل تشغيل في التطوير فقط
            self.jwt_secret = secrets.token_urlsafe(48)
        if not self.file_encryption_key:
            from cryptography.fernet import Fernet
            self.file_encryption_key = Fernet.generate_key().decode()


settings = Settings()
