#!/usr/bin/env python3
"""Preserve original NPC witness flags and disable crime witnessing while masked."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_witness_flag.py <port-root>")

main_path = Path(sys.argv[1]) / "src/main.c"
source = main_path.read_text(encoding="utf-8")

def replace_once(text: str, old: str, new: str, label: str) -> str:
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {n}")
    return text.replace(old, new, 1)

source = replace_once(
    source,
    "#define HONOR_PED_TRACK_CAPACITY 512u\n",
    "#define HONOR_PED_TRACK_CAPACITY 512u\n"
    "#define PED_CONFIG_FLAG_CANT_WITNESS_CRIMES 146u\n",
    "define PCF_CantWitnessCrimes",
)
source = replace_once(
    source,
    "typedef struct {\n"
    "    int32_t ped;\n"
    "    int32_t original_value;\n"
    "    uint8_t had_original;\n"
    "    uint8_t consumed_by_game;\n"
    "    uint8_t used;\n"
    "    uint8_t _pad;\n"
    "} HonorPedRecord;\n",
    "typedef struct {\n"
    "    int32_t ped;\n"
    "    int32_t original_value;\n"
    "    uint8_t had_original;\n"
    "    uint8_t consumed_by_game;\n"
    "    uint8_t used;\n"
    "    uint8_t _pad;\n"
    "} HonorPedRecord;\n\n"
    "typedef struct {\n"
    "    int32_t ped;\n"
    "    uint8_t original_value;\n"
    "    uint8_t used;\n"
    "    uint8_t _pad[2];\n"
    "} WitnessPedRecord;\n",
    "add witness record type",
)
source = replace_once(
    source,
    "static HonorPedRecord g_honor_ped_records[HONOR_PED_TRACK_CAPACITY];\n",
    "static HonorPedRecord g_honor_ped_records[HONOR_PED_TRACK_CAPACITY];\n"
    "static WitnessPedRecord g_witness_ped_records[HONOR_PED_TRACK_CAPACITY];\n",
    "add witness record storage",
)

anchor = "static void scan_and_mark_honor_peds(int32_t player_ped) {\n"
helpers = """static int find_witness_ped_record(int32_t ped) {
    for (uint32_t i = 0; i < HONOR_PED_TRACK_CAPACITY; ++i) {
        if (g_witness_ped_records[i].used &&
            g_witness_ped_records[i].ped == ped) return (int)i;
    }
    return -1;
}

static void mark_ped_unable_to_witness_crimes(int32_t ped) {
    if (!g_base || ped <= 0 || find_witness_ped_record(ped) >= 0) return;

    /* Preserve peds already configured by the game or another plugin. */
    if (gh_get_ped_config_flag(g_base, ped,
                               PED_CONFIG_FLAG_CANT_WITNESS_CRIMES, 1)) return;

    int slot = -1;
    for (uint32_t i = 0; i < HONOR_PED_TRACK_CAPACITY; ++i) {
        if (!g_witness_ped_records[i].used) {
            slot = (int)i;
            break;
        }
    }
    if (slot < 0) return;

    gh_set_ped_config_flag(g_base, ped,
                           PED_CONFIG_FLAG_CANT_WITNESS_CRIMES, 1);
    if (!gh_get_ped_config_flag(g_base, ped,
                                PED_CONFIG_FLAG_CANT_WITNESS_CRIMES, 1)) return;

    WitnessPedRecord *record = &g_witness_ped_records[(uint32_t)slot];
    record->ped = ped;
    record->original_value = 0u;
    record->used = 1u;
    record->_pad[0] = 0u;
    record->_pad[1] = 0u;
}

static void restore_witness_ped_flags(void) {
    if (!g_base) return;
    for (uint32_t i = 0; i < HONOR_PED_TRACK_CAPACITY; ++i) {
        WitnessPedRecord *record = &g_witness_ped_records[i];
        if (!record->used) continue;
        if (gh_does_entity_exist(g_base, record->ped) &&
            gh_get_ped_config_flag(g_base, record->ped,
                                   PED_CONFIG_FLAG_CANT_WITNESS_CRIMES, 1)) {
            gh_set_ped_config_flag(g_base, record->ped,
                                   PED_CONFIG_FLAG_CANT_WITNESS_CRIMES,
                                   record->original_value);
        }
        memset(record, 0, sizeof(*record));
    }
}

"""
source = replace_once(source, anchor, helpers + anchor, "insert witness flag helpers")
source = replace_once(
    source,
    "    if (!g_base || player_ped <= 0 || !ensure_honor_override_decorator()) return;",
    "    if (!g_base || player_ped <= 0) return;",
    "keep witness suppression independent from honor decorator registration",
)
source = replace_once(
    source,
    "        mark_honor_neutral_ped(nearby_ped);\n",
    "        mark_honor_neutral_ped(nearby_ped);\n",
    "temporary honor marking anchor",
)
source = replace_once(
    source,
    "        mark_honor_neutral_ped(nearby_ped);\n",
    "        mark_ped_unable_to_witness_crimes(nearby_ped);\n"
    "        mark_honor_neutral_ped(nearby_ped);\n",
    "mark nearby witnesses while masked",
)
source = replace_once(
    source,
    "static void restore_honor_ped_decorators(void) {\n"
    "    if (!g_base || g_honor_ped_record_count == 0u) return;",
    "static void restore_honor_ped_decorators(void) {\n"
    "    if (!g_base) return;",
    "restore both tracked NPC modifications even if honor table is empty",
)
source = replace_once(
    source,
    "    g_honor_ped_record_count = 0u;\n"
    "}\n\n\n\n/* Story Mode honor lives",
    "    g_honor_ped_record_count = 0u;\n"
    "    restore_witness_ped_flags();\n"
    "}\n\n\n\n/* Story Mode honor lives",
    "restore witness flags when mask is removed",
)
source = replace_once(
    source,
    "static void plugin_shutdown(void) {\n"
    "    // Detour_Destroy() restores original bytes and releases each stub.\n"
    "    printf(\"[FunctionalBandana] unloading\\n\");",
    "static void plugin_shutdown(void) {\n"
    "    // Restore every NPC value while the game base and native entries remain valid.\n"
    "    restore_honor_ped_decorators();\n"
    "    // Detour_Destroy() restores original bytes and releases each stub.\n"
    "    printf(\"[FunctionalBandana] unloading\\n\");",
    "restore changes on plugin unload",
)
source = replace_once(
    source,
    "    memset(g_honor_ped_records, 0, sizeof(g_honor_ped_records));\n",
    "    memset(g_honor_ped_records, 0, sizeof(g_honor_ped_records));\n"
    "    memset(g_witness_ped_records, 0, sizeof(g_witness_ped_records));\n",
    "clear witness records on unload",
)

for required in [
    "PED_CONFIG_FLAG_CANT_WITNESS_CRIMES 146u",
    "mark_ped_unable_to_witness_crimes(nearby_ped)",
    "restore_witness_ped_flags();",
    "gh_get_ped_config_flag(g_base, ped",
    "gh_set_ped_config_flag(g_base, ped",
]:
    if required not in source:
        raise SystemExit(f"verification failed: {required}")

main_path.write_text(source, encoding="utf-8")
print("Applied reversible PCF_CantWitnessCrimes flag for nearby peds while masked")
