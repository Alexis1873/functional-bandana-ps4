#!/usr/bin/env python3
"""Use the verified RDR2 PS4 Story Mode honor global + HONOR_CURRENT stat."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_global_honor_guard.py <port-root>")

root = Path(sys.argv[1])
offsets_path = root / "src/offsets.h"
main_path = root / "src/main.c"

def replace_once(source: str, old: str, new: str, label: str) -> str:
    n = source.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {n}")
    return source.replace(old, new, 1)

offsets = offsets_path.read_text(encoding="utf-8")
offsets = replace_once(
    offsets,
    "#define OFF_DOES_ENTITY_EXIST               0x1E5A450ULL\n",
    "#define OFF_DOES_ENTITY_EXIST               0x1E5A450ULL\n"
    "#define OFF_STAT_ID_SET_INT                 0x221B990ULL\n",
    "offsets.h: add verified STAT_ID_SET_INT handler",
)
offsets = replace_once(
    offsets,
    "#define HASH_DOES_ENTITY_EXIST              0xD42BD6EB2E0F1677ULL\n",
    "#define HASH_DOES_ENTITY_EXIST              0xD42BD6EB2E0F1677ULL\n"
    "#define HASH_STAT_ID_SET_INT                0xA4DDF5DF95E65EEEULL\n"
    "#define HASH_HONOR_CURRENT                  0x89587B4Eu\n",
    "offsets.h: add stat hashes",
)
offsets_path.write_text(offsets, encoding="utf-8")

main = main_path.read_text(encoding="utf-8")

# The native prologue was read from the exact CUSA03041 1.32 EBOOT at VA
# 0x221B990 (file offset 0x221F990, PT_LOAD bias 0x4000).
needle = (
    "    static const uint8_t sig_does_entity_exist[] = {\n"
    "        0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41, 0x56,\n"
    "        0x53, 0x48, 0x83, 0xEC, 0x18, 0x4C, 0x8B, 0x35\n"
    "    };\n"
)
insert = needle + (
    "    static const uint8_t sig_stat_id_set_int[] = {\n"
    "        0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41, 0x56,\n"
    "        0x41, 0x54, 0x53, 0x48, 0x83, 0xEC, 0x20, 0x4C\n"
    "    };\n"
)
main = replace_once(main, needle, insert, "main.c: add stat native signature")

needle = (
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_DOES_ENTITY_EXIST),\n"
    "                                  sig_does_entity_exist, sizeof(sig_does_entity_exist));\n"
)
insert = (
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_DOES_ENTITY_EXIST),\n"
    "                                  sig_does_entity_exist, sizeof(sig_does_entity_exist)) &&\n"
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_STAT_ID_SET_INT),\n"
    "                                  sig_stat_id_set_int, sizeof(sig_stat_id_set_int));\n"
)
main = replace_once(main, needle, insert, "main.c: verify stat native")

guard = r'''
/* Story Mode honor lives in Global_40.f_11095.f_35. A second PS4 GoldHEN
 * implementation independently uses the same raw global IDs and block table
 * on RDR2 1.32, and the IDs/handler offsets below are checked against this
 * CUSA03041 EBOOT. Do not write anything until both globals are published. */
static int g_honor_global_active = 0;
static int32_t g_honor_global_baseline = 0;

static volatile int32_t *get_story_honor_slot(uint32_t global_id) {
    volatile uint64_t *slot = gh_get_global_ptr_mut(g_base, global_id);
    return (volatile int32_t *)slot; /* low dword of the VM's 8-byte slot */
}

static int32_t get_story_honor_limit(void) {
    volatile int32_t *unlock = get_story_honor_slot(GLOBAL_HONOR_RANGE_FLAG);
    if (!unlock) return 240;
    return ((*unlock & (1 << 6)) != 0) ? 320 : 240;
}

static void write_honor_current_stat(int32_t value) {
    uint64_t stat_id[2] __attribute__((aligned(16))) = {
        HASH_HONOR_CURRENT, 0u
    };
    const uint64_t args[3] = {
        (uint64_t)(uintptr_t)stat_id, (uint64_t)(uint32_t)value, 1u
    };
    (void)nat_call(g_base, OFF_STAT_ID_SET_INT, args, 3u);
}

static void refresh_honor_global_guard(int masked) {
    if (!masked) {
        g_honor_global_active = 0;
        return;
    }

    volatile int32_t *honor = get_story_honor_slot(GLOBAL_HONOR_VALUE);
    volatile int32_t *unlock = get_story_honor_slot(GLOBAL_HONOR_RANGE_FLAG);
    if (!honor || !unlock) {
        g_honor_global_active = 0;
        return;
    }

    const int32_t limit = ((*unlock & (1 << 6)) != 0) ? 320 : 240;
    const int32_t current = *honor;
    if (current < -limit || current > limit) {
        g_honor_global_active = 0;
        return;
    }

    if (!g_honor_global_active) {
        g_honor_global_baseline = current;
        g_honor_global_active = 1;
        return;
    }

    if (current < g_honor_global_baseline) {
        /* Restore the story global and its HONOR_CURRENT statistic together. */
        *honor = g_honor_global_baseline;
        write_honor_current_stat(g_honor_global_baseline);
    } else if (current > g_honor_global_baseline) {
        /* Positive honor gains are retained and become the new floor. */
        g_honor_global_baseline = current;
    }
}
'''
anchor = "static void apply_honor_controls(int ped, int wearing_mask) {\n"
main = replace_once(main, anchor, guard + "\n" + anchor,
                    "main.c: insert verified story-honor guard")

main = replace_once(
    main,
    "    (void)ensure_honor_override_decorator();\n",
    "    refresh_honor_global_guard(wearing_mask);\n"
    "    (void)ensure_honor_override_decorator();\n",
    "main.c: run honor-global guard on every player-ped callback",
)

# The global guard runs every GET_PLAYER_PED callback. The nearby-ped decorator
# path is retained only as a lightweight secondary fallback, not every call.
main = replace_once(
    main,
    "#define HONOR_PED_SCAN_INTERVAL_CALLS 1u\n",
    "#define HONOR_PED_SCAN_INTERVAL_CALLS 128u\n",
    "main.c: throttle secondary nearby-ped decorator scan",
)
main = replace_once(
    main,
    "        g_honor_ped_scan_throttle = 0u;\n"
    "        return;\n",
    "        g_honor_ped_scan_throttle = 0u;\n"
    "        g_honor_global_active = 0;\n"
    "        return;\n",
    "main.c: reset honor baseline when player ped is missing",
)
main = replace_once(
    main,
    "        g_honor_ped_scan_throttle = 0u;\n"
    "    } else if (!force_scan &&\n",
    "        g_honor_ped_scan_throttle = 0u;\n"
    "        g_honor_global_active = 0;\n"
    "    } else if (!force_scan &&\n",
    "main.c: reset honor baseline on player ped change",
)
main = replace_once(
    main,
    "    g_honor_ped_scan_throttle = 0u;\n"
    "}\n\n// GoldHEN Plugin Loader",
    "    g_honor_ped_scan_throttle = 0u;\n"
    "    g_honor_global_active = 0;\n"
    "    g_honor_global_baseline = 0;\n"
    "}\n\n// GoldHEN Plugin Loader",
    "main.c: clear honor guard on shutdown",
)

assert "refresh_honor_global_guard(wearing_mask);" in main
assert "OFF_STAT_ID_SET_INT" in main
assert "HASH_HONOR_CURRENT" in main
assert "GLOBAL_HONOR_VALUE" in main
assert "HONOR_PED_SCAN_INTERVAL_CALLS 128u" in main
main_path.write_text(main, encoding="utf-8")
print("Applied verified Global_40 honor rollback + HONOR_CURRENT stat synchronization")
