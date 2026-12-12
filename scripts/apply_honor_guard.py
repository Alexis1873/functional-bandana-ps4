#!/usr/bin/env python3
"""Inject the guarded honor-global rollback into the already patched PRX source."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_honor_guard.py <path-to-main.c>")

path = Path(sys.argv[1])
source = path.read_text(encoding="utf-8")

def replace_once(old: str, new: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"expected exactly one occurrence of {old!r}, found {count}")
    source = source.replace(old, new, 1)

replace_once(
    "static int g_honor_global_status_logged = 0;\n",
    "static int g_honor_global_status_logged = 0;\n"
    "static int g_honor_guard_active = 0;\n"
    "static int32_t g_honor_guard_value = 0;\n",
)

guard = r'''
/*
 * Honor is Global_40 + 11095 + 35 (raw script-global index 11170).
 * The table pointer and loaded-block byte were verified in the target
 * CUSA03041 1.32 EBOOT. Only the low 32-bit integer cell is touched.
 *
 * While the mask is active, remember the highest honor value reached.
 * Negative changes are rolled back; positive changes become the new baseline.
 */
static volatile int32_t *resolve_honor_value_slot(void) {
    const uint32_t index = 11170u;
    const uint32_t block = index >> 18;
    const uint32_t slot = index & 0x3FFFFu;
    if (!g_base) return NULL;

    volatile uint8_t *loaded =
        (volatile uint8_t *)(g_base + 0x940F9B8ULL);
    if (block >= 64u || !loaded[block]) return NULL;

    uint64_t **blocks = (uint64_t **)(g_base + 0x940F7B8ULL);
    uint64_t *block_base = blocks[block];
    if (!block_base) return NULL;
    return (volatile int32_t *)(block_base + slot);
}

static void refresh_honor_global_guard(int masked) {
    if (!masked) {
        refresh_honor_global(0); /* retain the reviewed helper and its dependencies */
        g_honor_guard_active = 0;
        return;
    }

    volatile int32_t *honor = resolve_honor_value_slot();
    if (!honor) {
        g_honor_guard_active = 0;
        return;
    }

    int32_t current = *honor;
    /* A real story honor value is always within the game's -320..320 range. */
    if (current < -320 || current > 320) {
        g_honor_guard_active = 0;
        return;
    }

    if (!g_honor_guard_active) {
        g_honor_guard_value = current;
        g_honor_guard_active = 1;
        return;
    }

    if (current < g_honor_guard_value) {
        *honor = g_honor_guard_value;

        /* Keep HONOR_CURRENT in sync, as the game's honor code does. */
        uint64_t stat_id[2] __attribute__((aligned(16))) = {
            0x89587B4EULL, 0ULL
        };
        const uint64_t args[3] = {
            (uint64_t)(uintptr_t)stat_id,
            (uint64_t)(int64_t)g_honor_guard_value,
            1ULL
        };
        (void)nat_call(g_base, 0x221B990ULL, args, 3u);
    } else if (current > g_honor_guard_value) {
        g_honor_guard_value = current;
    }
}
'''

replace_once(
    "static void apply_honor_controls(int ped, int wearing_mask) {\n",
    guard + "\nstatic void apply_honor_controls(int ped, int wearing_mask) {\n",
)
replace_once(
    "refresh_honor_global(wearing_mask);",
    "refresh_honor_global_guard(wearing_mask);",
)
replace_once(
    "        refresh_honor_global(0);\n        return;",
    "        refresh_honor_global_guard(0);\n        return;",
)
replace_once(
    "g_honor_state.last_value = 0;\n",
    "g_honor_state.last_value = 0;\n"
    "    g_honor_guard_active = 0;\n"
    "    g_honor_guard_value = 0;\n",
)

replace_once(
    "    if (ped != g_last_scanned_ped) {\n        g_last_scanned_ped = ped;",
    "    if (ped != g_last_scanned_ped) {\n        g_honor_guard_active = 0;\n        g_last_scanned_ped = ped;",
)

path.write_text(source, encoding="utf-8")
print(f"Applied honor guard to {path}")
