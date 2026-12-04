#!/usr/bin/env python3
"""
ReadyRoute anti-gaming & integrity audit script (`make audit`).
Checks:
1. Skipped or xfail tests across tests/
2. Changed frozen acceptance test hashes
3. System-clock calls inside backend/matching/ and backend/routing/
4. Readiness or hospital seed data missing provenance
5. Hardcoded hospital or case IDs in logic code (backend/matching, routing, prealert, ingest)
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.verify_frozen import main as verify_frozen_main


SKIP_PATTERNS = [
    re.compile(r"pytest\.mark\.(skip|skipif|xfail)\b"),
    re.compile(r"@unittest\.skip\b"),
    re.compile(r"\btest\.(skip|fixme)\("),
]

CLOCK_PATTERNS = [
    re.compile(r"\bdatetime\.(now|utcnow)\("),
    re.compile(r"\bdate\.today\("),
    re.compile(r"\btime\.(time|monotonic|perf_counter)\("),
]

HARDCODED_ID_PATTERNS = [
    re.compile(r"""['"](HOSP_|MUM-|TV-|CASE-)[A-Za-z0-9_-]*['"]"""),
    re.compile(r"""['"](KEM|Lilavati|Kokilaben|Hinduja|Nanavati|Sion|Nair|Cooper|Jaslok|Breach Candy)['"]""", re.IGNORECASE),
]


def scan_files(base: Path, suffixes: tuple[str, ...]) -> list[Path]:
    if not base.exists():
        return []
    return sorted(p for p in base.rglob("*") if p.is_file() and p.suffix in suffixes and "__pycache__" not in p.parts)


def main() -> int:
    issues: list[str] = []

    print("=== 1. Checking for skipped / xfail tests ===")
    skip_hits: list[str] = []
    for p in scan_files(ROOT / "tests", (".py", ".ts", ".tsx", ".js")):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for idx, line in enumerate(text.splitlines(), 1):
            for pat in SKIP_PATTERNS:
                if pat.search(line):
                    skip_hits.append(f"{p.relative_to(ROOT)}:{idx}: {line.strip()}")
    if skip_hits:
        print("FOUND skipped/xfail tests:")
        for h in skip_hits:
            print(f"  {h}")
        issues.extend(skip_hits)
    else:
        print("OK: 0 skipped or xfail tests found.")

    print("\n=== 2. Checking frozen acceptance test hashes ===")
    if verify_frozen_main() != 0:
        issues.append("Frozen acceptance test hash mismatch")

    print("\n=== 3. Checking for system-clock calls in matching/ and routing/ ===")
    clock_hits: list[str] = []
    for sub in ("backend/matching", "backend/routing"):
        for p in scan_files(ROOT / sub, (".py",)):
            text = p.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                for pat in CLOCK_PATTERNS:
                    if pat.search(line):
                        clock_hits.append(f"{p.relative_to(ROOT)}:{idx}: {line.strip()}")
    if clock_hits:
        print("FOUND system-clock calls in matching/routing:")
        for h in clock_hits:
            print(f"  {h}")
        issues.extend(clock_hits)
    else:
        print("OK: 0 system-clock calls in backend/matching/ and backend/routing/.")

    print("\n=== 4. Checking readiness & citypack provenance ===")
    prov_hits: list[str] = []
    models_py = ROOT / "backend" / "models.py"
    if models_py.exists():
        text = models_py.read_text(encoding="utf-8")
        if "provenance:" not in text:
            prov_hits.append("backend/models.py missing provenance fields")
    citypacks_dir = ROOT / "citypacks"
    if citypacks_dir.exists():
        for csv_path in citypacks_dir.glob("*/hospitals.csv"):
            with open(csv_path, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row_num, row in enumerate(reader, 2):
                    if not row.get("provenance_name_coords") or not row.get("provenance_capabilities") or not row.get("source_ref"):
                        prov_hits.append(f"{csv_path.relative_to(ROOT)}:{row_num}: missing provenance or source_ref")
    if prov_hits:
        print("FOUND provenance gaps:")
        for h in prov_hits:
            print(f"  {h}")
        issues.extend(prov_hits)
    else:
        print("OK: All checked models and seeded hospital rows have provenance and source_ref.")

    print("\n=== 5. Checking for hardcoded hospital or case IDs in logic code ===")
    id_hits: list[str] = []
    for sub in ("backend/matching", "backend/routing", "backend/prealert", "backend/ingest"):
        for p in scan_files(ROOT / sub, (".py",)):
            text = p.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                for pat in HARDCODED_ID_PATTERNS:
                    if pat.search(line):
                        id_hits.append(f"{p.relative_to(ROOT)}:{idx}: {line.strip()}")
    if id_hits:
        print("FOUND hardcoded hospital/case IDs in logic code:")
        for h in id_hits:
            print(f"  {h}")
        issues.extend(id_hits)
    else:
        print("OK: 0 hardcoded hospital or case IDs in logic code.")

    print("\n=== Audit Summary ===")
    if issues:
        print(f"AUDIT FAILED with {len(issues)} issue(s).")
        return 1
    print("AUDIT PASSED (0 issues).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
