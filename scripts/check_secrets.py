"""فحص المستودع بحثاً عن أسرار قبل كل commit وفي CI. لا يطبع قيمة أي سر، بل الملف والسطر ونوع النمط فقط.
الاستخدام: python scripts/check_secrets.py [مسار]  — يخرج بالرمز 1 عند العثور على سر محتمل."""
import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "مفتاح Anthropic": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "مفتاح OpenAI": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "مفتاح AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "رمز GitHub": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "مفتاح خاص": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "مفتاح Fernet مضمن": re.compile(r"FILE_ENCRYPTION_KEY\s*=\s*['\"]?[A-Za-z0-9_\-]{43}="),
    "سر JWT مضمن": re.compile(r"JWT_SECRET\s*=\s*['\"]?[^\s'\"#]{16,}"),
    "كلمة مرور مضمنة": re.compile(r"(?i)\b(?:ADMIN_PASSWORD|DB_PASSWORD|PASSWORD)\s*=\s*['\"]?[^\s'\"#$]{8,}"),
}
FORBIDDEN_FILES = re.compile(r"(^|/)(\.env|.*\.db|.*\.sqlite3?|.*\.pem|.*\.key|id_rsa)$")
# ملفات الاختبار تستخدم قيماً وهمية صريحة للاختبار فقط
ALLOW = {"tests/conftest.py", "scripts/check_secrets.py", "tests/test_ops.py"}


def tracked_files(root: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout
        return [l for l in out.splitlines() if l]
    except Exception:  # noqa: BLE001 — خارج git: كل الملفات عدا المجلدات المؤقتة
        return [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not any(x in p.parts for x in (".git", "__pycache__", ".pytest_cache", "data"))]


def scan(root: Path) -> list[tuple[str, int, str]]:
    findings = []
    for rel in tracked_files(root):
        if FORBIDDEN_FILES.search(rel) and not rel.endswith(".env.example"):
            findings.append((rel, 0, "ملف لا يجوز تتبعه في Git"))
            continue
        if rel in ALLOW:
            continue
        p = root / rel
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for name, rx in PATTERNS.items():
                if rx.search(line):
                    findings.append((rel, i, name))
    return findings


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    f = scan(root)
    for rel, line, kind in f:
        print(f"سر محتمل: {rel}:{line} — {kind}")
    print("لا أسرار محتملة." if not f else f"{len(f)} نتيجة؛ أزل السر وغيّره فوراً إن كان حقيقياً.")
    return 1 if f else 0


if __name__ == "__main__":
    sys.exit(main())
