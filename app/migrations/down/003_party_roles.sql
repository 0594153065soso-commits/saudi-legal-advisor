-- تراجع 003: يحذف عمودي الصفة. يفقد صفات القضايا المحفوظة؛ خذ نسخة احتياطية أولاً.
ALTER TABLE cases DROP COLUMN user_role_source;
ALTER TABLE cases DROP COLUMN user_role;
