# دليل النشر والنسخ الاحتياطي والاستعادة

## البيئات
افصل ثلاث بيئات بقواعد بيانات ومفاتيح مختلفة: `development` و`staging` و`production` (`APP_ENV`). في `production` يرفض الخادم التشغيل دون `JWT_SECRET` (32+) و`FILE_ENCRYPTION_KEY`.

## النشر بـ Docker
```bash
docker build -t legal-advisor .
docker run -d -p 8000:8000 -v /srv/legal-data:/data --env-file .env.production legal-advisor
```
ضع أمامه وكيلاً عكسياً (Nginx/Caddy) بشهادة TLS، مع `client_max_body_size` أكبر من `MAX_UPLOAD_MB` وإعادة توجيه HTTP إلى HTTPS. يفضل استضافة البيانات داخل المملكة بعد المراجعة النظامية.

## المهام المجدولة
- يومياً: `python scripts/purge_expired_files.py`
- يومياً: `python scripts/backup.py /srv/backups` ثم نسخ الملف إلى تخزين خارجي مشفر.
- يومياً: `python scripts/collect.py recheck-held`، ثم إعادة تشغيل الخادم إن أدخل نصاً.

## النسخ الاحتياطي
`scripts/backup.py` يأخذ نسخة متسقة من SQLite أثناء التشغيل (`sqlite3.backup`) ويفحص سلامتها، ثم يحزمها مع مجلد الملفات المشفرة في `backup-<timestamp>.tar.gz`.
**مهم:** الملفات لا تُقرأ دون `FILE_ENCRYPTION_KEY`؛ احفظ المفتاح في مخزن أسرار منفصل عن النسخ.

## الاستعادة (مختبرة)
```bash
systemctl stop legal-advisor        # أو docker stop
tar -xzf backup-<timestamp>.tar.gz -C /tmp/restore
# ملفا -wal و-shm من القاعدة القديمة يفسدان القاعدة المستعادة إن بقيا بجانبها، فانقلها كلها جانباً ولا تحذفها
mkdir -p /srv/before-restore && mv $DATABASE_PATH $DATABASE_PATH-wal $DATABASE_PATH-shm /srv/before-restore/ 2>/dev/null
cp /tmp/restore/app.db $DATABASE_PATH
mv $STORAGE_DIR /srv/before-restore/files && cp -r /tmp/restore/files $STORAGE_DIR
systemctl start legal-advisor
curl -s https://<host>/api/health
```
اختبر الاستعادة شهرياً على بيئة staging.

## المراقبة والتنبيهات
لوحة الإدارة تعرض في صفحتها الأولى «تنبيهات التشغيل» من `/api/admin/alerts`: أخطاء الخادم غير المتوقعة والحسابات المقفلة خلال 24 ساعة، وخمسة رموز تحقق خاطئة فأكثر، ومساحة أقل من 1 غ.ب، ومرور 7 أيام بلا نسخة. تسجل قالب المسار ونوع الخطأ فقط، بلا بريد ولا رمز ولا نص.
هي تنبيهات داخل اللوحة ولا تُرسل بريداً ولا رسالة. قبل الإطلاق العام اربط `/api/health` بأداة مراقبة خارجية يختارها المالك.

## فصل بيئة الاختبار عن التشغيل
لكل بيئة قاعدتها ومجلدها ومفاتيحها: `DATABASE_PATH` و`STORAGE_DIR` و`JWT_SECRET` و`FILE_ENCRYPTION_KEY`، في ملف مستقل يحدده `ENV_FILE`. لا تنسخ قاعدة التشغيل إلى بيئة الاختبار، فيها قضايا المستخدمين. `APP_ENV=production` يرفض البدء بلا مفاتيح، ويمنع البيانات التجريبية، ويفرض المصادر الموثقة والتحقق بخطوتين للموظفين.
