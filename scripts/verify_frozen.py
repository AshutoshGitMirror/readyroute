#!/usr/bin/env python3
"""Verify SHA-256 hashes of frozen acceptance tests against tests/acceptance/FROZEN.sha256."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FROZEN_FILE = ROOT / "tests" / "acceptance" / "FROZEN.sha256"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if not FROZEN_FILE.exists():
        print(f"ERROR: Missing {FROZEN_FILE}", file=sys.stderr)
        return 1

    expected: dict[str, str] = {}
    for line in FROZEN_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        digest, rel_path = line.split("  ", 1)
        expected[rel_path] = digest

    failed = False
    for rel_path, exp_digest in sorted(expected.items()):
        target = ROOT / rel_path
        if not target.exists():
            print(f"FAIL missing frozen file: {rel_path}")
            failed = True
            continue
        actual = sha256_file(target)
        if actual != exp_digest:
            print(f"FAIL hash mismatch: {rel_path}\n  expected: {exp_digest}\n  actual:   {actual}")
            failed = True
        else:
            print(f"OK   {rel_path} ({actual[:12]}...)")

    if failed:
        print("FROZEN VERIFICATION FAILED")
        return 1
    print(f"All {len(expected)} frozen acceptance test files verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
