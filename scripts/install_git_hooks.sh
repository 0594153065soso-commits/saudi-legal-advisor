#!/bin/sh
# يثبت خطاف pre-commit يمنع commit يحتوي سراً محتملاً. التشغيل مرة واحدة: sh scripts/install_git_hooks.sh
cat > .git/hooks/pre-commit <<'HOOK'
#!/bin/sh
python3 scripts/check_secrets.py || { echo "أوقف commit: سر محتمل. راجع النتائج أعلاه."; exit 1; }
HOOK
chmod +x .git/hooks/pre-commit
echo "ثُبت خطاف فحص الأسرار."
