# توثيق API

التوثيق التفاعلي الكامل (المخططات والأمثلة) متاح أثناء التشغيل على `/api/docs`، والمواصفة على `/api/openapi.json`.

المصادقة: `Authorization: Bearer <token>` من `/api/auth/login` أو `/api/auth/register`. الأخطاء تعاد بصيغة `{"detail": "رسالة عربية"}`.

| الطريقة | المسار | المجموعة |
|---|---|---|
| POST | `/api/auth/register` | الحساب |
| POST | `/api/auth/login` | الحساب |
| GET | `/api/me` | الحساب |
| POST | `/api/me/delete` | الحساب (يطلب كلمة المرور) |
| POST | `/api/me/password` | الحساب |
| POST | `/api/me/logout-all` | الحساب |
| POST | `/api/me/mfa/setup` | الحساب |
| POST | `/api/me/mfa/enable` | الحساب |
| POST | `/api/me/mfa/disable` | الحساب |
| POST | `/api/me/mfa/recovery-codes` | الحساب |
| PUT | `/api/me/interests` | الحساب |
| GET | `/api/me/export` | الحساب |
| GET | `/api/meta` | المكتبة والمحتوى العام |
| GET | `/api/domains` | المكتبة والمحتوى العام |
| GET | `/api/glossary` | المكتبة والمحتوى العام |
| GET | `/api/authorities` | المكتبة والمحتوى العام |
| GET | `/api/plans` | المكتبة والمحتوى العام |
| GET | `/api/sources` | المكتبة والمحتوى العام |
| GET | `/api/library/search` | المكتبة والمحتوى العام |
| GET | `/api/services` | دليل الخدمات والإجراءات |
| GET | `/api/services/undocumented` | ما لم نوثقه، مع جهته الرسمية. لا خطوات فيه |
| GET | `/api/services/{code}` | دليل الخدمات والإجراءات |
| POST | `/api/services/ask` | دليل الخدمات والإجراءات |
| GET | `/api/cases/{case_id}/procedure` | دليل الخدمات والإجراءات |
| PUT | `/api/cases/{case_id}/procedure` | دليل الخدمات والإجراءات |
| GET | `/api/admin/services/{code}` | الخدمة كاملة ولو سُجل تغيّرها، ليقارنها الموظف بالصفحة الرسمية (`sources.manage`) |
| POST | `/api/admin/services/{code}/check` | دليل الخدمات والإجراءات |
| GET | `/api/library/documents` | المكتبة والمحتوى العام |
| GET | `/api/library/documents/{doc_id}` | المكتبة والمحتوى العام |
| GET | `/api/library/documents/{doc_id}/diff` | المكتبة والمحتوى العام |
| GET | `/api/library/articles/{article_id}` | المكتبة والمحتوى العام |
| GET | `/api/judgments` | المكتبة والمحتوى العام |
| GET | `/api/judgments/{jid}` | المكتبة والمحتوى العام |
| POST | `/api/compare/texts` | المكتبة والمحتوى العام |
| POST | `/api/compare/judgments` | المكتبة والمحتوى العام |
| GET | `/api/alerts` | المكتبة والمحتوى العام |
| GET | `/api/cases` | القضايا والتحليل |
| POST | `/api/cases` | القضايا والتحليل |
| GET | `/api/cases/{case_id}` | القضايا والتحليل |
| DELETE | `/api/cases/{case_id}` | القضايا والتحليل |
| POST | `/api/cases/{case_id}/answers` | القضايا والتحليل |
| POST | `/api/cases/{case_id}/skip-questions` | القضايا والتحليل |
| POST | `/api/cases/{case_id}/files` | القضايا والتحليل |
| GET | `/api/files/{file_id}` | القضايا والتحليل |
| DELETE | `/api/files/{file_id}` | القضايا والتحليل |
| POST | `/api/files/{file_id}/confirm` | القضايا والتحليل |
| GET | `/api/files/{file_id}/flags` | القضايا والتحليل |
| POST | `/api/cases/{case_id}/analyze` | القضايا والتحليل |
| GET | `/api/analyses/{aid}` | القضايا والتحليل |
| GET | `/api/reports` | القضايا والتحليل |
| POST | `/api/analyses/{aid}/notes` | القضايا والتحليل |
| POST | `/api/analyses/{aid}/citation-reports` | القضايا والتحليل |
| POST | `/api/analyses/{aid}/share` | القضايا والتحليل |
| DELETE | `/api/analyses/{aid}/share` | القضايا والتحليل |
| POST | `/api/cases/{case_id}/consent` | القضايا والتحليل |
| POST | `/api/cases/{case_id}/role` | القضايا والتحليل |
| GET | `/api/shared/{token}` | القضايا والتحليل |
| GET | `/api/admin/sources` | الإدارة |
| POST | `/api/admin/sources` | الإدارة |
| PATCH | `/api/admin/sources/{sid}` | الإدارة |
| POST | `/api/admin/sources/{sid}/check` | الإدارة |
| POST | `/api/admin/documents` | الإدارة |
| GET | `/api/admin/documents` | الإدارة |
| POST | `/api/admin/documents/upload` | الإدارة |
| POST | `/api/admin/documents/{doc_id}/versions` | الإدارة |
| POST | `/api/admin/versions/{vid}/review` | الإدارة |
| GET | `/api/admin/review-queue` | الإدارة |
| PATCH | `/api/admin/documents/{doc_id}` | الإدارة |
| POST | `/api/admin/documents/{doc_id}/links` | الإدارة |
| GET | `/api/admin/judgments` | الإدارة |
| POST | `/api/admin/judgments` | الإدارة |
| POST | `/api/admin/judgments/{jid}/review` | الإدارة |
| GET | `/api/admin/citation-reports` | الإدارة |
| POST | `/api/admin/citation-reports/{rid}` | الإدارة |
| GET | `/api/admin/answer-audit` | الإدارة |
| GET | `/api/admin/audit-log` | الإدارة |
| GET | `/api/admin/stats` | الإدارة |
| GET | `/api/admin/users` | الإدارة |
| PATCH | `/api/admin/users/{uid}` | الإدارة |
| POST | `/api/admin/organizations` | الإدارة |
| PATCH | `/api/admin/plans/{code}` | الإدارة |
| POST | `/api/admin/domains` | الإدارة |
| POST | `/api/admin/users/{uid}/reset-password` | الإدارة |
| GET | `/api/admin/readiness` | الإدارة |
| GET | `/api/admin/alerts` | تنبيهات التشغيل خلال 24 ساعة (سجل التدقيق) |
| POST | `/api/feedback/preview`، `/api/feedback` | مستخدم مسجل، و`PILOT_MODE` مفعّل |
| GET, DELETE | `/api/admin/pilot`، `/api/admin/pilot.csv`، `/api/admin/pilot/{id}` | الإدارة |
| GET | `/api/admin/library-status` | الإدارة |
| GET | `/api/admin/llm-usage` | الإدارة |
| GET | `/api/admin/explanations` | الإدارة |
| POST | `/api/admin/explanations/{eid}` | الإدارة |
| GET | `/api/admin/versions/{vid}` | الإدارة |
| GET | `/api/admin/versions/{vid}/original` | الإدارة |
| POST | `/api/admin/versions/{vid}/extraction` | الإدارة |
| POST | `/api/admin/documents/{doc_id}/official-check` | الإدارة |
| GET | `/api/health` |  |

**تنبيه التعديلات:** نتائج البحث والاستشهادات تحمل `newer`، والوثيقة `newer` لكل مادة و`newer_added` و`newer_document`، والتحليل `newer_notice`. فيها ما صدر ولم يدخل النص، ونصه الرسمي ورابطه.

## الحصر المرحلي وجمع المصادر (المرحلة الأولى)
| الطريقة | المسار | الصلاحية | الوصف |
|---|---|---|---|
| GET | `/api/admin/collection-status` | content.edit | أرقام فعلية: الجهات، الأهداف، التغطية لكل قطاع، النواقص، الإخفاقات |
| GET | `/api/admin/collection-attempts?limit=` | content.edit | سجل محاولات الوصول والتنزيل والاستخراج |
| POST | `/api/admin/collection/check-sources` | sources.manage | محاولة وصول فعلية لكل جهة |
| POST | `/api/admin/collection/targets/{id}/fetch` | sources.manage | تنزيل وثيقة مستهدفة (بعد robots.txt)؛ النتيجة قيد المراجعة دائماً |

