-- يعيد العبارة السابقة للوثائق المجموعة وحدها
UPDATE documents SET issuer = 'لم تُحدد — يحددها المراجع من نص الوثيقة' WHERE issuer LIKE '% (جهة النشر)';
