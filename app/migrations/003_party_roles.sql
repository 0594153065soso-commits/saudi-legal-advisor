-- 003_party_roles.sql — صفة المستخدم في النزاع (تقرير المراجعة الثالث، البند 1)
-- لا تُفترض الصفة: تُحفظ فقط من إجابة المستخدم أو من عبارة صريحة بضمير المتكلم.
ALTER TABLE cases ADD COLUMN user_role TEXT;          -- رمز الطرف من knowledge.ROLES أو 'unknown'
ALTER TABLE cases ADD COLUMN user_role_source TEXT;   -- answer | stated | changed
