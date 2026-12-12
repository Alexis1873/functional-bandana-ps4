#!/usr/bin/env python3
"""Register both RDR2 honor/crime decorators before masked activity."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_native_logic_fixes.py <port-root>")

main_path = Path(sys.argv[1]) / "src/main.c"

def replace_once(source: str, old: str, new: str, label: str) -> str:
    n = source.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {n}")
    return source.replace(old, new, 1)

main = main_path.read_text(encoding="utf-8")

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
    /* RDR2 eDecorType: BOOL=2, INT=3. Register both script keys before
     * relying on honor_override, otherwise decorator writes may fail silently. */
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

    /* Register these keys on the game script thread at the first player-ped
     * callback, not only after a bandana is equipped. */
    (void)ensure_honor_override_decorator();

    /* Do not set PCF_DisableHonorModifiers on the player: that flag can
     * suppress positive honor modifiers as well. Victim decorators neutralize
     * kill/KO honor events while masked. */
    if (wearing_mask) {'''
main = replace_once(main, old_apply, new_apply, "main.c: register decorators before masked activity")

# Keep the already-verified REPORT_CRIME ABI intact: its fifth BOOL is args[4].
crime_hook = main[main.index("static void hk_report_crime"):main.index("typedef void (*bounty_native_t)")]
if "ctx->argc >= 5u" not in crime_hook or "args[4]" not in crime_hook:
    raise SystemExit("REPORT_CRIME handler no longer matches the EBOOT's args[4] ABI")
if "bIsCriminal" not in main:
    raise SystemExit("bIsCriminal registration missing after patch")

main_path.write_text(main, encoding="utf-8")
print("Applied early bIsCriminal BOOL + honor_override INT registration")
