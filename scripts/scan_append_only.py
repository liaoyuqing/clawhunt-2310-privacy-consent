"""Static scan: the consent module must contain no UPDATE or DELETE DML.

Scope: app/ (the business module). Migrations are scanned as well; they only
install the guard trigger and never modify rows. tests/ is excluded on purpose:
the negative tests contain UPDATE/DELETE statements that must fail.

Exit code 0 means no forbidden statement was found.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = (ROOT / "app", ROOT / "migrations")
PATTERNS = {
    "update-consents": re.compile(r"\bUPDATE\s+privacy_consents\b", re.IGNORECASE),
    "delete-consents": re.compile(r"\bDELETE\s+FROM\s+privacy_consents\b", re.IGNORECASE),
    "update-bindings": re.compile(r"\bUPDATE\s+privacy_consent_bindings\b", re.IGNORECASE),
    "delete-bindings": re.compile(r"\bDELETE\s+FROM\s+privacy_consent_bindings\b", re.IGNORECASE),
    "orm-update-consent": re.compile(r"\bupdate\s*\(\s*PrivacyConsent\b", re.IGNORECASE),
    "orm-delete-consent": re.compile(r"\bdelete\s*\(\s*PrivacyConsent\b", re.IGNORECASE),
}


def main() -> int:
    files = sorted(path for folder in SCAN_DIRS for path in folder.rglob("*.py"))
    print("append-only source scan")
    print("scope: " + ", ".join(str(folder.relative_to(ROOT)) for folder in SCAN_DIRS))
    print(f"files scanned: {len(files)}")
    print("patterns: " + ", ".join(PATTERNS))
    print("")

    findings: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for name, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                line_number = text[: match.start()].count("\n") + 1
                findings.append(f"{path.relative_to(ROOT)}:{line_number}: {name}: {match.group(0)}")

    if findings:
        print(f"matches: {len(findings)}")
        for finding in findings:
            print("  " + finding)
        return 1

    print("matches: 0")
    print("result: PASS - no UPDATE/DELETE statement targets the consent tables")
    return 0


if __name__ == "__main__":
    sys.exit(main())
