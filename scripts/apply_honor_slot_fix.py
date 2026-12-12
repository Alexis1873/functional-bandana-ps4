#!/usr/bin/env python3
"""Write honor values as complete signed 64-bit VM global slots and stat args."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_honor_slot_fix.py <src/main.c>")

path = Path(sys.argv[1])
s = path.read_text(encoding="utf-8")

def rep(old: str, new: str, label: str) -> None:
    global s
    n = s.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, got {n}")
    s = s.replace(old, new, 1)

rep(
    """static volatile int32_t *get_story_honor_slot(uint32_t global_id) {
    volatile uint64_t *slot = gh_get_global_ptr_mut(g_base, global_id);
    return (volatile int32_t *)slot; /* low dword of the VM's 8-byte slot */
}""",
    """static volatile uint64_t *get_story_honor_slot(uint32_t global_id) {
    return gh_get_global_ptr_mut(g_base, global_id);
}""",
    "use full-width honor slot"
)
rep(
    "(uint64_t)(uint32_t)value, 1u",
    "(uint64_t)(int64_t)value, 1u",
    "sign-extend signed honor stat argument"
)
rep(
    """            *get_story_honor_slot(GLOBAL_HONOR_VALUE) = g_honor_global_baseline;
            write_honor_current_stat(g_honor_global_baseline);""",
    """            volatile uint64_t *honor_slot =
                get_story_honor_slot(GLOBAL_HONOR_VALUE);
            if (!honor_slot) {
                printf("[FunctionalBandana] DIAG honor rollback skipped: global slot unavailable\\\\n");
                g_honor_global_active = 0;
                return;
            }
            *honor_slot = (uint64_t)(int64_t)g_honor_global_baseline;
            write_honor_current_stat(g_honor_global_baseline);""",
    "write full signed 64-bit honor slot"
)

if "(volatile int32_t *)slot" in s:
    raise SystemExit("32-bit honor-slot cast remains")
if "(uint64_t)(uint32_t)value, 1u" in s:
    raise SystemExit("zero-extended signed stat argument remains")
if "*honor_slot = (uint64_t)(int64_t)g_honor_global_baseline;" not in s:
    raise SystemExit("full-width honor store missing")

path.write_text(s, encoding="utf-8")
print("Applied full-width signed honor slot and stat writes")
