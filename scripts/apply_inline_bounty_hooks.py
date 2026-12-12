#!/usr/bin/env python3
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: apply_inline_bounty_hooks.py <port-root>")
p = Path(sys.argv[1]) / "src/main.c"
s = p.read_text(encoding="utf-8")

def rep(old, new, label):
    global s
    n = s.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, got {n}")
    s = s.replace(old, new, 1)

rep("static Detour g_add_bounty_detour;\nstatic Detour g_set_bounty_detour;\n", "", "remove generic bounty detours")
rep("static DetourRelocBackup g_add_bounty_backup;\nstatic DetourRelocBackup g_set_bounty_backup;\n", "", "remove bounty relocation backups")
rep(
    "static int g_set_bounty_hooked = 0;\n",
    """static int g_set_bounty_hooked = 0;
#define BOUNTY_PROLOGUE_SIZE 15u
#define BOUNTY_THUNK_MAP_SIZE 0x1000u
typedef struct {
    uint64_t function;
    void *original_thunk;
    uint8_t original_bytes[BOUNTY_PROLOGUE_SIZE];
    uint8_t installed;
} InlineBountyHook;
static InlineBountyHook g_add_bounty_inline;
static InlineBountyHook g_set_bounty_inline;
""",
    "add inline bounty state",
)

anchor = "typedef void (*bounty_native_t)(NativeCtx *);\n\n"
helper = r"""typedef void (*bounty_native_t)(NativeCtx *);

static void write_absolute_jump64(uint8_t *destination, uint64_t target) {
    static const uint8_t opcode[6] = { 0xFFu, 0x25u, 0u, 0u, 0u, 0u };
    memcpy(destination, opcode, sizeof(opcode));
    memcpy(destination + sizeof(opcode), &target, sizeof(target));
}

static int install_inline_bounty_hook(InlineBountyHook *state,
                                      uint64_t function, void *hook,
                                      const uint8_t expected[BOUNTY_PROLOGUE_SIZE],
                                      const char *label) {
    if (!state || !function || !hook || !expected || state->installed) return 0;
    const uint8_t *entry = (const uint8_t *)(uintptr_t)function;
    if (memcmp(entry, expected, BOUNTY_PROLOGUE_SIZE) != 0) {
        printf("[FunctionalBandana] %s inline hook refused: prologue mismatch\n", label);
        return 0;
    }

    uint8_t original[BOUNTY_PROLOGUE_SIZE];
    memcpy(original, entry, sizeof(original));
    /* Audited 1.32 layout: 7-byte frame setup, 6-byte RIP MOV AL, then TEST. */
    if (original[7] != 0x8Au || original[8] != 0x05u ||
        original[13] != 0x84u || original[14] != 0xC0u) {
        printf("[FunctionalBandana] %s inline hook refused: unsupported prologue\n", label);
        return 0;
    }

    int32_t old_displacement = 0;
    memcpy(&old_displacement, original + 9u, sizeof(old_displacement));
    const int64_t rip_target_signed = (int64_t)(function + 13u) +
                                      (int64_t)old_displacement;
    if (rip_target_signed <= 0) return 0;
    const uint64_t rip_target = (uint64_t)rip_target_signed;

    void *thunk = NULL;
    const int map_result = sceKernelMmap(NULL, BOUNTY_THUNK_MAP_SIZE,
                                         VM_PROT_ALL, 0x1000 | 0x2,
                                         -1, 0, &thunk);
    if (map_result < 0 || !thunk) {
        printf("[FunctionalBandana] %s inline thunk mmap failed (%d)\n",
               label, map_result);
        return 0;
    }

    uint8_t thunk_code[64] = {0};
    size_t cursor = 0u;
    memcpy(thunk_code + cursor, original, 7u);
    cursor += 7u;
    /* Replace RIP-relative MOV with MOVABS R11 + MOV AL,[R11]. MOV preserves
       flags; R11 is caller-saved under the x86-64 System V ABI. */
    thunk_code[cursor++] = 0x49u;
    thunk_code[cursor++] = 0xBBu;
    memcpy(thunk_code + cursor, &rip_target, sizeof(rip_target));
    cursor += sizeof(rip_target);
    thunk_code[cursor++] = 0x41u;
    thunk_code[cursor++] = 0x8Au;
    thunk_code[cursor++] = 0x03u;
    memcpy(thunk_code + cursor, original + 13u, 2u);
    cursor += 2u;
    write_absolute_jump64(thunk_code + cursor, function + BOUNTY_PROLOGUE_SIZE);
    cursor += 14u;
    memcpy(thunk, thunk_code, cursor);
    __builtin___clear_cache((char *)thunk, (char *)thunk + cursor);

    uint8_t patch[BOUNTY_PROLOGUE_SIZE];
    memset(patch, 0x90, sizeof(patch));
    write_absolute_jump64(patch, (uint64_t)(uintptr_t)hook);
    const int protect_result = sceKernelMprotect((void *)(uintptr_t)function,
                                                 BOUNTY_PROLOGUE_SIZE,
                                                 VM_PROT_ALL);
    if (protect_result < 0) {
        (void)sceKernelMunmap(thunk, BOUNTY_THUNK_MAP_SIZE);
        printf("[FunctionalBandana] %s inline hook mprotect failed (%d)\n",
               label, protect_result);
        return 0;
    }

    /* Publish the original thunk before writing the entry jump. */
    state->function = function;
    state->original_thunk = thunk;
    memcpy(state->original_bytes, original, sizeof(original));
    state->installed = 1u;
    memcpy((void *)(uintptr_t)function, patch, sizeof(patch));
    __builtin___clear_cache((char *)(uintptr_t)function,
                            (char *)(uintptr_t)(function + sizeof(patch)));
    printf("[FunctionalBandana] %s inline hook active target=%016llX thunk=%p\n",
           label, (unsigned long long)rip_target, thunk);
    return 1;
}

static int remove_inline_bounty_hook(InlineBountyHook *state,
                                     const char *label) {
    if (!state || !state->installed) return 1;
    const int protect_result = sceKernelMprotect(
        (void *)(uintptr_t)state->function, BOUNTY_PROLOGUE_SIZE, VM_PROT_ALL);
    if (protect_result < 0) {
        printf("[FunctionalBandana] %s inline hook restore mprotect failed (%d)\n",
               label, protect_result);
        return 0;
    }
    memcpy((void *)(uintptr_t)state->function,
           state->original_bytes, BOUNTY_PROLOGUE_SIZE);
    __builtin___clear_cache((char *)(uintptr_t)state->function,
                            (char *)(uintptr_t)(state->function + BOUNTY_PROLOGUE_SIZE));
    if (state->original_thunk)
        (void)sceKernelMunmap(state->original_thunk, BOUNTY_THUNK_MAP_SIZE);
    memset(state, 0, sizeof(*state));
    printf("[FunctionalBandana] %s inline hook restored\n", label);
    return 1;
}

"""
rep(anchor, helper, "insert inline bounty implementation")

rep(
    "    Detour_Stub(&g_add_bounty_detour, bounty_native_t, ctx);\n    if (changed) args[1] = old_amount;",
    "    if (!g_add_bounty_inline.original_thunk) return;\n    ((bounty_native_t)g_add_bounty_inline.original_thunk)(ctx);\n    if (changed) args[1] = old_amount;",
    "use ADD_BOUNTY original thunk"
)
rep(
    "    Detour_Stub(&g_set_bounty_detour, bounty_native_t, ctx);\n    if (changed) args[1] = old_amount;",
    "    if (!g_set_bounty_inline.original_thunk) return;\n    ((bounty_native_t)g_set_bounty_inline.original_thunk)(ctx);\n    if (changed) args[1] = old_amount;",
    "use SET_BOUNTY original thunk"
)

old_install = r"""    Detour_Construct(&g_add_bounty_detour, DetourMode_x64);
    void *add_bounty_stub = install_relocating_detour(&g_add_bounty_detour,
                                                      g_base + OFF_ADD_BOUNTY,
                                                      (void *)hk_add_bounty,
                                                      &g_add_bounty_backup);
    if (add_bounty_stub) {
        g_add_bounty_hooked = 1;
        printf("[FunctionalBandana] ADD_BOUNTY hook active\\n");
    } else {
        printf("[FunctionalBandana] ADD_BOUNTY hook unavailable; continuing safely\\n");
    }

    Detour_Construct(&g_set_bounty_detour, DetourMode_x64);
    void *set_bounty_stub = install_relocating_detour(&g_set_bounty_detour,
                                                      g_base + OFF_SET_BOUNTY,
                                                      (void *)hk_set_bounty,
                                                      &g_set_bounty_backup);
    if (set_bounty_stub) {
        g_set_bounty_hooked = 1;
        printf("[FunctionalBandana] SET_BOUNTY hook active\\n");
    } else {
        printf("[FunctionalBandana] SET_BOUNTY hook unavailable; continuing safely\\n");
    }"""
new_install = r"""    static const uint8_t add_bounty_entry[BOUNTY_PROLOGUE_SIZE] = {
        0x55u, 0x48u, 0x89u, 0xE5u, 0x41u, 0x56u, 0x53u,
        0x8Au, 0x05u, 0x5Bu, 0xABu, 0xF1u, 0x06u, 0x84u, 0xC0u
    };
    static const uint8_t set_bounty_entry[BOUNTY_PROLOGUE_SIZE] = {
        0x55u, 0x48u, 0x89u, 0xE5u, 0x41u, 0x56u, 0x53u,
        0x8Au, 0x05u, 0x4Bu, 0xAAu, 0xF1u, 0x06u, 0x84u, 0xC0u
    };
    g_add_bounty_hooked = install_inline_bounty_hook(
        &g_add_bounty_inline, g_base + OFF_ADD_BOUNTY,
        (void *)hk_add_bounty, add_bounty_entry, "ADD_BOUNTY");
    if (!g_add_bounty_hooked)
        printf("[FunctionalBandana] ADD_BOUNTY hook unavailable; continuing safely\\n");

    g_set_bounty_hooked = install_inline_bounty_hook(
        &g_set_bounty_inline, g_base + OFF_SET_BOUNTY,
        (void *)hk_set_bounty, set_bounty_entry, "SET_BOUNTY");
    if (!g_set_bounty_hooked)
        printf("[FunctionalBandana] SET_BOUNTY hook unavailable; continuing safely\\n");"""
rep(old_install, new_install, "replace bounty hook installation")

rep(
    "    if (g_set_bounty_hooked) {\n        destroy_relocating_detour(&g_set_bounty_detour, &g_set_bounty_backup);\n        g_set_bounty_hooked = 0;\n    }\n    if (g_add_bounty_hooked) {\n        destroy_relocating_detour(&g_add_bounty_detour, &g_add_bounty_backup);\n        g_add_bounty_hooked = 0;\n    }",
    "    if (g_set_bounty_hooked &&\n        remove_inline_bounty_hook(&g_set_bounty_inline, \"SET_BOUNTY\"))\n        g_set_bounty_hooked = 0;\n    if (g_add_bounty_hooked &&\n        remove_inline_bounty_hook(&g_add_bounty_inline, \"ADD_BOUNTY\"))\n        g_add_bounty_hooked = 0;",
    "replace bounty hook cleanup"
)

for required in (
    "install_inline_bounty_hook(",
    "remove_inline_bounty_hook(",
    "g_add_bounty_inline.original_thunk",
    "g_set_bounty_inline.original_thunk",
    "write_absolute_jump64(thunk_code + cursor, function + BOUNTY_PROLOGUE_SIZE)"
):
    if required not in s:
        raise SystemExit("verification failed: " + required)
if "g_add_bounty_detour" in s or "g_set_bounty_detour" in s:
    raise SystemExit("old generic bounty detour references remain")
p.write_text(s, encoding="utf-8")
print("Applied inline ADD_BOUNTY/SET_BOUNTY hooks with expanded original thunks")
