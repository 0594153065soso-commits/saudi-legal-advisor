-- 008_publisher_name.sql — كانت كل وثيقة مجموعة تعرض «لم تُحدد — يحددها المراجع»، فيُعرض بدلها اسم الجهة التي نُشر النص في موقعها.
UPDATE documents SET issuer = (SELECT s.name_ar FROM sources s WHERE s.id = documents.source_id) || ' (جهة النشر)'
WHERE issuer LIKE 'لم تُحدد — يحددها المراجع%' AND source_id IN (SELECT id FROM sources);
