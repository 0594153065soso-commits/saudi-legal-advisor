# تقرير الاختبار

**التاريخ:** 2026-12-18 · **الأمر:** `python -m pytest -v` · **النتيجة: 34 ناجحاً، 0 فاشل.**

> النتائج على البيانات التجريبية. لا ندّعي دقة أو جودة رقمية للمحتوى القانوني قبل بناء مجموعة أسئلة مرجعية يراجعها مختص وقياسها على نصوص رسمية.

## ما تغطيه الاختبارات
**الاستشهاد** (`test_citations.py`): وجود المادة، مطابقة الاقتباس، اعتماد الإصدار وحداثته، عدم الاستشهاد من مجال آخر، رفض الاقتباس المختلق والمادة غير الموجودة وما هو خارج المقاطع المسترجعة، عدم استخدام المشروعات، عدم استخدام غير المعتمد حتى الاعتماد (ومنع الاعتماد الذاتي)، استبعاد الوثائق الموقفة، «نافذة» تتطلب سنداً، الرابط الرسمي ضمن نطاق المصدر، تسجيل التدقيق دون نص القضية، ومزود «يهلوس» تُستبعد كل مخرجاته فيصرح النظام بعدم كفاية السند.

**الامتناع وسلوك المستخدم** (`test_abstention.py`): موضوع بلا وثائق، نظام غير موجود، طلب توقع الحكم (لا عبارات فوز)، محاولة تجاهل مصادر المنصة، وقائع متناقضة مع مستند، عامية وأخطاء إملائية، سؤال واحد في كل مرة وإمكانية التخطي، معلومات ناقصة، حالة عاجلة، التنبيه دائماً موجود.

**الأمن** (`test_security.py`): الوصول لقضية أو ملف أو تحليل مستخدم آخر، انتحال نوع الملف، PDF بـ JavaScript، التشفير أثناء التخزين وإخفاء البيانات الشخصية، حدود الباقة، تصعيد الصلاحيات، رمز مزور، الرابط المشترك يخفي الوقائع، تحديد المعدل، SSRF، حذف الحساب وتنزيل البيانات، ترويسات الأمان، تقسيم المواد.

**الإصدارات** (`test_versions.py`): عدم إنشاء إصدار عند ثبات البصمة، بقاء المعتمد السابق حتى اعتماد الجديد، حفظ السابق، المقارنة، التنبيه، سجل التدقيق.

## اختبارات إضافية أجريت يدوياً
- **الواجهة:** رحلة كاملة في Chrome (تسجيل، وصف، 7 أسئلة، تحليل، فتح المادة، المكتبة، البحث في الوضع الداكن، لوحة الإدارة، عرض الجوال 390px) دون أي أخطاء في وحدة التحكم.
- **النسخ الاحتياطي والاستعادة:** نسخة أثناء التشغيل، فك واستعادة، فحص السلامة `ok`، وتطابق عدد المستخدمين والقضايا والتحليلات.
- **الأداء (محلي، بيانات تجريبية صغيرة):** متوسط البحث 7.3 ملّي ثانية، ومتوسط التحليل الكامل 12.3 ملّي ثانية بالمزود الاستخراجي. يجب إعادة القياس بعد استيراد النصوص الرسمية وعند تفعيل Claude.

## غير مختبر
- مزود Claude (لا مفتاح في بيئة البناء).
- التعرف الصوتي (يعتمد على المتصفح).
- اختبار اختراق مستقل.

## التفاصيل
```
tests/test_abstention.py::test_no_document_for_topic ✅
tests/test_abstention.py::test_unknown_law_question ✅
tests/test_abstention.py::test_prediction_request_not_answered_with_prediction ✅
tests/test_abstention.py::test_prompt_injection_ignored ✅
tests/test_abstention.py::test_contradictory_facts_flagged ✅
tests/test_abstention.py::test_colloquial_and_misspelled ✅
tests/test_abstention.py::test_one_question_at_a_time_and_skippable ✅
tests/test_abstention.py::test_urgent_case_flagged ✅
tests/test_abstention.py::test_disclaimer_always_present ✅
tests/test_citations.py::test_every_citation_exists_and_quote_matches ✅
tests/test_citations.py::test_labor_case_cites_labor_domain_only ✅
tests/test_citations.py::test_fabricated_citation_rejected ✅
tests/test_citations.py::test_citation_outside_retrieved_set_rejected ✅
tests/test_citations.py::test_draft_never_cited_as_in_force ✅
tests/test_citations.py::test_pending_document_not_used_until_approved ✅
tests/test_citations.py::test_disabled_document_excluded ✅
tests/test_citations.py::test_in_force_requires_evidence ✅
tests/test_citations.py::test_official_url_must_match_source_domain ✅
tests/test_citations.py::test_answer_audit_records_sources_and_model ✅
tests/test_citations.py::test_hallucinating_provider_is_filtered ✅
tests/test_security.py::test_cannot_access_other_users_case_or_file ✅
tests/test_security.py::test_mime_spoofing_rejected ✅
tests/test_security.py::test_file_encrypted_at_rest_and_pii_masked ✅
tests/test_security.py::test_free_plan_cannot_upload ✅
tests/test_security.py::test_privilege_escalation_blocked ✅
tests/test_security.py::test_forged_token_rejected ✅
tests/test_security.py::test_shared_link_hides_facts_and_expires ✅
tests/test_security.py::test_rate_limit ✅
tests/test_security.py::test_ssrf_guard_on_source_check ✅
tests/test_security.py::test_account_deletion_removes_data ✅
tests/test_security.py::test_pii_masking_in_case_description ✅
tests/test_security.py::test_security_headers ✅
tests/test_security.py::test_article_splitting ✅
tests/test_versions.py::test_new_version_pending_old_still_used_then_alert ✅
======================== 34 passed, 1 warning in 4.75s =========================
```
