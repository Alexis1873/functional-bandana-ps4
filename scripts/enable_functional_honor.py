#!/usr/bin/env python3
"""Enable honor rollback and use RDR2's actual local-player index."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: enable_functional_honor.py <path-to-main.c>")

main_path = Path(sys.argv[1])
source = main_path.read_text(encoding="utf-8")
offsets_path = main_path.parent / "offsets.h"
offsets = offsets_path.read_text(encoding="utf-8")

def replace_once(text: str, old: str, new: str, label: str) -> str:
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {n}")
    return text.replace(old, new, 1)

source = replace_once(
    source,
    "#define FB_DIAGNOSTIC_READ_ONLY 1",
    "#define FB_DIAGNOSTIC_READ_ONLY 0",
    "enable guarded runtime writes",
)
source = replace_once(
    source,
    "(write disabled)",
    "(rollback applied)",
    "update honor log",
)
source = replace_once(
    source,
    "/* Temporary diagnostic build: observe the honor and identity globals but\n"
    "     * do not write script globals, stats, or NPC decorators until the console\n"
    "     * confirms the target slots and mask detector. */",
    "/* Functional mode: preserve the honor floor while masked and apply the\n"
    "     * victim-level decorator as a secondary guard. */",
    "update honor mode comment",
)
source = replace_once(
    source,
    "mode=read-only",
    "mode=functional",
    "update build mode marker",
)

# The CUSA03041 1.32 EBOOT has two single-player routes: 0xFF resolves
# directly through the local-player object, while index 0 also resolves to
# the story player when the multiplayer/session flag is off. Accept both.
offsets = replace_once(
    offsets,
    '#define GAME_VERSION_SFO "01.32"\n',
    '#define GAME_VERSION_SFO "01.32"\n'
    '#define PLAYER_INDEX_LOCAL 0xFFu /* GET_PLAYER_PED local-player sentinel */\n',
    "add verified local-player index",
)
source = replace_once(
    source,
    "uint64_t args[1] = { 0 };\n"
    "    uint64_t ret = 0;",
    "uint64_t args[1] = { PLAYER_INDEX_LOCAL };\n"
    "    uint64_t ret = 0;",
    "use local-player sentinel in original GET_PLAYER_PED call",
)
source = replace_once(
    source,
    "if ((uint32_t)((uint64_t *)ctx->args)[0] != 0u) return;",
    "if ((uint32_t)((uint64_t *)ctx->args)[0] != 0u &&\n"
    "        (uint32_t)((uint64_t *)ctx->args)[0] != PLAYER_INDEX_LOCAL) return;",
    "process either single-player local-player index",
)
source = replace_once(
    source,
    "GPP player0 result=%08X",
    "GPP local player result=%08X",
    "rename local player diagnostic",
)

# GoldHEN Klogs preserve the plugin's own tag; give all diagnostics that tag.
source = source.replace("[FB-DIAG]", "[FunctionalBandana] DIAG")

if "#define FB_DIAGNOSTIC_READ_ONLY 0" not in source:
    raise SystemExit("functional guard was not enabled")
if "PLAYER_INDEX_LOCAL" not in source or "PLAYER_INDEX_LOCAL" not in offsets:
    raise SystemExit("local player sentinel was not applied")
if "if ((uint32_t)((uint64_t *)ctx->args)[0] != PLAYER_INDEX_LOCAL) return;" in source:
    raise SystemExit("old sentinel-only filter remains")
if "ctx->args)[0] != 0u &&" not in source:
    raise SystemExit("single-player index-zero path was not enabled")
if "mode=read-only" in source:
    raise SystemExit("stale read-only marker remains")

main_path.write_text(source, encoding="utf-8")
offsets_path.write_text(offsets, encoding="utf-8")
print("Enabled functional honor rollback and corrected GET_PLAYER_PED(0xFF) local-player detection")
