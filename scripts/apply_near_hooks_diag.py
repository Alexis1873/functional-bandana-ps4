#!/usr/bin/env python3
"""Retry RIP-relative detours in nearby memory and add unconditional hook diagnostics."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
main_path = root / "src/main.c"
reloc_path = root / "src/detour_reloc.h"


def replace_once(src: str, old: str, new: str, label: str) -> str:
    n = src.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, found {n}")
    return src.replace(old, new, 1)


r = reloc_path.read_text(encoding="utf-8")
r = replace_once(
    r,
    "typedef struct {\n    uint8_t bytes[DETOUR_RELOC_BACKUP_MAX];\n    size_t size;\n    int valid;\n} DetourRelocBackup;",
    "typedef struct {\n    uint8_t bytes[DETOUR_RELOC_BACKUP_MAX];\n    size_t size;\n    int valid;\n    int failure; /* 4 = RIP-relative target outside signed rel32 range */\n    uint64_t rip_target;\n    int64_t rip_displacement;\n} DetourRelocBackup;",
    "extend DetourRelocBackup",
)
r = replace_once(
    r,
    "    if (!detour || !detour->StubPtr || !backup) return 0;\n    if (detour->StubSize < sizeof(detour->JumpInstructions64)) return 0;",
    "    if (!detour || !detour->StubPtr || !backup) return 0;\n    backup->failure = 0;\n    backup->rip_target = 0u;\n    backup->rip_displacement = 0;\n    if (detour->StubSize < sizeof(detour->JumpInstructions64)) {\n        backup->failure = 1;\n        return 0;\n    }",
    "initialize relocator error details",
)
r = replace_once(
    r,
    "        backup->valid = 0;\n        return 0;\n    }\n    memcpy(backup->bytes, stub, stolen_size);",
    "        backup->valid = 0;\n        backup->failure = 2;\n        return 0;\n    }\n    memcpy(backup->bytes, stub, stolen_size);",
    "classify chained jump rejection",
)
r = replace_once(
    r,
    "        if (length == 0 || (hs.flags & F_ERROR) || length > stolen_size - offset) {\n            backup->valid = 0;\n            return 0;\n        }\n        if (hs.flags & F_RELATIVE) {\n            backup->valid = 0;\n            return 0;\n        }",
    "        if (length == 0 || (hs.flags & F_ERROR) || length > stolen_size - offset) {\n            backup->valid = 0;\n            backup->failure = 1;\n            return 0;\n        }\n        if (hs.flags & F_RELATIVE) {\n            backup->valid = 0;\n            backup->failure = 3;\n            return 0;\n        }",
    "classify unsupported relative instructions",
)
r = replace_once(
    r,
    "            if (new_displacement < INT32_MIN || new_displacement > INT32_MAX) {\n                backup->valid = 0;\n                return 0;\n            }",
    "            if (new_displacement < INT32_MIN || new_displacement > INT32_MAX) {\n                backup->valid = 0;\n                backup->failure = 4;\n                backup->rip_target = (uint64_t)absolute_target;\n                backup->rip_displacement = new_displacement;\n                return 0;\n            }",
    "capture out-of-range RIP target",
)
r = replace_once(
    r,
    "    if (offset != stolen_size) {\n        backup->valid = 0;\n        return 0;\n    }",
    "    if (offset != stolen_size) {\n        backup->valid = 0;\n        backup->failure = 1;\n        return 0;\n    }",
    "classify instruction-span mismatch",
)

r = replace_once(
    r,
    "static inline size_t hde64_immediate_size(uint32_t flags) {",
    """static inline int detour_reloc_protect_range(void *address, size_t length, int protection) {
    const long page_size_long = getpagesize();
    if (!address || length == 0u || page_size_long <= 0) return -1;
    const uintptr_t page_size = (uintptr_t)page_size_long;
    if ((page_size & (page_size - 1u)) != 0u) return -1;
    const uintptr_t start_address = (uintptr_t)address;
    if (start_address > UINTPTR_MAX - (uintptr_t)length) return -1;
    const uintptr_t mask = page_size - 1u;
    const uintptr_t page_start = start_address & ~mask;
    const uintptr_t raw_end = start_address + (uintptr_t)length;
    if (raw_end > UINTPTR_MAX - mask) return -1;
    const uintptr_t page_end = (raw_end + mask) & ~mask;
    if (page_end <= page_start) return -1;
    return sceKernelMprotect((void *)page_start, (size_t)(page_end - page_start), protection);
}

static inline size_t hde64_immediate_size(uint32_t flags) {""",
    "add page-aligned protection helper for relocated stubs",
)
r = replace_once(
    r,
    """    for (size_t i = 0; i < fixup_count; ++i) {
        memcpy(stub + fixups[i].displacement_offset, &fixups[i].displacement,
               sizeof(fixups[i].displacement));
    }
    __builtin___clear_cache((char *)stub, (char *)stub + stolen_size);
    return 1;""",
    """    if (fixup_count != 0u) {
        if (detour_reloc_protect_range(detour->StubPtr, stolen_size, VM_PROT_ALL) < 0) {
            backup->valid = 0;
            backup->failure = 5;
            return 0;
        }
        for (size_t i = 0; i < fixup_count; ++i) {
            memcpy(stub + fixups[i].displacement_offset, &fixups[i].displacement,
                   sizeof(fixups[i].displacement));
        }
        __builtin___clear_cache((char *)stub, (char *)stub + stolen_size);
        if (detour_reloc_protect_range(detour->StubPtr, stolen_size,
                                       VM_PROT_READ | VM_PROT_EXECUTE) < 0) {
            if (detour_reloc_protect_range(detour->StubPtr, stolen_size, VM_PROT_ALL) == 0) {
                memcpy(stub, backup->bytes, stolen_size);
                __builtin___clear_cache((char *)stub, (char *)stub + stolen_size);
                (void)detour_reloc_protect_range(detour->StubPtr, stolen_size,
                                                 VM_PROT_READ | VM_PROT_EXECUTE);
            }
            backup->valid = 0;
            backup->failure = 5;
            return 0;
        }
    }
    return 1;""",
    "protect relocated RIP fixups before writing",
)

reloc_path.write_text(r, encoding="utf-8")

m = main_path.read_text(encoding="utf-8")

old_destroy = '''static void destroy_relocating_detour(Detour *detour,
                                      DetourRelocBackup *backup) {
    if (!detour) return;
    void *trampoline = detour->TrampolinePtr;
    detour_restore_stub(detour, backup);
    Detour_Destroy(detour);
    // GoldHEN's current Detour_Destroy frees StubPtr but leaves TrampolinePtr.
    if (trampoline) {
        int unmap_result = sceKernelMunmap(trampoline,
                                           sizeof(detour->JumpInstructions64));
        (void)unmap_result;
    }
}'''
new_destroy = '''static void destroy_relocating_detour(Detour *detour,
                                      DetourRelocBackup *backup) {
    if (!detour) return;
    const size_t restore_size =
        detour->StubSize > sizeof(detour->JumpInstructions64)
            ? detour->StubSize - sizeof(detour->JumpInstructions64) : 0u;
    if (detour->FunctionPtr && detour->StubPtr && restore_size != 0u) {
        const uint8_t *original = (const uint8_t *)detour->StubPtr;
        if (backup && backup->valid && backup->size == restore_size)
            original = backup->bytes;
        const uint64_t function = (uint64_t)(uintptr_t)detour->FunctionPtr;
        const int rw_result = protect_code_range(function, restore_size,
                                                   VM_PROT_ALL, "detour",
                                                   "restore-original-RWX");
        if (rw_result != 0) {
            printf("[FunctionalBandana] detour restore refused: mprotect failed (%d); mappings retained\\\\n",
                   rw_result);
            return;
        }
        memcpy(detour->FunctionPtr, original, restore_size);
        __builtin___clear_cache((char *)detour->FunctionPtr,
                                (char *)detour->FunctionPtr + restore_size);
        const int rx_result = protect_code_range(function, restore_size,
                                                   VM_PROT_READ | VM_PROT_EXECUTE,
                                                   "detour",
                                                   "restore-original-RX");
        if (rx_result != 0)
            printf("[FunctionalBandana] detour restore warning: RX protection failed (%d)\\\\n",
                   rx_result);
    }
    if (detour->StubPtr && detour->StubSize)
        (void)sceKernelMunmap(detour->StubPtr, detour->StubSize);
    if (detour->TrampolinePtr)
        (void)sceKernelMunmap(detour->TrampolinePtr,
                              sizeof(detour->JumpInstructions64));
    memset(detour, 0, sizeof(*detour));
    if (backup) memset(backup, 0, sizeof(*backup));
}'''
m = replace_once(m, old_destroy, new_destroy,
                 "restore detour from saved original bytes and release both mappings")

old = '''static void *install_relocating_detour(Detour *detour, uint64_t function,
                                       void *hook, DetourRelocBackup *backup) {
    void *stub = Detour_DetourFunction(detour, function, hook);
    if (!stub) {
        destroy_relocating_detour(detour, backup);
        return NULL;
    }
    if (!detour_relocate_stub(detour, function, (uint64_t)detour->StubPtr,
                              backup)) {
        destroy_relocating_detour(detour, backup);
        return NULL;
    }
    return stub;
}
'''
new = '''static int64_t address_delta(uint64_t a, uint64_t b) {
    if (a >= b) return (int64_t)(a - b);
    return -(int64_t)(b - a);
}

static int relocate_stub_near_rip_target(Detour *detour, uint64_t function,
                                         DetourRelocBackup *backup) {
    if (!detour || !detour->StubPtr || !backup ||
        backup->failure != 4 || backup->rip_target == 0u) return 0;

    void *far_stub = detour->StubPtr;
    const size_t stub_size = detour->StubSize;
    const uint64_t target = backup->rip_target;
    const uint64_t page_target = target & ~(uint64_t)0xFFFu;
    static const int64_t offsets[] = {
        0, 0x00100000, -0x00100000, 0x01000000, -0x01000000,
        0x08000000, -0x08000000, 0x10000000, -0x10000000,
        0x20000000, -0x20000000, 0x30000000, -0x30000000
    };

    for (size_t i = 0; i < sizeof(offsets) / sizeof(offsets[0]); ++i) {
        const int64_t hint_signed = (int64_t)page_target + offsets[i];
        if (hint_signed <= 0) continue;
        void *candidate = NULL;
        int map_result = sceKernelMmap((void *)(uintptr_t)(uint64_t)hint_signed,
                                       stub_size, VM_PROT_ALL, 0x1000 | 0x2,
                                       -1, 0, &candidate);
        printf("[FunctionalBandana] DIAG near-map offset=%lld result=%d hint=%016llX mapped=%p\\n",
               (long long)offsets[i], map_result,
               (unsigned long long)(uint64_t)hint_signed, candidate);
        if (map_result < 0 || !candidate || candidate == far_stub) continue;

        const uint64_t candidate_address = (uint64_t)(uintptr_t)candidate;
        const int64_t delta = address_delta(target, candidate_address);
        if (delta < INT32_MIN || delta > INT32_MAX) {
            (void)sceKernelMunmap(candidate, stub_size);
            continue;
        }

        memcpy(candidate, far_stub, stub_size);
        detour->StubPtr = candidate;
        backup->valid = 0;
        backup->failure = 0;
        if (detour_relocate_stub(detour, function, candidate_address, backup)) {
            (void)sceKernelMunmap(far_stub, stub_size);
            printf("[FunctionalBandana] near-stub relocation OK target=%016llX old=%p new=%p\\n",
                   (unsigned long long)target, far_stub, candidate);
            return 1;
        }

        const int retry_failure = backup->failure;
        detour->StubPtr = far_stub;
        (void)sceKernelMunmap(candidate, stub_size);
        if (retry_failure != 4) break;
    }

    detour->StubPtr = far_stub;
    printf("[FunctionalBandana] near-stub relocation failed target=%016llX last_disp=%lld\\n",
           (unsigned long long)target, (long long)backup->rip_displacement);
    return 0;
}

static void *install_relocating_detour(Detour *detour, uint64_t function,
                                       void *hook, DetourRelocBackup *backup) {
    void *stub = Detour_DetourFunction(detour, function, hook);
    if (!stub) {
        size_t decoded = 0u;
        unsigned int instruction_count = 0u;
        int decode_error = 0;
        while (decoded < sizeof(detour->JumpInstructions64)) {
            hde64s hs;
            unsigned int length = hde64_disasm(
                (const void *)(uintptr_t)(function + decoded), &hs);
            if (length == 0u || (hs.flags & F_ERROR) != 0u ||
                decoded + length > DETOUR_RELOC_BACKUP_MAX) {
                decode_error = 1;
                break;
            }
            decoded += length;
            ++instruction_count;
        }
        printf("[FunctionalBandana] DIAG detour-create-failed fn=%016llX decoded=%u count=%u decode_error=%d trampoline=%p stub=%p stub_size=%zu\\n",
               (unsigned long long)function, (unsigned int)decoded,
               instruction_count, decode_error, detour->TrampolinePtr,
               detour->StubPtr, detour->StubSize);
        destroy_relocating_detour(detour, backup);
        return NULL;
    }
    if (!detour_relocate_stub(detour, function, (uint64_t)detour->StubPtr,
                              backup)) {
        if (backup->failure == 4) {
            printf("[FunctionalBandana] far-stub rel32 out of range target=%016llX disp=%lld stub=%p\\n",
                   (unsigned long long)backup->rip_target,
                   (long long)backup->rip_displacement, detour->StubPtr);
            if (relocate_stub_near_rip_target(detour, function, backup))
                return detour->StubPtr;
        } else {
            printf("[FunctionalBandana] detour relocation rejected function=%016llX reason=%d\\n",
                   (unsigned long long)function, backup->failure);
        }
        destroy_relocating_detour(detour, backup);
        return NULL;
    }
    return detour->StubPtr;
}
'''
if m.count(old) != 1:
    raise SystemExit("install_relocating_detour anchor not unique")
m = m.replace(old, new, 1)

anchor = "static int get_local_player_ped_from_original(void) {\n"
if m.count(anchor) != 1:
    raise SystemExit("diagnostic counter insertion anchor not unique")
m = m.replace(anchor,
'''static uint32_t g_diag_get_player_ped_entries = 0u;
static uint32_t g_diag_report_crime_entries = 0u;
static uint32_t g_diag_add_bounty_entries = 0u;
static uint32_t g_diag_set_bounty_entries = 0u;

''' + anchor, 1)

old = '''static void hk_get_player_ped(NativeCtx *ctx) {
    if (!ctx) return;
    Detour_Stub(&g_detour, get_player_ped_t, ctx);
    if (!ctx->ret || !ctx->args || ctx->argc < 1u) return;
    if ((uint32_t)((uint64_t *)ctx->args)[0] != 0u) return;
    refresh_mask_state_for_ped(*(int *)ctx->ret, 0);
}
'''
new = '''static void hk_get_player_ped(NativeCtx *ctx) {
    if (g_diag_get_player_ped_entries < 32u) {
        const uint32_t call_number = ++g_diag_get_player_ped_entries;
        uint64_t player_index = UINT64_MAX;
        if (ctx && ctx->args && ctx->argc >= 1u)
            player_index = ((uint64_t *)ctx->args)[0];
        printf("[FB-DIAG] GPP entry n=%u ctx=%p argc=%u ret=%p args=%p index=%016llX\\n",
               call_number, (void *)ctx, (unsigned int)(ctx ? ctx->argc : 0u),
               ctx ? ctx->ret : NULL, ctx ? ctx->args : NULL,
               (unsigned long long)player_index);
    }
    if (!ctx) return;
    Detour_Stub(&g_detour, get_player_ped_t, ctx);
    if (!ctx->ret || !ctx->args || ctx->argc < 1u) return;
    if ((uint32_t)((uint64_t *)ctx->args)[0] != 0u) return;
    if (g_diag_get_player_ped_entries <= 32u)
        printf("[FB-DIAG] GPP player0 result=%08X\\n", (unsigned int)*(int *)ctx->ret);
    refresh_mask_state_for_ped(*(int *)ctx->ret, 0);
}
'''
m = replace_once(m, old, new, "GET_PLAYER_PED entry diagnostics")

old = '''static void hk_report_crime(NativeCtx *ctx) {
    if (!ctx) return;
    refresh_mask_state_for_event();
    uint64_t *args = (uint64_t *)ctx->args;
'''
new = '''static void hk_report_crime(NativeCtx *ctx) {
    if (g_diag_report_crime_entries < 24u) {
        const uint32_t call_number = ++g_diag_report_crime_entries;
        const uint64_t *raw_args = (ctx && ctx->args) ? (const uint64_t *)ctx->args : NULL;
        printf("[FB-DIAG] REPORT_CRIME entry n=%u ctx=%p argc=%u args=%p a0=%016llX a1=%016llX a2=%016llX a3=%016llX a4=%016llX\\n",
               call_number, (void *)ctx, (unsigned int)(ctx ? ctx->argc : 0u),
               ctx ? ctx->args : NULL,
               (unsigned long long)(raw_args && ctx->argc > 0u ? raw_args[0] : 0u),
               (unsigned long long)(raw_args && ctx->argc > 1u ? raw_args[1] : 0u),
               (unsigned long long)(raw_args && ctx->argc > 2u ? raw_args[2] : 0u),
               (unsigned long long)(raw_args && ctx->argc > 3u ? raw_args[3] : 0u),
               (unsigned long long)(raw_args && ctx->argc > 4u ? raw_args[4] : 0u));
    }
    if (!ctx) return;
    refresh_mask_state_for_event();
    uint64_t *args = (uint64_t *)ctx->args;
'''
m = replace_once(m, old, new, "REPORT_CRIME entry diagnostics")

m = replace_once(
    m,
    "        apply_crime_policy(args, ctx->argc, g_mask_active, 0,\n                           CFG_BLOCK_BOUNTY, CFG_BLOCK_IDENTITY);",
    "        if (!FB_DIAGNOSTIC_READ_ONLY)\n            apply_crime_policy(args, ctx->argc, g_mask_active, 0,\n                               CFG_BLOCK_BOUNTY, CFG_BLOCK_IDENTITY);",
    "read-only REPORT_CRIME diagnostic mode",
)
m = replace_once(
    m,
    "        apply_bounty_policy(args, ctx->argc, g_mask_active, 0, 0,\n                            BOUNTY_CALL_ADD);",
    "        if (!FB_DIAGNOSTIC_READ_ONLY)\n            apply_bounty_policy(args, ctx->argc, g_mask_active, 0, 0,\n                                BOUNTY_CALL_ADD);",
    "read-only ADD_BOUNTY diagnostic mode",
)
m = replace_once(
    m,
    "        apply_bounty_policy(args, ctx->argc, 1, 0, current_bounty,\n                            BOUNTY_CALL_SET);",
    "        if (!FB_DIAGNOSTIC_READ_ONLY)\n            apply_bounty_policy(args, ctx->argc, 1, 0, current_bounty,\n                                BOUNTY_CALL_SET);",
    "read-only SET_BOUNTY diagnostic mode",
)

m = replace_once(
    m,
    "static void hk_add_bounty(NativeCtx *ctx) {\n    if (!ctx) return;",
    "static void hk_add_bounty(NativeCtx *ctx) {\n    if (g_diag_add_bounty_entries < 24u)\n        printf(\"[FB-DIAG] ADD_BOUNTY entry n=%u ctx=%p argc=%u\\n\",\n               ++g_diag_add_bounty_entries, (void *)ctx,\n               (unsigned int)(ctx ? ctx->argc : 0u));\n    if (!ctx) return;",
    "ADD_BOUNTY entry diagnostics",
)
m = replace_once(
    m,
    "static void hk_set_bounty(NativeCtx *ctx) {\n    if (!ctx) return;",
    "static void hk_set_bounty(NativeCtx *ctx) {\n    if (g_diag_set_bounty_entries < 24u)\n        printf(\"[FB-DIAG] SET_BOUNTY entry n=%u ctx=%p argc=%u\\n\",\n               ++g_diag_set_bounty_entries, (void *)ctx,\n               (unsigned int)(ctx ? ctx->argc : 0u));\n    if (!ctx) return;",
    "SET_BOUNTY entry diagnostics",
)

m = replace_once(
    m,
    '    printf("[FunctionalBandana] GET_PLAYER_PED and REPORT_CRIME hooks active\\n");',
    '    printf("[FunctionalBandana] GET_PLAYER_PED and REPORT_CRIME hooks active\\n");\n'
    '    printf("[FB-DIAG] build near-stub-r1 loaded; mode=read-only\\n");',
    "diagnostic build startup marker",
)
main_path.write_text(m, encoding="utf-8")
print("Applied near-stub retry and unconditional hook-entry diagnostics")
