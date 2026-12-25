#!/usr/bin/env python
"""流水线敏感信息检查：扫描仓库受版本控制/未忽略的文件，发现疑似真实凭据即失败。

仅匹配高置信度模式；占位符、模板变量和文档说明不会触发。
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".gz", ".pyc", ".sqlite3"}
PATTERNS = [
    re.compile(r"(?im)^\s*(?:export\s+)?BKPAAS_APP_SECRET\s*=\s*([A-Za-z0-9._+/-]{12,})\s*$"),
    re.compile(r"(?im)^\s*(?:export\s+)?BK_APP_SECRET\s*=\s*([A-Za-z0-9._+/-]{12,})\s*$"),
    re.compile(r"(?im)^\s*(?:export\s+)?MYSQL_PASSWORD\s*=\s*([A-Za-z0-9._+/-]{12,})\s*$"),
    re.compile(r"(?im)^\s*(?:export\s+)?APP_INTERNAL_TOKEN\s*=\s*([A-Za-z0-9._+/-]{12,})\s*$"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
PLACEHOLDER_HINTS = ("<", "dummy", "example", "change-me", "placeholder", "your-", "xxx")


def candidate_files() -> list[Path]:
    try:
        output = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
        )
        names = [item for item in output.decode("utf-8").split("\0") if item]
        return [ROOT / name for name in names]
    except (OSError, subprocess.CalledProcessError):
        return [
            path
            for path in ROOT.rglob("*")
            if path.is_file() and ".git" not in path.parts and "staticfiles" not in path.parts
        ]


def main() -> int:
    findings: list[str] = []
    for path in candidate_files():
        if not path.is_file() or path.suffix.lower() in SKIP_SUFFIXES:
            continue
        if path.name == ".env":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        relative = path.relative_to(ROOT).as_posix()
        for index, line in enumerate(text.splitlines(), start=1):
            for pattern in PATTERNS:
                match = pattern.search(line)
                if not match:
                    continue
                value = match.group(1) if match.groups() else ""
                if any(hint in value.lower() for hint in PLACEHOLDER_HINTS):
                    continue
                findings.append(f"{relative}:{index}: 疑似凭据模式")
    if findings:
        print("敏感信息检查失败：", file=sys.stderr)
        for finding in findings:
            print(f"  - {finding}", file=sys.stderr)
        return 1
    print("敏感信息检查通过：未发现疑似真实凭据")
    return 0


if __name__ == "__main__":
    sys.exit(main())
