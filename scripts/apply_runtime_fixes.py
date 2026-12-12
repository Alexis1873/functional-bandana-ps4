#!/usr/bin/env python3
"""Fix RDR2 PS4 mask asset detection and GET_PED_NEARBY_PEDS buffer layout."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_runtime_fixes.py <port-root>")

root = Path(sys.argv[1])
offsets_path = root / "src/offsets.h"
natives_path = root / "src/natives.h"
main_path = root / "src/main.c"
mask_path = root / "src/mask_components.h"


def replace_once(source: str, old: str, new: str, label: str) -> str:
    n = source.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {n}: {old[:120]!r}")
    return source.replace(old, new, 1)


# Recovered from the native-hash registration stub in the supplied
# CUSA03041 01.32 EBOOT: native hash 0xA9C28516A6DC9D56 resolves to file
# offset 0x2150320. Subtracting the PT_LOAD file offset 0x4000 gives
# runtime-relative handler offset 0x214C320.
offsets = offsets_path.read_text(encoding="utf-8")
offsets = replace_once(
    offsets,
    "#define OFF_IS_META_PED_USING_COMPONENT     0x21455E0ULL\n",
    "#define OFF_IS_META_PED_USING_COMPONENT     0x21455E0ULL\n"
    "#define OFF_GET_META_PED_ASSET_GUIDS        0x214C320ULL\n",
    "offsets.h: add GET_META_PED_ASSET_GUIDS offset",
)
offsets = replace_once(
    offsets,
    "#define HASH_IS_META_PED_USING_COMPONENT    0xFB4891BD7578CDC1ULL\n",
    "#define HASH_IS_META_PED_USING_COMPONENT    0xFB4891BD7578CDC1ULL\n"
    "#define HASH_GET_META_PED_ASSET_GUIDS       0xA9C28516A6DC9D56ULL\n"
    "#define HASH_PLAYER_ZERO_BANDANA           0x9F37DDC6u\n",
    "offsets.h: add GET_META_PED_ASSET_GUIDS hash",
)
offsets_path.write_text(offsets, encoding="utf-8")

natives = natives_path.read_text(encoding="utf-8")
needle = (
    "static inline int gh_is_using_component(uint64_t base, int ped, uint32_t hash) {\n"
    "    uint64_t a[2] = {(uint32_t)ped, hash};\n"
    "    return (int)nat_call(base, OFF_IS_META_PED_USING_COMPONENT, a, 2);\n"
    "}\n"
)
insert = needle + (
    "\n"
    "static inline int gh_get_meta_ped_asset_guids(uint64_t base, int32_t ped,\n"
    "                                               int32_t index, uint32_t *drawable,\n"
    "                                               uint32_t *albedo, uint32_t *normal,\n"
    "                                               uint32_t *material) {\n"
    "    if (!drawable || !albedo || !normal || !material) return 0;\n"
    "    const uint64_t args[6] = {\n"
    "        (uint32_t)ped, (uint32_t)index,\n"
    "        (uint64_t)(uintptr_t)drawable, (uint64_t)(uintptr_t)albedo,\n"
    "        (uint64_t)(uintptr_t)normal, (uint64_t)(uintptr_t)material\n"
    "    };\n"
    "    return (int)nat_call(base, OFF_GET_META_PED_ASSET_GUIDS, args, 6u);\n"
    "}\n"
)
natives = replace_once(natives, needle, insert, "natives.h: add asset GUID wrapper")
natives_path.write_text(natives, encoding="utf-8")

masks = mask_path.read_text(encoding="utf-8")
needle = '    "shop_component:neckwear_mask_up:"\n'
insert = (
    '    "shop_component:neckwear_mask_up:",\n'
    '    "player_zero_mask_001_shirt",\n'
    '    "mp_neckerchief_mr1_000_nude",\n'
    '    "mp_neckerchief_fr1_000_nude",\n'
    '    "mp_neckerchief_mr1_001_nude",\n'
    '    "mp_neckerchief_mr1_002_nude",\n'
    '    "mp_neckerchief_mr1_003_nude",\n'
)
masks = replace_once(masks, needle, insert, "mask_components.h: add bandana drawables")
masks = masks.replace(
    "/* 55 unique mask/component identifiers extracted from the supplied ASI 1.2. */",
    "/* Mask and bandana drawable names: original ASI 1.2 list plus story/MP bandana drawables. */",
)
mask_path.write_text(masks, encoding="utf-8")

main = main_path.read_text(encoding="utf-8")
main = replace_once(
    main,
    "/* GET_PED_NEARBY_PEDS uses contiguous 32-bit output slots: [0] is capacity,\n"
    " * and returned ped handles occupy [1], [2], [3], ... . */\n",
    "/* GET_PED_NEARBY_PEDS output: [0]=capacity; ped handles at [2], [4], [6], ... . */\n",
    "main.c: correct nearby-ped output documentation",
)
main = replace_once(
    main,
    "#define HONOR_PED_SCAN_CAPACITY 256u\n",
    "#define HONOR_PED_SCAN_CAPACITY 256u\n#define MASK_ASSET_SCAN_LIMIT 128u\n",
    "main.c: add bounded meta-ped asset scan",
)
main = replace_once(
    main,
    "static int32_t g_nearby_ped_buffer[HONOR_PED_SCAN_CAPACITY + 1u]\n",
    "static int32_t g_nearby_ped_buffer[HONOR_PED_SCAN_CAPACITY * 2u + 2u]\n",
    "main.c: fix nearby-ped buffer allocation",
)
old_detector = (
    "static int player_is_wearing_known_mask(int ped) {\n"
    "    init_mask_hashes();\n"
    "    for (uint32_t i = 0; i < MASK_NAME_COUNT; ++i) {\n"
    "        if (gh_is_using_component(g_base, ped, g_mask_hashes[i]))\n"
    "            return 1;\n"
    "    }\n"
    "    return 0;\n"
    "}\n"
)
new_detector = (
    "static int player_is_wearing_known_mask(int ped) {\n"
    "    init_mask_hashes();\n"
    "    /* Arthur story bandana CLOTHING_ITEM hash, not the drawable-name JOAAT. */\n"
    "    if (gh_is_using_component(g_base, ped, HASH_PLAYER_ZERO_BANDANA)) return 1;\n"
    "    /* Preserve the original Functional Bandana hash query. The target\n"
    "     * _IS_META_PED_USING_COMPONENT helper searches the MetaPed component\n"
    "     * and drawable hash lists; it is not a category-only native.\n"
    "     * Use asset-GUID enumeration as a fallback for additional drawables. */\n"
    "    for (uint32_t i = 0; i < MASK_NAME_COUNT; ++i) {\n"
    "        if (gh_is_using_component(g_base, ped, g_mask_hashes[i]))\n"
    "            return 1;\n"
    "    }\n"
    "    for (uint32_t index = 0; index < MASK_ASSET_SCAN_LIMIT; ++index) {\n"
    "        uint32_t drawable = 0u, albedo = 0u, normal = 0u, material = 0u;\n"
    "        if (!gh_get_meta_ped_asset_guids(g_base, ped, (int32_t)index,\n"
    "                                         &drawable, &albedo, &normal, &material))\n"
    "            break;\n"
    "        if (drawable == 0u) continue;\n"
    "        for (uint32_t i = 0; i < MASK_NAME_COUNT; ++i) {\n"
    "            if (drawable == g_mask_hashes[i]) return 1;\n"
    "        }\n"
    "    }\n"
    "    return 0;\n"
    "}\n"
)
main = replace_once(main, old_detector, new_detector, "main.c: replace wrong component-hash detector")

# Handler prologue at base-relative 0x214C320, verified byte-for-byte in EBOOT.
needle = (
    "    static const uint8_t sig_is_meta_ped_using_component[] = {\n"
    "        0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41, 0x56,\n"
    "        0x41, 0x55, 0x41, 0x54, 0x53, 0x48, 0x83, 0xEC\n"
    "    };\n"
)
insert = needle + (
    "    static const uint8_t sig_get_meta_ped_asset_guids[] = {\n"
    "        0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41, 0x56,\n"
    "        0x41, 0x55, 0x41, 0x54, 0x53, 0x48, 0x83, 0xEC\n"
    "    };\n"
)
main = replace_once(main, needle, insert, "main.c: add new handler signature")
needle = (
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_IS_META_PED_USING_COMPONENT),\n"
    "                                  sig_is_meta_ped_using_component,\n"
    "                                  sizeof(sig_is_meta_ped_using_component)) &&\n"
)
insert = needle + (
    "           code_signature_matches((const volatile uint8_t *)(base + OFF_GET_META_PED_ASSET_GUIDS),\n"
    "                                  sig_get_meta_ped_asset_guids,\n"
    "                                  sizeof(sig_get_meta_ped_asset_guids)) &&\n"
)
main = replace_once(main, needle, insert, "main.c: verify new handler signature")

main = replace_once(
    main,
    "        /* The native writes contiguous 32-bit handles after the capacity slot. */\n"
    "        int32_t nearby_ped = g_nearby_ped_buffer[(uint32_t)i + 1u];\n",
    "        /* Output is interleaved as [capacity, reserved/type, ped, reserved/type, ped...]. */\n"
    "        int32_t nearby_ped = g_nearby_ped_buffer[(uint32_t)i * 2u + 2u];\n",
    "main.c: correct nearby-ped output stride",
)
main_path.write_text(main, encoding="utf-8")

assert "g_nearby_ped_buffer[HONOR_PED_SCAN_CAPACITY * 2u + 2u]" in main
assert "g_nearby_ped_buffer[(uint32_t)i * 2u + 2u]" in main
assert "gh_get_meta_ped_asset_guids" in main
assert "gh_is_using_component(g_base, ped, g_mask_hashes[i])" in main
assert "HASH_PLAYER_ZERO_BANDANA" in offsets and "0x9F37DDC6u" in offsets
assert "0x214C320ULL" in offsets and "HASH_GET_META_PED_ASSET_GUIDS" in offsets
print("Applied mask asset-GUID detection, bandana drawable coverage, and nearby-ped buffer/stride fixes")
