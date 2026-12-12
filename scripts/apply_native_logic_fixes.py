#!/usr/bin/env python3
"""Correct the PS4 _REPORT_CRIME context ABI and register both honor decorators."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_native_logic_fixes.py <port-root>")

root = Path(sys.argv[1])
main_path = root / "src/main.c"
policy_path = root / "src/crime_policy.h"

def replace_once(source: str, old: str, new: str, label: str) -> str:
    n = source.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {n}")
    return source.replace(old, new, 1)

main = main_path.read_text(encoding="utf-8")

# Register both decorators before the mask is first used. RDR2 uses BOOL=2
# and INT=3 in its eDecorType enum.
old_ensure = '''static int ensure_honor_override_decorator(void) {
    /* DECOR_TYPE_INT is 3 in the RDR2 decorator type enum. */
    if (g_honor_decorator_ready) return 1;
    if (gh_decor_is_registered_as_type(g_base, g_honor_override_decorator, 3u)) {
        g_honor_decorator_ready = 1;
        return 1;
    }

    gh_decor_register(g_base, g_honor_override_decorator, 3u);
    if (!gh_decor_is_registered_as_type(g_base, g_honor_override_decorator, 3u))
        return 0;

    g_honor_decorator_ready = 1;
    return 1;
}'''
new_ensure = '''static const char g_b_is_criminal_decorator[] = "bIsCriminal";

static int ensure_honor_override_decorator(void) {
    /* RDR2 eDecorType: BOOL=2, INT=3. Both are used by the honor/crime
     * scripts; registration failures otherwise make decorator writes fail. */
    if (g_honor_decorator_ready) return 1;

    if (!gh_decor_is_registered_as_type(g_base, g_b_is_criminal_decorator, 2u)) {
        gh_decor_register(g_base, g_b_is_criminal_decorator, 2u);
        if (!gh_decor_is_registered_as_type(g_base, g_b_is_criminal_decorator, 2u))
            return 0;
    }

    if (!gh_decor_is_registered_as_type(g_base, g_honor_override_decorator, 3u)) {
        gh_decor_register(g_base, g_honor_override_decorator, 3u);
        if (!gh_decor_is_registered_as_type(g_base, g_honor_override_decorator, 3u))
            return 0;
    }

    g_honor_decorator_ready = 1;
    return 1;
}'''
main = replace_once(main, old_ensure, new_ensure, "main.c: register BOOL and INT honor decorators")

old_apply = '''static void apply_honor_controls(int ped, int wearing_mask) {
    if (ped <= 0) return;

    /* Do not set PCF_DisableHonorModifiers on the player: that flag can
     * suppress positive honor modifiers as well. The victim decorator below
     * neutralizes only ambient kill/KO honor events while masked. */
    if (wearing_mask) {'''
new_apply = '''static void apply_honor_controls(int ped, int wearing_mask) {
    if (ped <= 0) return;

    /* Register the game's decorator keys on the script thread as soon as
     * GET_PLAYER_PED is first called, not only after a mask is equipped. */
    (void)ensure_honor_override_decorator();

    /* Do not set PCF_DisableHonorModifiers on the player: that flag can
     * suppress positive honor modifiers as well. Victim decorators neutralize
     * kill/KO honor events while the mask is active. */
    if (wearing_mask) {'''
main = replace_once(main, old_apply, new_apply, "main.c: register decorators before masked activity")

old_hook = '''static void hk_report_crime(NativeCtx *ctx) {
    if (!ctx) return;
    refresh_mask_state_for_event();
    uint64_t *args = (uint64_t *)ctx->args;
    uint64_t old_bounty = 0;
    uint64_t old_known = 0;
    int changed_bounty = 0;
    int changed_known = 0;

    if (args && ctx->argc >= 5u) {
        old_bounty = args[2];
        old_known = args[4];
        apply_crime_policy(args, ctx->argc, g_mask_active, 0,
                           CFG_BLOCK_BOUNTY, CFG_BLOCK_IDENTITY);
        changed_bounty = args[2] != old_bounty;
        changed_known = args[4] != old_known;
    }

    Detour_Stub(&g_report_crime_detour, report_crime_t, ctx);

    // Restore the script VM's argument area after the native has consumed it.
    if (changed_bounty || changed_known) {
        printf("[FunctionalBandana] REPORT_CRIME adjusted (bounty=%u known=%u)\\n",
               (unsigned int)(changed_bounty ? 0u : (uint32_t)old_bounty),
               (unsigned int)(changed_known ? 0u : (uint32_t)old_known));
    }
    if (changed_bounty) args[2] = old_bounty;
    if (changed_known) args[4] = old_known;
}'''
new_hook = '''static void hk_report_crime(NativeCtx *ctx) {
    if (!ctx) return;
    refresh_mask_state_for_event();

    uint64_t *args = (uint64_t *)ctx->args;
    uint64_t old_bounty = 0u;
    uint32_t *known_suspect =
        (uint32_t *)((uint8_t *)ctx + 0x20u);
    uint32_t old_known = *known_suspect;
    int changed_bounty = 0;
    int changed_known = 0;

    /* CUSA03041 1.32 REPORT_CRIME handler reads only four qwords from
     * ctx->args (player, crime, bounty, entity). Its fifth BOOL is read from
     * the NativeCallContext extra area at ctx+0x20, not args[4]. */
    if (args && ctx->argc >= 4u && g_mask_active &&
        (uint32_t)args[0] == 0u) {
        if (CFG_BLOCK_BOUNTY && (int32_t)args[2] > 0) {
            old_bounty = args[2];
            args[2] = 0u;
            changed_bounty = 1;
        }
        if (CFG_BLOCK_IDENTITY && old_known != 0u) {
            *known_suspect = 0u;
            changed_known = 1;
        }
    }

    Detour_Stub(&g_report_crime_detour, report_crime_t, ctx);

    /* Restore both the script argument area and the native's extra context
     * word after the original handler has consumed them. */
    if (changed_bounty || changed_known)
        printf("[FunctionalBandana] REPORT_CRIME: bounty/identity suppressed\\n");
    if (changed_bounty) args[2] = old_bounty;
    if (changed_known) *known_suspect = old_known;
}'''
main = replace_once(main, old_hook, new_hook, "main.c: use REPORT_CRIME extra context word")
main_path.write_text(main, encoding="utf-8")

policy = policy_path.read_text(encoding="utf-8")
old_policy = '''/* RDR2 LAW::_REPORT_CRIME argument slots: player, crime, bounty, entity, known. */
static inline void apply_crime_policy(uint64_t *args, uint32_t argc,
                                      int mask_active, int local_player,
                                      int block_bounty, int block_identity) {
    if (!args || argc < 5u || !mask_active) return;
    if ((uint32_t)args[0] != (uint32_t)local_player) return;
    if (block_bounty && (int32_t)args[2] > 0) args[2] = 0;
    if (block_identity) args[4] = 0;
}'''
new_policy = '''/* PS4 1.32 REPORT_CRIME: four qword args plus known-suspect at ctx+0x20. */
static inline void apply_crime_policy(uint64_t *args, uint32_t argc,
                                      uint32_t *known_suspect,
                                      int mask_active, int local_player,
                                      int block_bounty, int block_identity) {
    if (!args || !known_suspect || argc < 4u || !mask_active) return;
    if ((uint32_t)args[0] != (uint32_t)local_player) return;
    if (block_bounty && (int32_t)args[2] > 0) args[2] = 0;
    if (block_identity) *known_suspect = 0u;
}'''
policy = replace_once(policy, old_policy, new_policy, "crime_policy.h: correct native argument ABI")
policy_path.write_text(policy, encoding="utf-8")

# Keep source-level assertions so a future patch cannot silently regress to args[4].
assert "ctx->argc >= 4u" in main
assert "(uint8_t *)ctx + 0x20u" in main
assert "args[4]" not in main[main.index("static void hk_report_crime"):main.index("typedef void (*bounty_native_t)")]
assert "bIsCriminal" in main
print("Applied REPORT_CRIME context-ABI fix and early dual-decorator registration")
