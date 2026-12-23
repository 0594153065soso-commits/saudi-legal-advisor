"""سجل الحصر المرحلي: تصنيف القطاعات، الجهات الإضافية، وقائمة الوثائق المستهدفة بالجمع.

مصدر كل سطر هنا أحد ملفين رفعهما صاحب المشروع:
  - «البرومبت الشامل القانوني» (الرسالة الأولى، القسمان 2 و3)            → origin="prompt"
  - «تأسيس تطبيق المعلومات القانونية» (سجل الأنظمة ذات الأولوية والمصادر) → origin="foundation"

تنبيه ملزم: هذه قائمة أسماء يجب البحث عنها، لا فهرس مغلق ولا توكيد لوجود النظام بهذا الاسم
أو لحالة نفاذه. وجود سطر هنا لا يعني أن الوثيقة جُمعت. الرابط الرسمي لا يُكتب إلا إذا ورد
في أحد الملفين من مرجع رسمي؛ غير ذلك يبقى فارغاً ويُكتشف من قاعدة هيئة الخبراء.
"""

# الطبقات الست التي يفرض البرومبت الفصل بينها (القسم 4) + الأحكام
DOC_CLASSES = {
    "binding_law": "نص نظامي ملزم",
    "regulation": "لائحة أو قاعدة تنظيمية",
    "decision_circular": "قرار أو تعميم",
    "admin_policy": "سياسة إدارية أو سياسة منصة",
    "service_guide": "دليل خدمة أو إجراء تشغيلي",
    "awareness": "محتوى توعوي أو سؤال شائع (إرشادي، ليس نصاً تشريعياً)",
    "judicial": "حكم أو مبدأ قضائي منشور",
    "unclassified": "لم تُصنف بعد",
}

# التصنيف الافتراضي لكل نوع وثيقة قائم في المكتبة (library.DOC_TYPES)
DOC_TYPE_TO_CLASS = {
    "law": "binding_law", "royal_decree": "binding_law", "royal_order": "binding_law", "treaty": "binding_law",
    "exec_reg": "regulation", "org_reg": "regulation", "rule": "regulation", "code": "regulation",
    "decision": "decision_circular", "circular": "decision_circular",
    "guide": "service_guide", "form": "service_guide",
    "faq": "awareness", "draft": "unclassified",
    "judgment": "judicial", "principle": "judicial",
}

# (code, name_ar, parent, case_domain_code)
SECTORS = [
    ("state", "تأسيس الدولة والاختصاص", None, None),
    ("judiciary", "القضاء والعدالة والإجراءات", None, None),
    ("moj_services", "وزارة العدل وناجز والمحاكم (الإجراءات والخدمات)", "judiciary", None),
    ("bog", "ديوان المظالم والقضاء الإداري", "judiciary", "administrative"),
    ("arbitration", "التحكيم والوساطة والمصالحة", "judiciary", "arbitration"),
    ("enforcement", "التنفيذ والإفلاس والتحصيل والضمانات", "judiciary", "enforcement"),
    ("judgments", "الأحكام والمبادئ القضائية المنشورة", "judiciary", None),
    ("family", "الأحوال الشخصية والأسرة", None, "family"),
    ("civil", "المعاملات المدنية والعقود والتعاملات الإلكترونية", None, None),
    ("real_estate", "العقار والإسكان والبناء", None, "real_estate"),
    ("commerce", "التجارة والشركات والاستثمار", None, "commerce"),
    ("consumer", "التجارة الإلكترونية والمستهلك والملكية الفكرية", None, "consumer"),
    ("labor", "العمل والموارد البشرية والتأمينات", None, "labor"),
    ("tax", "الزكاة والضرائب والجمارك", None, "tax"),
    ("finance", "البنوك والتمويل والتأمين والسوق المالية", None, "banking"),
    ("criminal", "الجرائم والأمن", None, "criminal"),
    ("data_ai", "البيانات الشخصية والذكاء الاصطناعي", None, "tech"),
    ("cyber_tech", "الأمن السيبراني والاتصالات والتقنية والفضاء", None, "tech"),
    ("health", "الصحة والدواء والمنشآت الصحية", None, "health"),
    ("education", "التعليم والجامعات والتدريب", None, "education"),
    ("municipal", "البلديات والتخطيط العمراني والتراخيص", None, None),
    ("transport", "النقل البري والبحري والجوي واللوجستيات", None, "transport"),
    ("traffic", "المرور والمركبات والحوادث", None, "insurance"),
    ("energy_env", "الطاقة والكهرباء والمياه والصناعة والتعدين والبيئة والزراعة", None, "energy"),
    ("residency", "الإقامة والجوازات والجنسية والأحوال المدنية", None, None),
    ("media_ip", "الإعلام والنشر وحقوق المؤلف", None, "ip"),
    ("nonprofit", "الجمعيات والمؤسسات الأهلية والأوقاف", None, None),
    ("public_service", "الوظيفة العامة والرقابة ومكافحة الفساد", None, "administrative"),
    ("tourism_hajj", "السياحة والحج والعمرة", None, "education"),
    ("culture_sport", "الرياضة والترفيه والثقافة", None, "education"),
    ("human_rights", "حقوق الإنسان ومكافحة الاتجار بالأشخاص", None, None),
    ("treaties", "المعاهدات والاتفاقيات النافذة", None, None),
    ("platform_policies", "سياسات المواقع والمنصات وشروط استخدامها", None, None),
]

# جهات وردت في الملفين وليست في سجل المصادر القائم (seed.SOURCES). تُضاف بحالة «تحتاج مراجعة».
# (name_ar, category, allowed_domain, home_url, source_kind)
EXTRA_SOURCES = [
    ("وزارة الاستثمار", "قطاعي", "misa.gov.sa", "https://misa.gov.sa", "regulator"),
    ("منصة معين (ديوان المظالم)", "قضائي", "bog.gov.sa", "https://www.bog.gov.sa", "platform"),
    ("بوابة حماية البيانات الشخصية (سدايا)", "قطاعي", "dgp.sdaia.gov.sa", "https://dgp.sdaia.gov.sa", "regulator"),
    ("المركز السعودي للأعمال", "منصة معاملات", "business.sa", "https://business.sa", "platform"),
    ("منصة قوى", "منصة معاملات", "qiwa.sa", "https://qiwa.sa", "platform"),
    ("منصة مدد", "منصة معاملات", "mudad.com.sa", "https://mudad.com.sa", "platform"),
    ("أبشر", "منصة معاملات", "absher.sa", "https://www.absher.sa", "platform"),
    ("منصة بلدي", "منصة معاملات", "balady.gov.sa", "https://balady.gov.sa", "platform"),
    ("منصة اعتماد (وزارة المالية)", "منصة معاملات", "etimad.sa", "https://etimad.sa", "platform"),
    ("وزارة المالية", "قطاعي", "mof.gov.sa", "https://www.mof.gov.sa", "regulator"),
    ("المركز الوطني لتنمية القطاع غير الربحي", "قطاعي", "ncnp.gov.sa", "https://ncnp.gov.sa", "regulator"),
    ("الهيئة العامة للأوقاف", "قطاعي", "awqaf.gov.sa", "https://www.awqaf.gov.sa", "regulator"),
    ("هيئة الرقابة ومكافحة الفساد", "قطاعي", "nazaha.gov.sa", "https://www.nazaha.gov.sa", "regulator"),
    ("هيئة حقوق الإنسان", "قطاعي", "hrc.gov.sa", "https://www.hrc.gov.sa", "regulator"),
    ("الهيئة العامة للإعلام المرئي والمسموع", "قطاعي", "gcam.gov.sa", "https://www.gcam.gov.sa", "regulator"),
    ("وزارة الإعلام", "قطاعي", "media.gov.sa", "https://www.media.gov.sa", "regulator"),
    ("المركز الوطني للتحكيم التجاري", "قضائي", "sadr.org", "https://sadr.org", "regulator"),
]

# النوع المؤسسي للجهات القائمة في seed.SOURCES بحسب نطاقها
SOURCE_KIND_BY_DOMAIN = {
    "laws.boe.gov.sa": "legislative", "my.gov.sa": "legislative", "istitlaa.ncc.gov.sa": "legislative",
    "shura.gov.sa": "legislative", "uqn.gov.sa": "gazette", "ncar.gov.sa": "archive",
    "laws.moj.gov.sa": "judicial", "moj.gov.sa": "judicial", "bog.gov.sa": "judicial", "scj.gov.sa": "judicial",
    "najiz.sa": "platform", "ejar.sa": "platform",
}

BOE = "laws.boe.gov.sa"


def T(title, sector, priority=2, cls="binding_law", doc_type="law", url=None, origin="foundation", domain=BOE):
    return dict(title=title, sector_code=sector, priority=priority, expected_class=cls, expected_doc_type=doc_type,
                official_url=url, origin=origin, source_domain=domain)


# روابط وردت نصاً في ملف التأسيس من قاعدة هيئة الخبراء (المراجع [3] [4] [5])
URL_ETRANS = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/6f509360-2c39-4358-ae2a-a9a700f2ed16/1"
URL_ECOM = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/360de590-0286-4fa5-a243-aa9100c31979/1"
URL_PDPL = "https://laws.boe.gov.sa/boelaws/laws/lawdetails/b7cfae89-828e-4994-b167-adaa00e37188/1"

# روابط رسمية اكتُشفت ببحث مقيد بنطاق laws.boe.gov.sa (2026-12-22). اكتشاف الرابط ليس جمعاً للوثيقة:
# لا تُعد الوثيقة مجموعة إلا بعد تنزيل صفحتها فعلاً وحفظ بصمتها. استُبعد ما ظهر له أكثر من رابط محتمل
# (نظام السجل التجاري، نظام المرافعات الشرعية) حتى يُحسم أيهما النافذ من الصفحة نفسها.
_BOE = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/"
BOE_DISCOVERED = {
    "نظام العمل": _BOE + "08381293-6388-48e2-8ad2-a9a700f2aa94/1",
    "نظام الشركات": _BOE + "a8376aea-1bc3-49d4-9027-aed900b555af/1",
    "نظام الوساطة العقارية": _BOE + "f1bfd1f1-0c50-468e-b9a5-aeee008e493a/1",
    "نظام التمويل العقاري": _BOE + "88254f6b-0311-4ed2-be96-a9a700f2d6f2/1",
    "نظام المعاملات المدنية": _BOE + "655fdb42-8c96-422b-b8c4-b04f0095c94c/1",
    "نظام التسجيل العيني للعقار": _BOE + "c9756bfb-ff81-4226-a820-ae8200dc074c/1",
    "نظام ملكية الوحدات العقارية وفرزها وإدارتها": _BOE + "d19fbfe8-6517-4e8b-b06a-b09000cefe1b/1",
    "نظام المحاكم التجارية": _BOE + "38334008-3b70-4c6c-b3af-aba3016a8061/1",
    "نظام الإثبات": _BOE + "2716057c-c097-4bad-8e1e-ae1400c678d5/1",
    # الخدمات المصرفية والمالية
    "نظام مراقبة البنوك": _BOE + "8f70dc63-dd9a-4734-9216-a9a700f2c78c/1",
    "نظام مراقبة شركات التمويل": _BOE + "f53c97f5-d253-4828-89d4-a9a700f2d829/1",
    "نظام الإيجار التمويلي": _BOE + "9b61c9c0-71e2-4096-a3da-a9a700f2d79a/1",
    "نظام السوق المالية": _BOE + "50924f95-f74e-430e-820c-a9a700f1abfa/1",
}

TARGETS = [
    # تأسيس الدولة والاختصاص
    T("النظام الأساسي للحكم", "state", 2), T("نظام مجلس الوزراء", "state", 3), T("نظام مجلس الشورى", "state", 3),
    T("نظام المناطق", "state", 3), T("نظام هيئة البيعة", "state", 4),
    # القضاء والإجراءات
    T("نظام القضاء", "judiciary", 1), T("نظام المرافعات الشرعية", "judiciary", 1),
    T("اللائحة التنفيذية لنظام المرافعات الشرعية", "judiciary", 1, "regulation", "exec_reg", origin="prompt"),
    T("نظام الإجراءات الجزائية", "judiciary", 2), T("اللائحة التنفيذية لنظام الإجراءات الجزائية", "judiciary", 2, "regulation", "exec_reg", origin="prompt"),
    T("نظام الإثبات", "judiciary", 1), T("نظام المحاكم التجارية", "judiciary", 1),
    T("نظام المرافعات أمام ديوان المظالم", "bog", 2), T("نظام ديوان المظالم", "bog", 2, origin="prompt"),
    T("نظام التكاليف القضائية", "judiciary", 2), T("نظام المحاماة", "judiciary", 2),
    T("اللائحة التنفيذية لنظام المحاماة", "judiciary", 2, "regulation", "exec_reg", origin="prompt"),
    T("نظام التوثيق", "judiciary", 1), T("اللائحة التنفيذية لنظام التوثيق", "judiciary", 1, "regulation", "exec_reg", origin="prompt"),
    T("نظام التحكيم", "arbitration", 2), T("اللائحة التنفيذية لنظام التحكيم", "arbitration", 3, "regulation", "exec_reg", origin="prompt"),
    T("نظام التنفيذ", "enforcement", 1), T("اللائحة التنفيذية لنظام التنفيذ", "enforcement", 1, "regulation", "exec_reg", origin="prompt"),
    T("نظام الإفلاس", "enforcement", 2), T("اللائحة التنفيذية لنظام الإفلاس", "enforcement", 2, "regulation", "exec_reg", origin="prompt"),
    # خدمات وزارة العدل وناجز (أدلة إجرائية — تُجمع من مواقع الجهات لا من هيئة الخبراء)
    T("أدلة خدمات ناجز المنشورة (صحيفة الدعوى، التبليغ، الجلسات، الطلبات)", "moj_services", 2, "service_guide", "guide", origin="prompt", domain="najiz.sa"),
    T("أدلة إجراءات التنفيذ المنشورة (الإفصاح، الحجز، المنع، الرفع)", "moj_services", 2, "service_guide", "guide", origin="prompt", domain="moj.gov.sa"),
    T("أدلة التوثيق والوكالات والإفراغ المنشورة", "moj_services", 3, "service_guide", "guide", origin="prompt", domain="moj.gov.sa"),
    T("أدلة إجراءات الدعاوى الإدارية المنشورة (معين)", "bog", 3, "service_guide", "guide", origin="prompt", domain="bog.gov.sa"),
    # الأحكام والمبادئ
    T("الأحكام والمبادئ القضائية المنشورة في البوابة القانونية لوزارة العدل", "judgments", 3, "judicial", "principle", origin="prompt", domain="laws.moj.gov.sa"),
    T("الأحكام والمبادئ المنشورة من ديوان المظالم", "judgments", 3, "judicial", "principle", origin="prompt", domain="bog.gov.sa"),
    # الأحوال الشخصية
    T("نظام الأحوال الشخصية", "family", 2), T("نظام الحماية من الإيذاء", "family", 3), T("نظام حماية الطفل", "family", 3),
    # المدني والعقود
    T("نظام المعاملات المدنية", "civil", 1), T("نظام التعاملات الإلكترونية", "civil", 2, url=URL_ETRANS),
    T("اللائحة التنفيذية لنظام التعاملات الإلكترونية", "civil", 3, "regulation", "exec_reg", origin="prompt"),
    # العقار
    T("نظام التسجيل العيني للعقار", "real_estate", 1), T("نظام الوساطة العقارية", "real_estate", 1),
    T("اللائحة التنفيذية لنظام الوساطة العقارية", "real_estate", 1, "regulation", "exec_reg", origin="prompt"),
    T("نظام ملكية الوحدات العقارية وفرزها وإدارتها", "real_estate", 1), T("نظام استئجار الدولة للعقار", "real_estate", 3),
    T("نظام التمويل العقاري", "real_estate", 2), T("نظام الرهن العقاري المسجل", "real_estate", 2, origin="prompt"),
    T("نظام رسوم الأراضي البيضاء", "real_estate", 3, origin="prompt"),
    T("تنظيم البيع على الخارطة (بيع أو تأجير مشروعات عقارية على الخارطة)", "real_estate", 2, "regulation", "org_reg", origin="prompt"),
    T("أدلة منصة إيجار وشروط عقد الإيجار الموحد المنشورة", "real_estate", 2, "service_guide", "guide", origin="prompt", domain="ejar.sa"),
    T("قرارات وأدلة الهيئة العامة للعقار المنشورة", "real_estate", 2, "decision_circular", "decision", origin="prompt", domain="rega.gov.sa"),
    T("نظام تطبيق كود البناء السعودي", "municipal", 2), T("نظام إجراءات التراخيص البلدية", "municipal", 2),
    T("نظام نزع ملكية العقارات للمنفعة العامة ووضع اليد المؤقت على العقار", "municipal", 3),
    # الشركات والأعمال
    T("نظام الشركات", "commerce", 1), T("اللائحة التنفيذية لنظام الشركات", "commerce", 1, "regulation", "exec_reg", origin="prompt"),
    T("نظام السجل التجاري", "commerce", 1), T("نظام الأسماء التجارية", "commerce", 2), T("نظام الامتياز التجاري", "commerce", 2),
    T("نظام الوكالات التجارية", "commerce", 2), T("نظام المنافسة", "commerce", 2), T("نظام مكافحة التستر", "commerce", 2),
    T("نظام الاستثمار", "commerce", 2), T("نظام الاستثمار الأجنبي", "commerce", 3, origin="prompt"),
    # التجارة والمستهلك والملكية الفكرية
    T("نظام التجارة الإلكترونية", "consumer", 1, url=URL_ECOM),
    T("اللائحة التنفيذية لنظام التجارة الإلكترونية", "consumer", 1, "regulation", "exec_reg"),
    T("نظام مكافحة الغش التجاري", "consumer", 2), T("نظام العلامات التجارية", "consumer", 2),
    T("نظام حماية حقوق المؤلف", "media_ip", 2),
    T("نظام براءات الاختراع والتصميمات التخطيطية للدارات المتكاملة والأصناف النباتية والنماذج الصناعية", "consumer", 3),
    # العمل
    T("نظام العمل", "labor", 1), T("اللائحة التنفيذية لنظام العمل", "labor", 1, "regulation", "exec_reg"),
    T("نظام التأمينات الاجتماعية", "labor", 1), T("نظام التأمين ضد التعطل عن العمل", "labor", 2, origin="prompt"),
    T("نظام العمل التطوعي", "labor", 4), T("لائحة العمالة المنزلية ومن في حكمهم", "labor", 2, "regulation", "org_reg"),
    T("أدلة وسياسات وزارة الموارد البشرية المنشورة (حماية الأجور، العمل المرن، العمل عن بعد، التسوية الودية)", "labor", 2, "service_guide", "guide", origin="prompt", domain="hrsd.gov.sa"),
    # الوظيفة العامة
    T("نظام الخدمة المدنية", "public_service", 2), T("نظام الانضباط الوظيفي", "public_service", 3),
    T("نظام مكافحة الرشوة", "criminal", 2),
    # الضرائب والزكاة والجمارك
    T("نظام ضريبة القيمة المضافة", "tax", 2), T("اللائحة التنفيذية لنظام ضريبة القيمة المضافة", "tax", 2, "regulation", "exec_reg"),
    T("نظام ضريبة الدخل", "tax", 3), T("الضريبة الانتقائية (النظام أو الاتفاقية ولوائحها)", "tax", 3),
    T("اللائحة التنفيذية لضريبة التصرفات العقارية", "tax", 2, "regulation", "exec_reg"),
    T("نظام الجمارك الموحد ولائحته", "tax", 3), T("اللائحة التنفيذية لجباية الزكاة", "tax", 3, "regulation", "exec_reg"),
    T("ضوابط ومتطلبات الفوترة الإلكترونية", "tax", 3, "regulation", "rule", origin="prompt", domain="zatca.gov.sa"),
    # المال والمصارف والتأمين
    T("نظام البنك المركزي السعودي", "finance", 2), T("نظام مراقبة البنوك", "finance", 1),
    T("نظام مراقبة شركات التمويل", "finance", 1), T("نظام الإيجار التمويلي", "finance", 2, origin="prompt"),
    T("نظام مراقبة شركات التأمين التعاوني", "finance", 2), T("نظام السوق المالية", "finance", 2),
    T("قواعد وتعليمات البنك المركزي المنشورة في دليل القواعد (حماية العملاء، التمويل الاستهلاكي، التحصيل)", "finance", 1, "regulation", "rule", origin="prompt", domain="rulebook.sama.gov.sa"),
    T("قواعد وتعليمات هيئة التأمين المنشورة", "finance", 2, "regulation", "rule", origin="prompt", domain="ia.gov.sa"),
    T("اللوائح التنفيذية والقواعد الصادرة عن هيئة السوق المالية", "finance", 3, "regulation", "rule", origin="prompt", domain="cma.org.sa"),
    # الجرائم
    T("نظام مكافحة جرائم المعلوماتية", "criminal", 2), T("نظام مكافحة غسل الأموال", "criminal", 2),
    T("نظام مكافحة جرائم الإرهاب وتمويله", "criminal", 3), T("نظام مكافحة التزوير", "criminal", 3),
    T("نظام مكافحة المخدرات والمؤثرات العقلية", "criminal", 3), T("نظام مكافحة الاحتيال المالي وخيانة الأمانة", "criminal", 2),
    # البيانات والذكاء الاصطناعي
    T("نظام حماية البيانات الشخصية", "data_ai", 1, url=URL_PDPL),
    T("اللائحة التنفيذية لنظام حماية البيانات الشخصية", "data_ai", 1, "regulation", "exec_reg"),
    T("لائحة نقل البيانات الشخصية خارج المملكة", "data_ai", 2, "regulation", "exec_reg"),
    T("دليل نظام حماية البيانات الشخصية (سدايا)", "data_ai", 2, "service_guide", "guide", url="https://dgp.sdaia.gov.sa/wps/portal/pdp/knowledgecenter/details/GPDPL", domain="dgp.sdaia.gov.sa"),
    T("سياسات حوكمة البيانات الوطنية وتصنيفها", "data_ai", 3, "admin_policy", "rule", domain="sdaia.gov.sa"),
    T("مبادئ أخلاقيات الذكاء الاصطناعي", "data_ai", 3, "admin_policy", "guide", domain="sdaia.gov.sa"),
    # الأمن السيبراني والتقنية
    T("الضوابط الأساسية للأمن السيبراني", "cyber_tech", 3, "regulation", "rule", domain="nca.gov.sa"),
    T("نظام الاتصالات وتقنية المعلومات", "cyber_tech", 3, origin="prompt"),
    # الصحة
    T("نظام مزاولة المهن الصحية", "health", 2), T("نظام المؤسسات الصحية الخاصة", "health", 3),
    T("نظام الضمان الصحي التعاوني", "health", 2), T("نظام الهيئة العامة للغذاء والدواء", "health", 3),
    T("نظام الصحة النفسية", "health", 4, origin="prompt"),
    # التعليم
    T("نظام الجامعات", "education", 3), T("أنظمة ولوائح التعليم الأهلي والتدريب", "education", 4, "regulation", "org_reg"),
    # النقل والطاقة والبيئة
    T("نظام الطيران المدني", "transport", 3), T("نظام النقل البري على الطرق", "transport", 4),
    T("النظام البحري التجاري", "transport", 4), T("نظام السكك الحديدية", "transport", 4),
    T("نظام المرور", "traffic", 2, origin="prompt"), T("نظام البيئة", "energy_env", 3), T("نظام المياه", "energy_env", 4),
    T("نظام الكهرباء", "energy_env", 4), T("نظام الاستثمار التعديني", "energy_env", 4),
    # الإقامة والجنسية
    T("نظام الإقامة", "residency", 3), T("نظام الجنسية العربية السعودية", "residency", 3),
    T("نظام وثائق السفر", "residency", 4, origin="prompt"), T("نظام مكافحة الاتجار بالأشخاص", "human_rights", 3),
    T("نظام الأحوال المدنية", "residency", 4, origin="prompt"),
    # الإعلام والنشر
    T("نظام المطبوعات والنشر", "media_ip", 3), T("نظام الإعلام المرئي والمسموع", "media_ip", 4),
    # القطاع غير الربحي
    T("نظام الجمعيات والمؤسسات الأهلية", "nonprofit", 3), T("نظام الهيئة العامة للأوقاف", "nonprofit", 4),
    T("نظام جمع التبرعات", "nonprofit", 4),
    # المعاهدات
    T("الاتفاقيات والمعاهدات المنشورة في المركز الوطني للوثائق والمحفوظات", "treaties", 4, "binding_law", "treaty", domain="ncar.gov.sa"),
]

# صفحات جريدة أم القرى التي تنشر النص الكامل. فُتحت كل صفحة وتُحقق من عنوانها وتسلسل موادها (2026-12-23).
# الجريدة تنشر النص كما صدر يوم نشره ولا تدمج فيه التعديلات اللاحقة ولا تذكر «الحالة»، بخلاف صفحة هيئة الخبراء؛
# لذلك تبقى صفحة الهيئة هي الأولى إن عُرفت، وصفحة الجريدة بديلاً عند تعذر الاتصال بها.
_UQN = "https://www.uqn.gov.sa/details?p="
_UQN2 = "https://www.uqn.gov.sa/decisions-and-regulations/"
UQN_DISCOVERED = {
    "نظام الإثبات": _UQN + "18818", "نظام التكاليف القضائية": _UQN + "18304",
    "اللائحة التنفيذية لنظام المحاماة": _UQN + "26765", "اللائحة التنفيذية لنظام التوثيق": _UQN + "17181",
    # نظام التنفيذ الجديد (1447هـ) حل محل نظام 1433هـ الذي كان رابطه لدى هيئة الخبراء مسجلاً هنا، فحُذف ذلك الرابط
    "نظام التنفيذ": _UQN2 + "rules-and-regulations/4000869", "اللائحة التنفيذية لنظام التنفيذ": _UQN2 + "4002158",
    "نظام الأحوال الشخصية": _UQN + "19139", "نظام المعاملات المدنية": _UQN + "23125",
    "اللائحة التنفيذية لنظام التعاملات الإلكترونية": _UQN + "25092",
    "نظام الوساطة العقارية": _UQN + "19752", "اللائحة التنفيذية لنظام الوساطة العقارية": _UQN + "21268",
    "نظام استئجار الدولة للعقار": _UQN + "19844",
    "تنظيم البيع على الخارطة (بيع أو تأجير مشروعات عقارية على الخارطة)": _UQN + "24327",
    "نظام نزع ملكية العقارات للمنفعة العامة ووضع اليد المؤقت على العقار": _UQN + "27461",
    "نظام الشركات": _UQN + "19697", "اللائحة التنفيذية لنظام الشركات": _UQN + "21325",
    "نظام السجل التجاري": _UQN + "26565", "نظام الأسماء التجارية": _UQN + "26566", "نظام الاستثمار": _UQN + "25337",
    "نظام حماية حقوق المؤلف": _UQN + "28845",
    "نظام التأمينات الاجتماعية": _UQN + "25239", "لائحة العمالة المنزلية ومن في حكمهم": _UQN2 + "4002639",
    "نظام الانضباط الوظيفي": _UQN + "18319", "اللائحة التنفيذية لجباية الزكاة": _UQN + "24722",
    "ضوابط ومتطلبات الفوترة الإلكترونية": _UQN + "19637",
    "نظام مكافحة الاحتيال المالي وخيانة الأمانة": _UQN + "17528",
    "اللائحة التنفيذية لنظام حماية البيانات الشخصية": _UQN + "23595",
    "لائحة نقل البيانات الشخصية خارج المملكة": _UQN + "25412",
    "نظام الاتصالات وتقنية المعلومات": _UQN + "19570", "نظام النقل البري على الطرق": _UQN + "27037",
    "نظام السكك الحديدية": _UQN + "24689", "نظام الكهرباء": _UQN + "17387", "نظام جمع التبرعات": _UQN + "25376",
}


def _U(title, sector, priority, url, cls="binding_law", doc_type="law"):
    return T(title, sector, priority, cls, doc_type, url=url, origin="gazette", domain="uqn.gov.sa")


_REG = ("regulation", "exec_reg")
# وثائق لم ترد في الملفين ووُجد نصها الكامل في الجريدة أثناء البحث (origin="gazette")
TARGETS += [
    _U("اللائحة التنفيذية لنظام التسجيل العيني للعقار", "real_estate", 1, _UQN + "20013", *_REG),
    _U("اللائحة التنفيذية لنظام بيع وتأجير مشروعات عقارية على الخارطة", "real_estate", 2, _UQN + "24924", *_REG),
    _U("اللائحة التنفيذية لنظام تملك غير السعوديين للعقار", "real_estate", 2, _UQN2 + "4001281", *_REG),
    _U("اللائحة التنفيذية لرسوم الأراضي البيضاء", "real_estate", 3, _UQN + "27369", *_REG),
    _U("اللائحة التنفيذية لرسوم العقارات الشاغرة", "real_estate", 3, _UQN2 + "4000950", *_REG),
    _U("نظام المساهمات العقارية", "real_estate", 2, _UQN + "23306"),
    _U("اللائحة التنفيذية لنظام إجراءات التراخيص البلدية", "municipal", 3, _UQN + "24611", *_REG),
    _U("نظام المعاملات التجارية", "commerce", 1, _UQN2 + "4002380"),
    _U("اللائحة التنفيذية لنظام مكافحة التستر", "commerce", 2, _UQN + "17006", *_REG),
    _U("نظام المنافسات والمشتريات الحكومية", "commerce", 2, _UQN2 + "4001762"),
    _U("نظام حماية المستهلك", "consumer", 1, _UQN2 + "4002491"),
    _U("اللائحة التنفيذية لنظام حقوق المؤلف", "media_ip", 3, _UQN2 + "4001498", *_REG),
    _U("الأدلة الإجرائية لنظام الإثبات", "judiciary", 1, _UQN + "20767", *_REG),
    _U("اللائحة التنفيذية لنظام التكاليف القضائية", "judiciary", 2, _UQN + "19341", *_REG),
    _U("نظام حماية المبلِّغين والشهود والخبراء والضحايا", "judiciary", 3, _UQN + "24614"),
    _U("لائحة نظام الأحوال الشخصية", "family", 2, _UQN + "27013", *_REG),
    _U("اللائحة التنفيذية لنظام التأمينات الاجتماعية", "labor", 2, _UQN + "25240", *_REG),
    _U("نظام المدفوعات وخدماتها", "finance", 2, _UQN + "18509"),
    _U("نظام ضريبة التصرفات العقارية", "tax", 2, _UQN + "26600"),
    _U("نظام إيرادات الدولة", "tax", 4, _UQN2 + "4001570"),
    _U("نظام مكافحة التسول", "criminal", 4, _UQN + "18423"),
    _U("نظام إدارة الأموال المحجوزة والمصادرة في جرائم غسل الأموال", "criminal", 4, _UQN2 + "4001359"),
    _U("اللائحة التنفيذية لنظام الاتصالات وتقنية المعلومات", "cyber_tech", 3, _UQN + "21063", *_REG),
    _U("اللائحة التنفيذية لنظام الاستثمار التعديني", "energy_env", 4, _UQN + "17299", *_REG),
    _U("اللائحة التنفيذية لنظام جمع التبرعات", "nonprofit", 4, _UQN2 + "4000948", *_REG),
    _U("نظام حقوق الأشخاص ذوي الإعاقة", "human_rights", 3, _UQN + "23603"),
]
# نصوص نشرت الجريدة لها تعديلاً لاحقاً وُجد بالبحث، فالنص المجموع ليس الصيغة الحالية. القائمة ليست حصراً لكل التعديلات.
KNOWN_LATER_AMENDMENTS = {
    _UQN + "20013": _UQN2 + "4002249", _UQN + "21063": _UQN2 + "4002642",
    _UQN + "17299": _UQN + "21414", _UQN + "27369": _UQN2 + "4002511",
}

# نسخ موحدة تنشرها الوزارة المختصة، تُجرَّب إذا تعذر الوصول إلى هيئة الخبراء. القيمة في القاموس الثاني سند الحالة المعروض.
URL_HRSD_LABOR = "https://www.hrsd.gov.sa/sites/default/files/2025-11/labor-law.pdf"
MINISTRY_COPIES = {"نظام العمل": URL_HRSD_LABOR}
CONSOLIDATED_WITH_WARNING = {
    URL_HRSD_LABOR: "نسخة موحدة نشرتها وزارة الموارد البشرية والتنمية الاجتماعية، وآخر تعديل مذكور فيها المرسوم الملكي م/44 بتاريخ 8/2/1446هـ. لم نتحقق من تعديلات بعده.",
}

# قرار المالك D14 (2026-12-23): نصوص أم القرى التي تُستخدم في الإجابات مع تنبيه أن التعديلات اللاحقة لم يُتحقق منها.
# القائمة مغلقة على ما عُرض على المالك؛ أي نص جديد يحتاج قراراً منه.
GAZETTE_WITH_WARNING = {
    _UQN + "24611",  # اللائحة التنفيذية لنظام إجراءات التراخيص البلدية
    _UQN + "25092",  # اللائحة التنفيذية لنظام التعـاملات الإلكترونيـة
    _UQN + "27013",  # لائحة نظام الأحوال الشخصية
    _UQN + "25412",  # لائحة نقل البيانات الشخصية إلى خارج المملكة
    "https://www.uqn.gov.sa/decisions-and-regulations/4001359",  # نظام إدارة الأموال المحجوزة والمصادرة في جرائم غسل الأموال والجرائم الأصلية المرتبطة بها وجرائم تمويل الإرهاب
    _UQN + "19844",  # نظام استئجار الدولة للعقار
    _UQN + "19139",  # نظام الأحوال الشخصية
    _UQN + "26566",  # نظام الأسماء التجارية
    _UQN + "18818",  # نظام الإثبات
    _UQN + "25337",  # نظام الاستثمار
    _UQN + "18319",  # نظام الانضباط الوظيفي
    _UQN + "18304",  # نظام التكاليف القضائية
    "https://www.uqn.gov.sa/decisions-and-regulations/rules-and-regulations/4000869",  # نظام التنفيذ
    _UQN + "24689",  # نظام الخطوط الحديدية
    _UQN + "26565",  # نظام السجل التجاري
    _UQN + "19697",  # نظام الشركات
    _UQN + "18509",  # نظام المدفوعات وخدماتها
    _UQN + "23306",  # نظام المساهمات العقارية
    _UQN + "23125",  # نظام المعاملات المدنية
    _UQN + "19752",  # نظام الوساطة العقارية
    _UQN + "24327",  # نظام بيع وتأجير مشروعات عقارية على الخارطة
    _UQN + "25376",  # نظام جمع التبرعات
    _UQN + "23603",  # نظام حقوق الأشخاص ذوي الإعاقة
    _UQN + "28845",  # نظام حقوق المؤلف
    _UQN + "26600",  # نظام ضريبة التصرفات العقارية
    _UQN + "17528",  # نظام مكافحة الاحتيال المالي وخيانة الأمانة
    _UQN + "18423",  # نظام مكافحة التسول
}

for _t in TARGETS:
    if not _t["official_url"] and _t["title"] in BOE_DISCOVERED and _t["source_domain"] == BOE:
        _t["official_url"] = BOE_DISCOVERED[_t["title"]]
    if not _t["official_url"]:
        _t["official_url"] = UQN_DISCOVERED.get(_t["title"])
_missing = (set(BOE_DISCOVERED) | set(UQN_DISCOVERED)) - {t["title"] for t in TARGETS}
assert not _missing, f"روابط مكتشفة بلا هدف مطابق: {_missing}"


def target_key(t: dict) -> tuple[str, str]:
    return (t["title"], t["source_domain"])
