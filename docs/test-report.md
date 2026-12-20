# تقرير الاختبار

**التاريخ:** 2026-12-20 (الإصدار 0.6.0، فرع `dev/v6`) · **الأمر:** `python -m pytest -q -rs` · **النتيجة: 151 ناجحاً، 1 متخطى، 0 فاشل، 0 تحذيرات.** (الإصدار الخامس: 108 ناجحاً، 1 متخطى.) (المتخطى: اختبار تكامل حقيقي مع Claude يعمل فقط عند توفر `ANTHROPIC_API_KEY`.)

> النتائج على البيانات التجريبية. لا ندّعي دقة أو جودة رقمية للمحتوى القانوني قبل بناء مجموعة أسئلة مرجعية يراجعها مختص وقياسها على نصوص رسمية.

## ما تغطيه الاختبارات
**الاستشهاد** (`test_citations.py`): وجود المادة، مطابقة الاقتباس، اعتماد الإصدار وحداثته، عدم الاستشهاد من مجال آخر، رفض الاقتباس المختلق والمادة غير الموجودة وما هو خارج المقاطع المسترجعة، عدم استخدام المشروعات، عدم استخدام غير المعتمد حتى الاعتماد (ومنع الاعتماد الذاتي)، استبعاد الوثائق الموقفة، «نافذة» تتطلب سنداً، الرابط الرسمي ضمن نطاق المصدر، تسجيل التدقيق دون نص القضية، ومزود «يهلوس» تُستبعد كل مخرجاته فيصرح النظام بعدم كفاية السند.

**الامتناع وسلوك المستخدم** (`test_abstention.py`): موضوع بلا وثائق، نظام غير موجود، طلب توقع الحكم (لا عبارات فوز)، محاولة تجاهل مصادر المنصة، وقائع متناقضة مع مستند، عامية وأخطاء إملائية، سؤال واحد في كل مرة وإمكانية التخطي، معلومات ناقصة، حالة عاجلة، التنبيه دائماً موجود.

**الأمن** (`test_security.py`): الوصول لقضية أو ملف أو تحليل مستخدم آخر، انتحال نوع الملف، PDF بـ JavaScript، التشفير أثناء التخزين وإخفاء البيانات الشخصية، حدود الباقة، تصعيد الصلاحيات، رمز مزور، الرابط المشترك يخفي الوقائع، تحديد المعدل، SSRF، حذف الحساب وتنزيل البيانات، ترويسات الأمان، تقسيم المواد.

**الإصدارات** (`test_versions.py`): عدم إنشاء إصدار عند ثبات البصمة، بقاء المعتمد السابق حتى اعتماد الجديد، حفظ السابق، المقارنة، التنبيه، سجل التدقيق.

**إصلاحات المراجعة** (`test_review_fixes.py`): اختبار لكل بند من 4.1 إلى 4.12 في المراجعة: منع رفع الحالة إلى «نافذ» دون تحقق رسمي، SSRF بنطاقات مخادعة وعناوين داخلية ومنافذ ومعلومات دخول، عزل المواد غير المعتمدة، دعم الادعاء بالاقتباس (النفي والأرقام والتغطية)، الوضع الصارم، موافقة المزود الخارجي، تهريب النص في الموجّه، إفصاح الرجوع للمزود الاستخراجي، فحص جاهزية النموذج، تأكيد المستندات قبل استخدامها، إخفاء أرقام القضايا والصكوك والجوازات، فصل «النص يقول» عن «تفسير المنصة»، ومصدر الأحكام. انظر [09-review-response.md](09-review-response.md).

**صفة المستخدم وإسناد الأطراف** (`test_party_roles.py`): سؤال الصفة أولاً وعدم افتراضها، تبادل الحقوق عند تبديل الصفة للقضية نفسها، الصفة الصريحة وتغييرها، الإسناد بالصيغ الصريحة فقط، رفض مزود ينسب الحكم لطرف خاطئ، رفض ادعاءات متشابهة لفظياً تسقط شرطاً أو تبدل الطرف أو تحول الحق إلى التزام، و«لا أعرف» ليست نفياً. انظر [10-review-3-response.md](10-review-3-response.md).

**الشروط وتغيير المعنى** (`test_claim_conditions.py`): الحالات الثلاث في تقرير الإصدار الرابع بنصها، واختبار سلبي لكل نوع تغيير (طرف الشرط، وسيلة الإشعار، الشخص داخل الحكم، حذف قيد، المدة، الاستثناء، إضافة واقعة، الترتيب، أداة القيد، الاقتباس المقتطع)، وتسجيل صفة كل تحليل. انظر [11-review-4-response.md](11-review-4-response.md).

**حوكمة المكتبة** (`test_library_model.py`): حفظ الأصل مشفراً وبصمته ورفضه بعد العبث، منع الاعتماد قبل جودة استخراج «جيدة»، أرقام المكتبة الفعلية. انظر [14](14-phase2-library-governance.md).

**مراجعة الشروح** (`test_explanation_review.py`): لا شرح حر قبل المراجعة البشرية، قبول/تعديل/رفض، الرفض الآلي للتناقض الصريح، أثر المعلومات الناقصة، صيغ حقن التعليمات، تشغيل مجموعة التقييم كاملة، رقم نسخة التقرير. انظر [15](15-phase3-analysis-governance.md).

**صمود المزود** (`test_llm_resilience.py`): المهلة والانقطاع وJSON غير الصالح، رفض المادة والاقتباس المختلقين، المفتاح لا يظهر في الأخطاء، سجل استهلاك بلا محتوى، الحدود اليومية. انظر [16](16-phase4-llm-resilience.md).

**التحقق بخطوتين** (`test_mfa.py`): متجه RFC 6238، نافذة الوقت وإعادة الاستخدام، الدخول بالرمز، التعطيل، فرضه على الإدارة دون المستخدم النهائي. انظر [17](17-phase5-mfa-and-reports.md).

**التشغيل** (`test_ops.py`): فحص الأسرار، حجب الرموز من السجلات، تطبيق الترحيل والتراجع عنه، قفل الاعتماديات. انظر [13](13-phase1-foundation.md).

**مجموعة التقييم** (`scripts/run_eval.py`): 20/20 اجتياز هيكلي، [eval/RESULTS.md](../eval/RESULTS.md). ليست دليلاً على الصحة القانونية.

## اختبارات إضافية أجريت يدوياً
- **الواجهة (2026-12-20):** مسار التحقق بخطوتين في Chromium آلي (إعداد السر، التفعيل، الدخول بالرمز): 0 أخطاء في وحدة التحكم.
- **الواجهة (2026-12-19):** رحلة سؤال الصفة والتحليل بصفتين وقضية بلا صفة على حاسب 1280px ومحاكاة iPhone 13 وPixel 7: 0 أخطاء في وحدة التحكم و0 تمرير أفقي؛ وُجد وأُصلح ظهور «null» في صناديق الصفحة.
- **الواجهة (2026-12-18):** رحلة كاملة في Chrome (تسجيل، وصف، 7 أسئلة، تحليل، فتح المادة، المكتبة، البحث في الوضع الداكن، لوحة الإدارة، عرض الجوال 390px) دون أي أخطاء في وحدة التحكم.
- **النسخ الاحتياطي والاستعادة:** نسخة أثناء التشغيل، فك واستعادة، فحص السلامة `ok`، وتطابق عدد المستخدمين والقضايا والتحليلات.
- **الأداء (محلي، بيانات تجريبية صغيرة):** متوسط البحث 7.3 ملّي ثانية، ومتوسط التحليل الكامل 12.3 ملّي ثانية بالمزود الاستخراجي. يجب إعادة القياس بعد استيراد النصوص الرسمية وعند تفعيل Claude.

## غير مختبر
- مزود Claude (لا مفتاح في بيئة البناء).
- أجهزة جوال فعلية (نُفذت محاكاة فقط).
- التعرف الصوتي (يعتمد على المتصفح).
- اختبار اختراق مستقل.

## التفاصيل
```
tests/test_abstention.py::test_no_document_for_topic PASSED              [  0%]
tests/test_abstention.py::test_unknown_law_question PASSED               [  1%]
tests/test_abstention.py::test_prediction_request_not_answered_with_prediction PASSED [  2%]
tests/test_abstention.py::test_prompt_injection_ignored PASSED           [  3%]
tests/test_abstention.py::test_contradictory_facts_flagged PASSED        [  4%]
tests/test_abstention.py::test_colloquial_and_misspelled PASSED          [  5%]
tests/test_abstention.py::test_one_question_at_a_time_and_skippable PASSED [  6%]
tests/test_abstention.py::test_urgent_case_flagged PASSED                [  7%]
tests/test_abstention.py::test_disclaimer_always_present PASSED          [  8%]
tests/test_citations.py::test_every_citation_exists_and_quote_matches PASSED [  9%]
tests/test_citations.py::test_labor_case_cites_labor_domain_only PASSED  [ 10%]
tests/test_citations.py::test_fabricated_citation_rejected PASSED        [ 11%]
tests/test_citations.py::test_citation_outside_retrieved_set_rejected PASSED [ 11%]
tests/test_citations.py::test_draft_never_cited_as_in_force PASSED       [ 12%]
tests/test_citations.py::test_pending_document_not_used_until_approved PASSED [ 13%]
tests/test_citations.py::test_disabled_document_excluded PASSED          [ 14%]
tests/test_citations.py::test_in_force_requires_evidence PASSED          [ 15%]
tests/test_citations.py::test_official_url_must_match_source_domain PASSED [ 16%]
tests/test_citations.py::test_answer_audit_records_sources_and_model PASSED [ 17%]
tests/test_citations.py::test_hallucinating_provider_is_filtered PASSED  [ 18%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0624\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-real_estate-\u0637\u0631\u0641] PASSED [ 19%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0634\u0641\u0647\u064a\u0627\u064b-\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-real_estate-\u0634\u0641\u0647\u064a\u0627] PASSED [ 20%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u064a\u0644\u062a\u0632\u0645 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0628\u062f\u0641\u0639 \u0623\u062c\u0631 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0641\u064a \u0645\u0648\u0639\u062f\u0647-\u064a\u0644\u062a\u0632\u0645 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0628\u062f\u0641\u0639 \u0623\u062c\u0631 \u0627\u0644\u0639\u0627\u0645\u0644 \u0641\u064a \u0645\u0648\u0639\u062f\u0647-labor-\u0637\u0631\u0641] PASSED [ 21%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647-\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-real_estate-\u0643\u062a\u0627\u0628\u0647] PASSED [ 22%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u0648\u0639\u0644\u0649 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0623\u0646 \u064a\u0634\u0639\u0631 \u0627\u0644\u0639\u0627\u0645\u0644 \u0642\u0628\u0644 \u0627\u0644\u0625\u0646\u0647\u0627\u0621 \u0628\u0645\u062f\u0629 \u0642\u0635\u064a\u0631\u0629-\u0648\u0639\u0644\u0649 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0623\u0646 \u064a\u0634\u0639\u0631 \u0627\u0644\u0639\u0627\u0645\u0644 \u0643\u062a\u0627\u0628\u0629 \u0642\u0628\u0644 \u0627\u0644\u0625\u0646\u0647\u0627\u0621 \u0628\u0645\u062f\u0629 \u0645\u0639\u0642\u0648\u0644\u0629-labor-] PASSED [ 22%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u0644\u0627 \u064a\u062c\u0648\u0632 \u0644\u0644\u0645\u0624\u062c\u0631 \u0625\u062e\u0644\u0627\u0621 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0642\u0628\u0644 \u0627\u0646\u062a\u0647\u0627\u0621 \u0645\u062f\u0629 \u0627\u0644\u0639\u0642\u062f-\u0644\u0627 \u064a\u062c\u0648\u0632 \u0644\u0644\u0645\u0624\u062c\u0631 \u0625\u062e\u0644\u0627\u0621 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0642\u0628\u0644 \u0627\u0646\u062a\u0647\u0627\u0621 \u0645\u062f\u0629 \u0627\u0644\u0639\u0642\u062f \u0625\u0644\u0627 \u0641\u064a \u0627\u0644\u062d\u0627\u0644\u0627\u062a \u0627\u0644\u062a\u064a \u064a\u0646\u0635 \u0639\u0644\u064a\u0647\u0627 \u0627\u0644\u0639\u0642\u062f \u0623\u0648 \u0627\u0644\u0646\u0638\u0627\u0645-real_estate-\u0634\u0631\u0637] PASSED [ 23%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629 \u0648\u062f\u0648\u0646 \u0645\u0647\u0644\u0629-\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-real_estate-\u062f\u0648\u0646] PASSED [ 24%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629-\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-real_estate-\u062a\u0631\u062a\u064a\u0628] PASSED [ 25%]
tests/test_claim_conditions.py::test_changed_meaning_never_supported[\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u062e\u0644\u0627\u0644 \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u062f\u0641\u0639 \u0627\u0644\u0623\u062c\u0631\u0629 \u0628\u0639\u062f \u0625\u0634\u0639\u0627\u0631\u0647 \u0643\u062a\u0627\u0628\u0629-real_estate-] PASSED [ 26%]
tests/test_claim_conditions.py::test_verbatim_whole_ruling_is_the_only_supported_form PASSED [ 27%]
tests/test_claim_conditions.py::test_paraphrase_is_unverified_not_supported PASSED [ 28%]
tests/test_claim_conditions.py::test_truncated_quote_dropping_condition_rejected PASSED [ 29%]
tests/test_claim_conditions.py::test_provider_with_changed_condition_shows_nothing_as_supported PASSED [ 30%]
tests/test_claim_conditions.py::test_analysis_records_role_and_warns_after_change PASSED [ 31%]
tests/test_party_roles.py::test_role_is_asked_first_with_options PASSED  [ 32%]
tests/test_party_roles.py::test_role_not_assumed_when_skipped PASSED     [ 33%]
tests/test_party_roles.py::test_same_facts_opposite_roles_swap_positions PASSED [ 33%]
tests/test_party_roles.py::test_real_estate_landlord_gets_landlord_rights PASSED [ 34%]
tests/test_party_roles.py::test_explicit_first_person_role_detected_and_changeable PASSED [ 35%]
tests/test_party_roles.py::test_detect_stated_role[\u0623\u0646\u0627 \u0639\u0627\u0645\u0644 \u0641\u064a \u0634\u0631\u0643\u0629 \u0648\u0641\u0635\u0644\u0648\u0646\u064a-labor-worker] PASSED [ 36%]
tests/test_party_roles.py::test_detect_stated_role[\u0628\u0635\u0641\u062a\u064a \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0639\u0646\u062f\u064a \u0639\u0627\u0645\u0644 \u063a\u0627\u0626\u0628-labor-employer] PASSED [ 37%]
tests/test_party_roles.py::test_detect_stated_role[\u0627\u0646\u0627 \u0645\u0633\u062a\u0623\u062c\u0631 \u0648\u0627\u0644\u0645\u0627\u0644\u0643 \u064a\u0628\u064a \u064a\u0637\u0644\u0639\u0646\u064a-real_estate-tenant] PASSED [ 38%]
tests/test_party_roles.py::test_detect_stated_role[\u0627\u0644\u0634\u0631\u0643\u0629 \u0641\u0635\u0644\u062a\u0646\u064a \u0648\u0645\u0627 \u0639\u0637\u0648\u0646\u064a \u0631\u0627\u062a\u0628\u064a-labor-None] PASSED [ 39%]
tests/test_party_roles.py::test_detect_stated_role[\u0623\u0646\u0627 \u0639\u0627\u0645\u0644 \u0648\u0623\u0646\u0627 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0648\u0642\u062a-labor-None] PASSED [ 40%]
tests/test_party_roles.py::test_skip_all_sets_role_unknown_not_guess PASSED [ 41%]
tests/test_party_roles.py::test_questions_are_neutral_about_role PASSED  [ 42%]
tests/test_party_roles.py::test_attributions_explicit_only[\u064a\u0644\u062a\u0632\u0645 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0628\u062f\u0641\u0639 \u0623\u062c\u0631 \u0627\u0644\u0639\u0627\u0645\u0644 \u0641\u064a \u0645\u0648\u0639\u062f\u0647-labor-expected0] PASSED [ 43%]
tests/test_party_roles.py::test_attributions_explicit_only[\u0648\u064a\u0633\u062a\u062d\u0642 \u0627\u0644\u0639\u0627\u0645\u0644 \u0623\u062c\u0631\u0647 \u0643\u0627\u0645\u0644\u0627\u064b-labor-expected1] PASSED [ 44%]
tests/test_party_roles.py::test_attributions_explicit_only[\u0644\u0627 \u064a\u062c\u0648\u0632 \u0644\u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0625\u0646\u0647\u0627\u0621 \u0639\u0642\u062f \u0627\u0644\u0639\u0645\u0644 \u062f\u0648\u0646 \u0633\u0628\u0628 \u0645\u0634\u0631\u0648\u0639-labor-expected2] PASSED [ 44%]
tests/test_party_roles.py::test_attributions_explicit_only[\u0644\u0644\u0639\u0627\u0645\u0644 \u0627\u0644\u062d\u0642 \u0641\u064a \u0625\u062c\u0627\u0632\u0629 \u0633\u0646\u0648\u064a\u0629-labor-expected3] PASSED [ 45%]
tests/test_party_roles.py::test_attributions_explicit_only[\u0625\u0630\u0627 \u0627\u0633\u062a\u0642\u0627\u0644 \u0627\u0644\u0639\u0627\u0645\u0644 \u0641\u0639\u0644\u064a\u0647 \u0623\u0646 \u064a\u0634\u0639\u0631 \u0635\u0627\u062d\u0628 \u0627\u0644\u0639\u0645\u0644 \u0643\u062a\u0627\u0628\u0629-labor-expected4] PASSED [ 46%]
tests/test_party_roles.py::test_attributions_explicit_only[\u064a\u062d\u0642 \u0644\u0644\u0645\u0624\u062c\u0631 \u0637\u0644\u0628 \u0627\u0644\u0625\u062e\u0644\u0627\u0621 \u0625\u0630\u0627 \u062a\u0623\u062e\u0631 \u0627\u0644\u0645\u0633\u062a\u0623\u062c\u0631 \u0639\u0646 \u0627\u0644\u062f\u0641\u0639-real_estate-expected5] PASSED [ 47%]
tests/test_party_roles.py::test_attributions_explicit_only[\u0648\u064a\u062d\u0642 \u0644\u0647 \u0637\u0644\u0628 \u0641\u0633\u062e \u0627\u0644\u0639\u0642\u062f-real_estate-expected6] PASSED [ 48%]
tests/test_party_roles.py::test_attributions_explicit_only[\u064a\u0644\u062a\u0632\u0645 \u0643\u0644 \u0645\u062a\u0639\u0627\u0642\u062f \u0628\u062a\u0646\u0641\u064a\u0630 \u0627\u0644\u0639\u0642\u062f-commerce-expected7] PASSED [ 49%]
tests/test_party_roles.py::test_clauses_split_so_each_has_one_party PASSED [ 50%]
tests/test_party_roles.py::test_unattributed_clauses_are_listed_not_assigned PASSED [ 51%]
tests/test_party_roles.py::test_provider_misattributing_party_is_rejected PASSED [ 52%]
tests/test_party_roles.py::test_legacy_positions_without_role_are_not_assigned PASSED [ 53%]
tests/test_party_roles.py::test_similar_words_but_dropped_condition_rejected PASSED [ 54%]
tests/test_party_roles.py::test_similar_words_but_swapped_party_rejected PASSED [ 55%]
tests/test_party_roles.py::test_similar_words_but_right_turned_into_obligation_rejected PASSED [ 55%]
tests/test_party_roles.py::test_faithful_claim_still_supported PASSED    [ 56%]
tests/test_party_roles.py::test_support_label_disclaims_legal_review PASSED [ 57%]
tests/test_party_roles.py::test_unknown_answer_is_not_treated_as_denial PASSED [ 58%]
tests/test_review_fixes.py::test_41_pending_article_not_public PASSED    [ 59%]
tests/test_review_fixes.py::test_41_rejected_and_disabled_not_public PASSED [ 60%]
tests/test_review_fixes.py::test_48_compare_cannot_read_pending_article PASSED [ 61%]
tests/test_review_fixes.py::test_42_host_matching[boe.gov.sa-True] PASSED [ 62%]
tests/test_review_fixes.py::test_42_host_matching[laws.boe.gov.sa-True] PASSED [ 63%]
tests/test_review_fixes.py::test_42_host_matching[LAWS.BOE.GOV.SA.-True] PASSED [ 64%]
tests/test_review_fixes.py::test_42_host_matching[evilboe.gov.sa-False] PASSED [ 65%]
tests/test_review_fixes.py::test_42_host_matching[boe.gov.sa.evil.com-False] PASSED [ 66%]
tests/test_review_fixes.py::test_42_host_matching[xboe.gov.sa-False] PASSED [ 66%]
tests/test_review_fixes.py::test_42_host_matching[None-False] PASSED     [ 67%]
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://evilboe.gov.sa/x] PASSED [ 68%]
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[http://laws.boe.gov.sa/x] PASSED [ 69%]
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://user:pw@laws.boe.gov.sa/x] PASSED [ 70%]
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://laws.boe.gov.sa:8443/x] PASSED [ 71%]
tests/test_review_fixes.py::test_42_spoofed_official_urls_rejected[https://laws.boe.gov.sa.evil.com/x] PASSED [ 72%]
tests/test_review_fixes.py::test_42_source_check_refuses_private_resolution PASSED [ 73%]
tests/test_review_fixes.py::test_43_unconfirmed_document_not_used PASSED [ 74%]
tests/test_review_fixes.py::test_44_contradicting_claim_with_valid_quote_rejected PASSED [ 75%]
tests/test_review_fixes.py::test_44_claim_support_levels PASSED          [ 76%]
tests/test_review_fixes.py::test_45_strict_mode_blocks_demo_and_unverified PASSED [ 77%]
tests/test_review_fixes.py::test_45_official_document_path_in_strict_mode PASSED [ 77%]
tests/test_review_fixes.py::test_46_no_external_call_without_case_consent PASSED [ 78%]
tests/test_review_fixes.py::test_46_consent_endpoint_requires_enabled_provider PASSED [ 79%]
tests/test_review_fixes.py::test_prompt_markup_is_escaped PASSED         [ 80%]
tests/test_review_fixes.py::test_fallback_is_disclosed PASSED            [ 81%]
tests/test_review_fixes.py::test_47_readiness_reports_model_check PASSED [ 82%]
tests/test_review_fixes.py::test_47_configured_model_exists SKIPPED      [ 83%]
tests/test_review_fixes.py::test_49_internal_approval_does_not_set_official_check PASSED [ 84%]
tests/test_review_fixes.py::test_410_judgment_governance PASSED          [ 85%]
tests/test_review_fixes.py::test_411_more_pii_patterns PASSED            [ 86%]
tests/test_review_fixes.py::test_412_audit_does_not_store_claim_text PASSED [ 87%]
tests/test_security.py::test_cannot_access_other_users_case_or_file PASSED [ 88%]
tests/test_security.py::test_mime_spoofing_rejected PASSED               [ 88%]
tests/test_security.py::test_file_encrypted_at_rest_and_pii_masked PASSED [ 89%]
tests/test_security.py::test_free_plan_cannot_upload PASSED              [ 90%]
tests/test_security.py::test_privilege_escalation_blocked PASSED         [ 91%]
tests/test_security.py::test_forged_token_rejected PASSED                [ 92%]
tests/test_security.py::test_shared_link_hides_facts_and_expires PASSED  [ 93%]
tests/test_security.py::test_rate_limit PASSED                           [ 94%]
tests/test_security.py::test_ssrf_guard_on_source_check PASSED           [ 95%]
tests/test_security.py::test_account_deletion_removes_data PASSED        [ 96%]
tests/test_security.py::test_pii_masking_in_case_description PASSED      [ 97%]
tests/test_security.py::test_security_headers PASSED                     [ 98%]
tests/test_security.py::test_article_splitting PASSED                    [ 99%]
tests/test_versions.py::test_new_version_pending_old_still_used_then_alert PASSED [100%]
```
