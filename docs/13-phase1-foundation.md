# 13 — المرحلة الأولى: تثبيت بنية المشروع وجودة التطوير

**commit:** `f68f274` على فرع `dev/v6` · **التاريخ:** 2026-12-20

1. **هدف المرحلة:** جعل التطوير قابلاً لإعادة الإنتاج وآمناً: CI، اعتماديات مثبتة، فحص أسرار، سجلات لا تكشف الرموز، ترحيلات قابلة للرجوع.
2. **الحالة قبل التنفيذ:** لا CI، الاعتماديات بحدود دنيا (`>=`)، لا فحص أسرار آلي، سجل uvicorn يطبع روابط المشاركة كاملة، الترحيلات للأمام فقط. (انظر [12-baseline-audit.md](12-baseline-audit.md))
3. **الملفات التي فُحصت:** `requirements.txt`، `Dockerfile`، `app/main.py`، `app/db.py`، `app/config.py`، `app/migrations/*`، `.gitignore`، `.env.example`، كل الملفات المتتبعة (بحثاً عن أسرار).
4. **الملفات التي تغيرت وسببها:**
   | الملف | السبب |
   |---|---|
   | `.github/workflows/ci.yml` (جديد) | تشغيل فحص الأسرار والتثبيت وcompileall و`node --check` وpytest ومجموعة التقييم عند كل push وPR |
   | `scripts/check_secrets.py` (جديد) | يكشف أنماط مفاتيح Anthropic/OpenAI/AWS/GitHub والمفاتيح الخاصة والأسرار المضمنة والملفات الممنوعة (`.env`، `*.db`، `.pem`)، ولا يطبع القيمة أبداً |
   | `scripts/install_git_hooks.sh` (جديد) | خطاف pre-commit يشغل فحص الأسرار قبل كل commit |
   | `requirements.txt`، `requirements-dev.txt`، `requirements.lock` | تثبيت الإصدارات المباشرة، وقفل كامل بـ 38 حزمة |
   | `Dockerfile` | python:3.13-slim والتثبيت من القفل |
   | `app/main.py` | مرشح `RedactSecretsFilter` يحجب `/api/shared/<token>` و`token=`/`code=`/`key=` من السجلات |
   | `app/db.py`، `scripts/migrate.py`، `app/migrations/down/*` | تراجع عن آخر ترحيل (`status`/`up`/`down --i-have-a-backup`) |
   | `app/migrations/004_library_governance.sql` | أعمدة وجداول إضافية فقط (غير مدمر) لحوكمة المكتبة والمراجعة والاستهلاك وMFA |
   | `tests/test_ops.py` (جديد) | 9 اختبارات |
5. **ما نُفذ فعلياً:** كل ما سبق، مع تثبيت خطاف pre-commit محلياً (يطبع «لا أسرار محتملة.» عند كل commit في هذا الفرع).
6. **ما لم يُنفذ وسببه:** تشغيل CI على GitHub نفسه لم يُتحقق منه بعد (يعتمد على رفع الفرع وصلاحية workflows)؛ PostgreSQL/Redis لم تُضف لعدم وجود حاجة تشغيلية مثبتة، وخطة الانتقال في [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).
7. **الاختبارات المضافة:** فحص الأسرار يكشف مفتاحاً مزروعاً ولا يطبعه؛ المستودع نظيف؛ حجب الرموز في السجل؛ تطبيق وتراجع ترحيل 004 مع بقاء البيانات؛ التراجع يرفض غير آخر ترحيل؛ القفل يغطي المتطلبات المباشرة؛ فشل المزود الخارجي يعود للاستخراجي.
8. **الأوامر:** `python scripts/check_secrets.py` · `python -m pytest -q -rs` · `python -m compileall -q app scripts tests` · `node --check static/app.js` · `pip install --dry-run -r requirements.lock`
9. **النتائج:** 117 ناجحة، 1 متخطى. الفحوص الأخرى سليمة.
10. **المتخطى والتحذيرات:** اختبار تكاملي واحد يتطلب `ANTHROPIC_API_KEY`.
11. **المخاطر المتبقية:** حدّ المعدل في الذاكرة (لا يصلح لعدة نسخ خادم)؛ SQLite لكتابة متزامنة كثيفة.
12. **المطلوب من صاحب المشروع:** لا شيء لإكمال هذه المرحلة. اختيارياً: إنشاء وسم `v5` من GitHub (تعذر رفعه من بيئة العمل).
13. **الخطوة التالية:** المرحلة الثانية.
