#!/usr/bin/env bash
set -euo pipefail

# Mechanical test-suite & source-file health gate (non-increasing anti-ratchet ceilings):
# 1. Production source files (core/, web/src/, mac/) must stay <= 1,200 LOC
#    (excluding auto-generated web/src/api/schema.d.ts).
# 2. Test files (core/tests/, web/tests/, web/e2e/, mac/Tests/) must stay <= 1,500 LOC.
# 3. No phase/round/ticket fragment filenames (Stage2*, Round3*, test_stage4_*, *-r2*).
# 4. No test files misplaced inside production package core/ttsapi/.
# 5. Web tests must not readFileSync-scan web/src/ source text.
# 6. mac/TTSStudio.xcodeproj/project.pbxproj & TTSStudio.xcscheme must match disk Swift files & target UUIDs.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

python3 - <<'PY'
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

MAX_PROD_LINES = 1200
MAX_TEST_LINES = 1500

GENERATED_PROD_EXCLUDES = {
    "web/src/api/schema.d.ts",
}

FRAGMENT_NAME_RE = re.compile(
    r"(?:^|[_/-])(?:stage|round|phase|issue|bug|pr)[0-9]+|-r[0-9]+\.",
    re.IGNORECASE,
)
WEB_SRC_READ_RE = re.compile(
    r"readFileSync\s*\([^)]*(?:['\"`][^'\"`]*\bsrc/|['\"`]\.\./src/)",
)

out = subprocess.check_output(["git", "ls-files", "-z"])
tracked = [os.fsdecode(p) for p in out.split(b"\x00") if p]

violations: list[str] = []


def line_count(rel: str) -> int:
    p = Path(rel)
    if not p.is_file():
        return 0
    with p.open("rb") as f:
        return sum(1 for _ in f)


def is_prod_source(rel: str) -> bool:
    if rel in GENERATED_PROD_EXCLUDES:
        return False
    if rel.startswith(("core/ttsapi/", "core/colab/")) and rel.endswith(".py"):
        return True
    if rel.startswith("web/src/") and rel.endswith((".ts", ".tsx")):
        return True
    if rel.startswith(("mac/App/", "mac/Models/", "mac/Services/", "mac/Stores/", "mac/Views/")) and rel.endswith(".swift"):
        return True
    return False


def is_test_source(rel: str) -> bool:
    if rel.startswith("core/tests/") and rel.endswith(".py"):
        return True
    if rel.startswith(("web/tests/", "web/e2e/")) and rel.endswith((".ts", ".tsx", ".mjs", ".js")):
        return True
    if rel.startswith("mac/Tests/") and rel.endswith(".swift"):
        return True
    return False


for rel in sorted(tracked):
    p = Path(rel)
    if not p.exists() or p.is_symlink():
        continue

    if rel.startswith("core/ttsapi/") and rel.endswith(".py"):
        name = p.name
        if name.startswith("test_") or name.endswith("_test.py"):
            violations.append(f"[misplaced-core-test] {rel}: move tests under core/tests/")

    if is_prod_source(rel):
        n = line_count(rel)
        if n > MAX_PROD_LINES:
            violations.append(f"[prod-loc-ceiling] {rel}: {n} lines exceeds {MAX_PROD_LINES}")

    if is_test_source(rel):
        n = line_count(rel)
        if n > MAX_TEST_LINES:
            violations.append(f"[test-loc-ceiling] {rel}: {n} lines exceeds {MAX_TEST_LINES}")
        if FRAGMENT_NAME_RE.search(p.name):
            violations.append(
                f"[fragment-test-name] {rel}: name test files after domain behavior, not phases/rounds/tickets"
            )
        if rel.startswith(("web/tests/", "web/e2e/")):
            txt = p.read_text(encoding="utf-8", errors="replace")
            if WEB_SRC_READ_RE.search(txt):
                violations.append(f"[cement-readFileSync] {rel}: do not readFileSync-scan web/src/ source files")

pbx_path = Path("mac/TTSStudio.xcodeproj/project.pbxproj")
if pbx_path.is_file():
    pbx_text = pbx_path.read_text(encoding="utf-8", errors="replace")
    pbx_swift = set(
        re.findall(
            r"isa = PBXFileReference;[^}]*?(?:name|path) = \"?([A-Za-z0-9_+.-]+\.swift)\"?;",
            pbx_text,
        )
    )
    mac_dirs = ("mac/App/", "mac/Models/", "mac/Services/", "mac/Stores/", "mac/Views/", "mac/Tests/")
    disk_swift_paths = [
        rel for rel in tracked if rel.startswith(mac_dirs) and rel.endswith(".swift") and Path(rel).is_file()
    ]
    disk_swift_names = {Path(rel).name for rel in disk_swift_paths}
    missing_in_pbx = sorted(disk_swift_names - pbx_swift)
    stale_in_pbx = sorted(pbx_swift - disk_swift_names)
    if missing_in_pbx:
        violations.append(
            "[xcodeproj-missing-swift] run `make mac-project`: missing " + ", ".join(missing_in_pbx)
        )
    if stale_in_pbx:
        violations.append(
            "[xcodeproj-stale-swift] run `make mac-project`: stale " + ", ".join(stale_in_pbx)
        )

    native_targets = {
        m.group(2).strip(): m.group(1)
        for m in re.finditer(r"([0-9A-F]{24}) /\* ([^*]+) \*/ = \{\s*isa = PBXNativeTarget;", pbx_text)
    }
    scheme_path = Path("mac/TTSStudio.xcodeproj/xcshareddata/xcschemes/TTSStudio.xcscheme")
    if scheme_path.is_file():
        stxt = scheme_path.read_text(encoding="utf-8", errors="replace")
        refs = re.findall(
            r'BlueprintIdentifier = "([0-9A-F]{24})"\s+BuildableName = "[^"]+"\s+BlueprintName = "([^"]+)"',
            stxt,
        )
        if not refs:
            violations.append("[xcscheme-invalid] no BuildableReference entries found in TTSStudio.xcscheme")
        for bp_id, bp_name in refs:
            expected_id = native_targets.get(bp_name)
            if expected_id != bp_id:
                violations.append(
                    f"[xcscheme-target-mismatch] {bp_name} has BlueprintIdentifier={bp_id} "
                    f"but project.pbxproj PBXNativeTarget is {expected_id} (run `make mac-project`)"
                )

if violations:
    print("TEST & SOURCE HEALTH CHECK FAILED:", file=sys.stderr)
    for v in violations:
        print(" ", v, file=sys.stderr)
    sys.exit(1)

print(
    f"check-test-health: OK (prod<={MAX_PROD_LINES} LOC, test<={MAX_TEST_LINES} LOC, "
    "0 fragment tests, 0 cement scans, xcodeproj+xcscheme in sync)"
)
PY
