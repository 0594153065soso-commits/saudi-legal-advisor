"""ينزل نموذج المعنى المجاني (multilingual-e5-base، رخصة MIT، 296 م.ب) مرة واحدة ويتحقق من بصمته. لا حساب ولا مفتاح.

python scripts/get_model.py
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import meaning  # noqa: E402


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main() -> None:
    folder = meaning.model_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name, (remote, expected) in meaning.FILES.items():
        target = folder / name
        if target.exists() and sha256(target) == expected:
            print(f"موجود: {name}")
            continue
        temp = target.with_suffix(".part")
        with httpx.stream("GET", f"https://huggingface.co/{meaning.REPO}/resolve/{meaning.REVISION}/{remote}", follow_redirects=True, timeout=120) as r, temp.open("wb") as f:
            r.raise_for_status()
            for block in r.iter_bytes(1 << 20):
                f.write(block)
        if sha256(temp) != expected:
            temp.unlink()
            sys.exit(f"بصمة {name} لا تطابق النسخة المعتمدة، فلم يُحفظ.")
        temp.replace(target)
        print(f"نُزّل وتُحقق منه: {name}")


if __name__ == "__main__":
    main()
