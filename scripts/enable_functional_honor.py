#!/usr/bin/env python3
"""Enable the reviewed honor rollback after gathering diagnostic instrumentation."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: enable_functional_honor.py <path-to-main.c>")

path = Path(sys.argv[1])
source = path.read_text(encoding="utf-8")

def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {count}")
    source = source.replace(old, new, 1)

replace_once(
    "#define FB_DIAGNOSTIC_READ_ONLY 1",
    "#define FB_DIAGNOSTIC_READ_ONLY 0",
    "enable guarded runtime writes",
)
replace_once(
    "(write disabled)",
    "(rollback applied)",
    "update honor log",
)
replace_once(
    "/* Temporary diagnostic build: observe the honor and identity globals but\n"
    "     * do not write script globals, stats, or NPC decorators until the console\n"
    "     * confirms the target slots and mask detector. */",
    "/* Functional mode: preserve the honor floor while masked and apply the\n"
    "     * victim-level decorator as a secondary guard. */",
    "update honor mode comment",
)
replace_once(
    "mode=read-only",
    "mode=functional",
    "update build mode marker",
)

path.write_text(source, encoding="utf-8")
if "#define FB_DIAGNOSTIC_READ_ONLY 0" not in source:
    raise SystemExit("functional guard was not enabled")
if "mode=read-only" in source:
    raise SystemExit("stale read-only marker remains")
print("Enabled functional honor rollback and victim decorators")
