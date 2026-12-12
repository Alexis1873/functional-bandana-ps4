#!/usr/bin/env python3
"""Add the PS4-verified DECOR_REGISTER path and remove the unverified PC global guard."""
from pathlib import Path
import re
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_decor_register.py <port-root>")

root = Path(sys.argv[1])
offsets_path = root / "src/offsets.h"
natives_path = root / "src/natives.h"
main_path = root / "src/main.c"

def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {count}: {old[:100]!r}")
    return source.replace(old, new, 1)

# Target EBOOT registration-table handlers for CUSA03041 01.32.
# These offsets are the registration LEA destinations minus the 0x4000
# EBOOT file-to-runtime mapping independently confirmed against the other
# DECOR native handlers already present in offsets.h.
offsets = offsets_path.read_text(encoding="utf-8")
offsets = replace_once(
    offsets,
    "#define OFF_GET_PED_NEARBY_PEDS             0x213BD50ULL\n",
    "#define OFF_GET_PED_NEARBY_PEDS             0x213BD50ULL\n"
    "#define OFF_DECOR_REGISTER                  0x1E17810ULL\n"
    "#define OFF_DECOR_IS_REGISTERED_AS_TYPE     0x1E17898ULL\n",
    "offsets.h: native offsets",
)
offsets = replace_once(
    offsets,
    "#define HASH_GET_PED_NEARBY_PEDS            0x23F8F5FC7E8C4A6BULL\n",
    "#define HASH_GET_PED_NEARBY_PEDS            0x23F8F5FC7E8C4A6BULL\n"
    "#define HASH_DECOR_REGISTER                 0x0B253D644E3C36B3ULL\n"
    "#define HASH_DECOR_IS_REGISTERED_AS_TYPE    0x72355278C069F272ULL\n",
    "offsets.h: native hashes",
)
offsets_path.write_text(offsets, encoding="utf-8")

natives = natives_path.read_text(encoding="utf-8")
needle = "static inline int gh_decor_exist_on(uint64_t base, int32_t entity,\n                                    const char *name) {\n"
insert = (
    "static inline void gh_decor_register(uint64_t base, const char *name,\n"
    "                                     uint32_t type) {\n"
    "    const uint64_t args[2] = {\n"
    "        (uint64_t)(uintptr_t)name, type\n"
    "    };\n"
    "    (void)nat_call(base, OFF_DECOR_REGISTER, args, 2u);\n"
    "}\n\n"
    "static inline int gh_decor_is_registered_as_type(uint64_t base,\n"
    "                                                  const char *name,\n"
    "                                                  uint32_t type) {\n"
    "    const uint64_t args[2] = {\n"
    "        (uint64_t)(uintptr_t)name, type\n"
    "    };\n"
    "    return (int)nat_call(base, OFF_DECOR_IS_REGISTERED_AS_TYPE, args, 2u);\n"
    "}\n\n"
    + needle
)
natives = replace_once(natives, needle, insert, "natives.h: decorator wrappers")
natives_path.write_text(natives, encoding="utf-8")

main = main_path.read_text(encoding="utf-8")
main = replace_once(main, '#include "honor_global_logic.h"\n', "", "main.c: obsolete global-logic include")
main = replace_once(
    main,
    "static HonorGlobalState g_honor_state = {0};\n"
    "static int g_honor_global_status_logged = 0;\n"
    "static int g_honor_guard_active = 0;\n"
    "static int32_t g_honor_guard_value = 0;\n",
    "static int g_honor_decorator_ready = 0;\n",
    "main.c: obsolete global-guard state",
)
main, n = re.subn(
    r"// Global_40 \+ 11095 \+ 35 stores current honor.*?static void refresh_honor_global\(int masked\) \{.*?\n\}\n\n",
    "",
    main,
    count=1,
    flags=re.S,
)
if n != 1:
    raise SystemExit(f"main.c: expected to remove one disabled global helper, found {n}")

needle = "static void mark_honor_neutral_ped(int32_t ped) {\n"
insert = (
    "static int ensure_honor_override_decorator(void) {\n"
    "    /* DECOR_TYPE_INT is 3 in the RDR2 decorator type enum. */\n"
    "    if (g_honor_decorator_ready) return 1;\n"
    "    if (gh_decor_is_registered_as_type(g_base, g_honor_override_decorator, 3u)) {\n"
    "        g_honor_decorator_ready = 1;\n"
    "        return 1;\n"
    "    }\n\n"
    "    gh_decor_register(g_base, g_honor_override_decorator, 3u);\n"
    "    if (!gh_decor_is_registered_as_type(g_base, g_honor_override_decorator, 3u))\n"
    "        return 0;\n\n"
    "    g_honor_decorator_ready = 1;\n"
    "    return 1;\n"
    "}\n\n"
    + needle
)
main = replace_once(main, needle, insert, "main.c: decorator registration guard")
main = replace_once(
    main,
    "static void scan_and_mark_honor_peds(int32_t player_ped) {\n"
    "    if (!g_base || player_ped <= 0) return;\n",
    "static void scan_and_mark_honor_peds(int32_t player_ped) {\n"
    "    if (!g_base || player_ped <= 0 || !ensure_honor_override_decorator()) return;\n",
    "main.c: gate honor scan on verified decorator registration",
)
main, n = re.subn(
    r"/\*\n \* Honor is Global_40 \+ 11095 \+ 35 \(raw script-global index 11170\).*?"
    r"static void refresh_honor_global_guard\(int masked\) \{.*?\n\}\n\n",
    "",
    main,
    count=1,
    flags=re.S,
)
if n != 1:
    raise SystemExit(f"main.c: expected to remove one unverified global guard, found {n}")
main = replace_once(
    main,
    "    refresh_honor_global_guard(wearing_mask);\n",
    "",
    "main.c: remove unverified honor-global write",
)
main = replace_once(
    main,
    "        refresh_honor_global_guard(0);\n",
    "",
    "main.c: remove obsolete honor-global reset",
)
main = replace_once(
    main,
    "        g_honor_guard_active = 0;\n",
    "",
    "main.c: remove obsolete ped-change guard reset",
)
needle = (
    "    static const uint8_t sig_decor_remove[] = {\n"
    "        0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41, 0x56,\n"
    "        0x53, 0x48, 0x83, 0xEC, 0x18, 0x4C, 0x8B, 0x3D\n"
    "    };\n"
)
insert = needle + (
    "    static const uint8_t sig_decor_register[] = {\n"
    "        0x55, 0x48, 0x89, 0xE5, 0x41, 0x56, 0x53, 0x48,\n"
    "        0x8B, 0x47, 0x10, 0x48, 0x8B, 0x1D, 0xF6, 0x3E\n"
    "    };\n"
    "    static const uint8_t sig_decor_is_registered_as_type[] = {\n"
    "        0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90,\n"
    "        0x55, 0x48, 0x89, 0xE5, 0x41, 0x56, 0x53, 0x48\n"
    "    };\n"
)
main = replace_once(main, needle, insert, "main.c: native signatures")
needle = (
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_GET_PED_NEARBY_PEDS),\n"
    "                                  sig_get_ped_nearby_peds,\n"
    "                                  sizeof(sig_get_ped_nearby_peds)) &&\n"
)
insert = needle + (
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_DECOR_REGISTER),\n"
    "                                  sig_decor_register, sizeof(sig_decor_register)) &&\n"
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_DECOR_IS_REGISTERED_AS_TYPE),\n"
    "                                  sig_decor_is_registered_as_type,\n"
    "                                  sizeof(sig_decor_is_registered_as_type)) &&\n"
)
main = replace_once(main, needle, insert, "main.c: verify decorator entrypoints")
main = replace_once(
    main,
    "    g_honor_state.active = 0;\n"
    "    g_honor_state.last_value = 0;\n"
    "    g_honor_guard_active = 0;\n"
    "    g_honor_guard_value = 0;\n",
    "    g_honor_decorator_ready = 0;\n",
    "main.c: shutdown honor state",
)
main = replace_once(
    main,
    "    g_honor_global_status_logged = 0;\n",
    "",
    "main.c: remove obsolete log state",
)
for token in (
    "refresh_honor_global_guard", "resolve_honor_value_slot",
    "g_honor_guard_active", "g_honor_guard_value",
    "g_honor_global_status_logged", "g_honor_state",
    "refresh_honor_global(",
):
    if token in main:
        raise SystemExit(f"main.c: unexpected obsolete reference remains: {token}")
main_path.write_text(main, encoding="utf-8")

print("Applied PS4 DECOR_REGISTER + DECOR_IS_REGISTERED_AS_TYPE guard")
