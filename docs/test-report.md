# تقرير الاختبار

**التاريخ:** 2026-12-19 · **الأمر:** `python -m pytest -v` · **النتيجة: 64 ناجحاً، 1 متخطى، 0 فاشل.** (المتخطى: اختبار تكامل حقيقي مع Claude يعمل فقط عند توفر `ANTHROPIC_API_KEY`.)

> النتائج على البيانات التجريبية. لا ندّعي دقة أو جودة رقمية للمحتوى القانوني قبل بناء مجموعة أسئلة مرجعية يراجعها مختص وقياسها على نصوص رسمية.

## ما تغطيه الاختبارات
**الاستشهاد** (`test_citations.py`): وجود المادة، مطابقة الاقتباس، اعتماد الإصدار وحداثته، عدم الاستشهاد من مجال آخر، رفض الاقتباس المختلق والمادة غير الموجودة وما هو خارج المقاطع المسترجعة، عدم استخدام المشروعات، عدم استخدام غير المعتمد حتى الاعتماد (ومنع الاعتماد الذاتي)، استبعاد الوثائق الموقفة، «نافذة» تتطلب سنداً، الرابط الرسمي ضمن نطاق المصدر، تسجيل التدقيق دون نص القضية، ومزود «يهلوس» تُستبعد كل مخرجاته فيصرح النظام بعدم كفاية السند.

**الامتناع وسلوك المستخدم** (`test_abstention.py`): موضوع بلا وثائق، نظام غير موجود، طلب توقع الحكم (لا عبارات فوز)، محاولة تجاهل مصادر المنصة، وقائع متناقضة مع مستند، عامية وأخطاء إملائية، سؤال واحد في كل مرة وإمكانية التخطي، معلومات ناقصة، حالة عاجلة، التنبيه دائماً موجود.

**الأمن** (`test_security.py`): الوصول لقضية أو ملف أو تحليل مستخدم آخر، انتحال نوع الملف، PDF بـ JavaScript، التشفير أثناء التخزين وإخفاء البيانات الشخصية، حدود الباقة، تصعيد الصلاحيات، رمز مزور، الرابط المشترك يخفي الوقائع، تحديد المعدل، SSRF، حذف الحساب وتنزيل البيانات، ترويسات الأمان، تقسيم المواد.

**الإصدارات** (`test_versions.py`): عدم إنشاء إصدار عند ثبات البصمة، بقاء المعتمد السابق حتى اعتماد الجديد، حفظ السابق، المقارنة، التنبيه، سجل التدقيق.

**إصلاحات المراجعة** (`test_review_fixes.py`): اختبار لكل بند من 4.1 إلى 4.12 في المراجعة: منع رفع الحالة إلى «نافذ» دون تحقق رسمي، SSRF بنطاقات مخادعة وعناوين داخلية ومنافذ ومعلومات دخول، عزل المواد غير المعتمدة، دعم الادعاء بالاقتباس (النفي والأرقام والتغطية)، الوضع الصارم، موافقة المزود الخارجي، تهريب النص في الموجّه، إفصاح الرجوع للمزود الاستخراجي، فحص جاهزية النموذج، تأكيد المستندات قبل استخدامها، إخفاء أرقام القضايا والصكوك والجوازات، فصل «النص يقول» عن «تفسير المنصة»، ومصدر الأحكام. انظر [09-review-response.md](09-review-response.md).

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
tests/test_review_fixes.py::test_41_pending_article_not_public ✅
tests/test_review_fixes.py::test_41_rejected_and_disabled_not_public ✅
tests/test_review_fixes.py::test_48_compare_cannot_read_pending_article ✅
tests/test_review_fixes.py::test_42_host_matching[boe.gov.sa-True] ✅
tests/test_review_fixes.py::test_42_host_matching[laws.boe.gov.sa-True] ✅
tests/test_review_fixes.py::test_42_host_matching[LAWS.BOE.GOV.SA.-True] ✅
tests/test_review_fixes.py::test_42_host_matching[evilboe.gov.sa-False] ✅
tests/test_review_fixes.py::test_42_host_matching[boe.gov.sa.evil.com-False] ✅
tests/test_review_fixes.py::test_42_host_matching[xboe.gov.sa-False] ✅
tests/test_review_fixes.py::test_42_host_matching[None-False] ✅
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://evilboe.gov.sa/x] ✅
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[http://laws.boe.gov.sa/x] ✅
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://user:pw@laws.boe.gov.sa/x] ✅
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://laws.boe.gov.sa:8443/x] ✅
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://laws.boe.gov.sa.evil.com/x] ✅
tests/test_review_fixes.py::test_42_source_check_refuses_private_resolution ✅
tests/test_review_fixes.py::test_43_unconfirmed_document_not_used ✅
tests/test_review_fixes.py::test_44_contradicting_claim_with_valid_quote_rejected ✅
tests/test_review_fixes.py::test_44_claim_support_levels ✅
tests/test_review_fixes.py::test_45_strict_mode_blocks_demo_and_unverified ✅
tests/test_review_fixes.py::test_45_official_document_path_in_strict_mode ✅
tests/test_review_fixes.py::test_46_no_external_call_without_case_consent ✅
tests/test_review_fixes.py::test_46_consent_endpoint_requires_enabled_provider ✅
tests/test_review_fixes.py::test_prompt_markup_is_escaped ✅
tests/test_review_fixes.py::test_fallback_is_disclosed ✅
tests/test_review_fixes.py::test_47_readiness_reports_model_check ✅
tests/test_review_fixes.py::test_47_configured_model_exists ⏭️ (يتطلب مفتاح API)
tests/test_review_fixes.py::test_49_internal_approval_does_not_set_official_check ✅
tests/test_review_fixes.py::test_410_judgment_governance ✅
tests/test_review_fixes.py::test_411_more_pii_patterns ✅
tests/test_review_fixes.py::test_412_audit_does_not_store_claim_text ✅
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
```
