# دليل التشغيل والنشر

> لم يُنشر التطبيق على أي خادم. هذا الدليل لتشغيله محلياً، وللتحضير للنشر بعد موافقتك.

## 1. التشغيل محلياً
على جهازك الشخصي (ويندوز وغيره): `start.cmd` أو `python run_local.py`، وشرحه في README. ما يلي للتطوير.

ملف `.env` يقرؤه التطبيق عند التشغيل، ومتغيرات البيئة الفعلية مقدمة عليه. `PERSONAL_USE=true` يرفع حدود الباقات ولا يعمل في الإنتاج.

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.lock -r requirements-dev.txt
cp .env.example .env          # عبّئ ADMIN_EMAIL وADMIN_PASSWORD على الأقل
uvicorn app.main:app --reload --port 8000
# افتح http://localhost:8000
```
في التطوير يُولّد `JWT_SECRET` و`FILE_ENCRYPTION_KEY` عشوائياً عند كل تشغيل إن لم يُضبطا (تنتهي الجلسات عند إعادة التشغيل).

## 2. الاختبارات والفحوص (نفس ما يشغله CI)
```bash
python scripts/check_secrets.py
python -m compileall -q app scripts tests
node --check static/app.js
python -m pytest -q -rs
python scripts/run_eval.py --strict-structure
bash scripts/install_git_hooks.sh   # مرة واحدة: فحص الأسرار قبل كل commit
```

## 3. الترحيلات
```bash
python scripts/migrate.py status
python scripts/migrate.py up
python scripts/migrate.py down 004_library_governance --i-have-a-backup   # آخر ترحيل فقط، بعد نسخة احتياطية
```
الخادم يطبق الترحيلات الجديدة تلقائياً عند الإقلاع. الترحيل 004 إضافي فقط ولا يمس بيانات الإصدار الخامس.

## 4. الإنتاج (بعد موافقتك فقط)
متغيرات إلزامية: `APP_ENV=production`، `JWT_SECRET` (32+ حرفاً)، `FILE_ENCRYPTION_KEY` (Fernet)، `SEED_DEMO_DATA=false`. في الإنتاج يُفرض تلقائياً: الوضع الصارم للمصادر، وMFA لحسابات الإدارة، ومنع البيانات التجريبية.

قبل الفتح للجمهور: `OPERATOR_NAME` و`SUPPORT_EMAIL`. خلف وكيل عكسي: `FORWARDED_ALLOW_IPS` بعنوان الوكيل وحده. شغّل عملية واحدة (`--workers 1`)، فالفهرس في الذاكرة والقاعدة SQLite. القرص مشفر، لأن وصف القضايا محفوظ في القاعدة نصاً. الموانع الباقية تظهر في `launch_blockers`.

مهام يومية: `scripts/backup.py` و`scripts/purge_expired_files.py` و`scripts/collect.py recheck-held` (يُدخل ما بدأ العمل به، ثم أعد تشغيل الخادم).

اختياري: `LLM_PROVIDER=anthropic` و`ANTHROPIC_API_KEY` في مخزن أسرار الخادم، لا في المستودع ولا في الواجهة. ثم تحقق من `GET /api/admin/readiness`.

### نموذج المعنى المحلي (اختياري ومجاني)
يحسن الامتناع عن الأسئلة التي لا سند لها، ويحتاج خادماً بذاكرة 2 غ.ب فأكثر. لا يرسل شيئاً خارج الخادم، ويعمل البحث دونه. الملفات في `data/models` أو في مسار `MEANING_MODEL_DIR`.
```bash
pip install -r requirements-meaning.txt
python scripts/get_model.py
python scripts/build_meaning_index.py   # بعد كل استيراد للمكتبة
```
النتائج في [22-local-search.md](22-local-search.md).

### اختبار اتصال Claude (لم يُجرَ؛ يحتاج مفتاحك)
```bash
ANTHROPIC_API_KEY=... python -m pytest -q tests/test_review_fixes.py -k test_47_configured_model_exists -rs
```
يتحقق هذا الاختبار من أن النموذج المضبوط موجود ويستجيب. لا يكفي وحده: جرّب بعده تحليلاً واحداً بقضية تجريبية بموافقة المستخدم على الإرسال، وراجع السجل. حدود الاستهلاك: `LLM_DAILY_LIMIT_PER_USER` و`LLM_DAILY_LIMIT_TOTAL`، والاستهلاك يظهر في `GET /api/admin/llm-usage`.

Docker، الوكيل العكسي، المهام المجدولة، النسخ والاستعادة: [guides/deployment-backup.md](guides/deployment-backup.md).

## 5. خطة الانتقال إلى PostgreSQL وRedis (غير منفذة، عند الحاجة)
**متى:** عند تشغيل أكثر من نسخة خادم، أو كتابة متزامنة كثيفة، أو حاجة لنسخ احتياطي مستمر.
1. وصول الكود إلى القاعدة محصور في `app/db.py` (`q`، `q1`، `tx`)، فيُستبدل المحرك هناك.
2. نقاط التحويل: FTS5 ← `tsvector` مع إعدادات عربية أو `pg_trgm`؛ `datetime('now')` ← `now()`؛ `INTEGER PRIMARY KEY` ← `bigserial`.
3. نقل البيانات: تصدير كل جدول ثم استيراده، ومقارنة أعداد الصفوف والبصمات، وتشغيل كامل الاختبارات على PostgreSQL.
4. Redis لحد المعدل الموزع (بدلاً من الذاكرة في `security.rate_limit`) وللمهام الخلفية (OCR، تنظيف الملفات).
5. التراجع: إبقاء SQLite للقراءة حتى ثبات الانتقال.
