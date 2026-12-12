#!/usr/bin/env python3
"""Patch the pinned GoldHEN detour implementation for page-aligned protections."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch_goldhen_detour.py <GoldHEN SDK source/Detour.c>")

path = Path(sys.argv[1])
s = path.read_text(encoding="utf-8")

def replace_once(old: str, new: str, label: str) -> None:
    global s
    count = s.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one occurrence, got {count}")
    s = s.replace(old, new, 1)

replace_once(
    '#include "HDE64.h"\n',
    '#include "HDE64.h"\n\n'
    '/* sceKernelMprotect requires page-aligned ranges on Orbis. */\n'
    'static int Detour_ProtectRange(void *Address, size_t Length, vm_prot_t Protection) {\n'
    '    const long page_size_long = getpagesize();\n'
    '    if (!Address || Length == 0u || page_size_long <= 0) return -1;\n'
    '    const uintptr_t page_size = (uintptr_t)page_size_long;\n'
    '    if ((page_size & (page_size - 1u)) != 0u) return -1;\n'
    '    const uintptr_t address = (uintptr_t)Address;\n'
    '    if (address > UINTPTR_MAX - (uintptr_t)Length) return -1;\n'
    '    const uintptr_t mask = page_size - 1u;\n'
    '    const uintptr_t start = address & ~mask;\n'
    '    const uintptr_t raw_end = address + (uintptr_t)Length;\n'
    '    if (raw_end > UINTPTR_MAX - mask) return -1;\n'
    '    const uintptr_t end = (raw_end + mask) & ~mask;\n'
    '    if (end <= start) return -1;\n'
    '    return sceKernelMprotect((void *)start, (size_t)(end - start), Protection);\n'
    '}\n',
    "insert aligned mprotect helper"
)

replace_once(
    "void Detour_WriteJump64(Detour *This, void *Address, uint64_t Destination);",
    "int Detour_WriteJump64(Detour *This, void *Address, uint64_t Destination);",
    "change x64 jump prototype"
)
replace_once(
    "void Detour_WriteJump32(Detour *This, void *Address, uint64_t Destination);",
    "int Detour_WriteJump32(Detour *This, void *Address, uint64_t Destination);",
    "change x32 jump prototype"
)

start = s.index("void Detour_WriteJump64(Detour *This, void *Address, uint64_t Destination) {")
end = s.index("\nuint64_t Detour_GetJumpAddress64", start)
s = s[:start] + r'''int Detour_WriteJump64(Detour *This, void *Address, uint64_t Destination) {
    if (!This || !Address) return -1;
    memcpy(This->JumpInstructions64 + 6u, &Destination, sizeof(Destination));
    if (Detour_ProtectRange(Address, sizeof(This->JumpInstructions64), VM_PROT_ALL) < 0)
        return -1;
    memcpy(Address, This->JumpInstructions64, sizeof(This->JumpInstructions64));
    __builtin___clear_cache((char *)Address,
                            (char *)Address + sizeof(This->JumpInstructions64));
    if (Detour_ProtectRange(Address, sizeof(This->JumpInstructions64),
                            VM_PROT_READ | VM_PROT_EXECUTE) < 0)
        return -2;
    return 0;
}

int Detour_WriteJump32(Detour *This, void *Address, uint64_t Destination) {
    if (!This || !Address) return -1;
    const uint32_t Offset =
        (uint32_t)(Destination - ((uint64_t)(uintptr_t)Address +
                                  sizeof(This->JumpInstructions32)));
    memcpy(This->JumpInstructions32 + 1u, &Offset, sizeof(Offset));
    if (Detour_ProtectRange(Address, sizeof(This->JumpInstructions32), VM_PROT_ALL) < 0)
        return -1;
    memcpy(Address, This->JumpInstructions32, sizeof(This->JumpInstructions32));
    __builtin___clear_cache((char *)Address,
                            (char *)Address + sizeof(This->JumpInstructions32));
    if (Detour_ProtectRange(Address, sizeof(This->JumpInstructions32),
                            VM_PROT_READ | VM_PROT_EXECUTE) < 0)
        return -2;
    return 0;
}
''' + s[end:]

start = s.index("void *Detour_DetourFunction64(Detour *This, uint64_t FunctionPtr, void *HookPtr) {")
end = s.index("\nvoid *Detour_DetourFunction32", start)
s = s[:start] + r'''void *Detour_DetourFunction64(Detour *This, uint64_t FunctionPtr, void *HookPtr) {
    if (!This || !FunctionPtr || !HookPtr) return NULL;

    const uint32_t InstructionSize =
        (uint32_t)Detour_GetInstructionSize(This, FunctionPtr,
                                            sizeof(This->JumpInstructions64));
    if (InstructionSize < sizeof(This->JumpInstructions64)) return NULL;

    int res = sceKernelMmap(0, sizeof(This->JumpInstructions64), VM_PROT_ALL,
                            0x1000 | 0x2, -1, 0, &This->TrampolinePtr);
    if (res < 0 || !This->TrampolinePtr) {
        This->TrampolinePtr = NULL;
        return NULL;
    }

    if (Detour_WriteJump64(This, This->TrampolinePtr, (uint64_t)(uintptr_t)HookPtr) != 0) {
        (void)sceKernelMunmap(This->TrampolinePtr, sizeof(This->JumpInstructions64));
        This->TrampolinePtr = NULL;
        return NULL;
    }

    This->FunctionPtr = (void *)(uintptr_t)FunctionPtr;
    This->HookPtr = HookPtr;
    if (Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize,
                            VM_PROT_ALL) < 0) {
        (void)sceKernelMunmap(This->TrampolinePtr, sizeof(This->JumpInstructions64));
        This->TrampolinePtr = NULL;
        This->FunctionPtr = NULL;
        This->HookPtr = NULL;
        return NULL;
    }

    This->StubSize = (size_t)InstructionSize + sizeof(This->JumpInstructions64);
    res = sceKernelMmap(0, This->StubSize, VM_PROT_ALL, 0x1000 | 0x2,
                        -1, 0, &This->StubPtr);
    if (res < 0 || !This->StubPtr) {
        (void)Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize,
                                  VM_PROT_READ | VM_PROT_EXECUTE);
        if (This->TrampolinePtr)
            (void)sceKernelMunmap(This->TrampolinePtr, sizeof(This->JumpInstructions64));
        This->TrampolinePtr = NULL;
        This->FunctionPtr = NULL;
        This->HookPtr = NULL;
        This->StubPtr = NULL;
        This->StubSize = 0u;
        return NULL;
    }

    memcpy(This->StubPtr, (const void *)(uintptr_t)FunctionPtr, InstructionSize);
    __builtin___clear_cache((char *)This->StubPtr,
                            (char *)This->StubPtr + InstructionSize);
    if (Detour_WriteJump64(This,
            (void *)((uintptr_t)This->StubPtr + InstructionSize),
            FunctionPtr + InstructionSize) != 0) {
        (void)Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize,
                                  VM_PROT_READ | VM_PROT_EXECUTE);
        (void)sceKernelMunmap(This->StubPtr, This->StubSize);
        (void)sceKernelMunmap(This->TrampolinePtr, sizeof(This->JumpInstructions64));
        This->StubPtr = NULL;
        This->StubSize = 0u;
        This->TrampolinePtr = NULL;
        This->FunctionPtr = NULL;
        This->HookPtr = NULL;
        return NULL;
    }

    memset((void *)(uintptr_t)FunctionPtr, 0x90, InstructionSize);
    if (Detour_WriteJump64(This, (void *)(uintptr_t)FunctionPtr,
                           (uint64_t)(uintptr_t)This->TrampolinePtr) != 0) {
        if (Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize,
                                VM_PROT_ALL) == 0) {
            memcpy((void *)(uintptr_t)FunctionPtr, This->StubPtr, InstructionSize);
            __builtin___clear_cache((char *)(uintptr_t)FunctionPtr,
                                    (char *)(uintptr_t)(FunctionPtr + InstructionSize));
            (void)Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize,
                                      VM_PROT_READ | VM_PROT_EXECUTE);
        }
        (void)sceKernelMunmap(This->StubPtr, This->StubSize);
        (void)sceKernelMunmap(This->TrampolinePtr, sizeof(This->JumpInstructions64));
        This->StubPtr = NULL;
        This->StubSize = 0u;
        This->TrampolinePtr = NULL;
        This->FunctionPtr = NULL;
        This->HookPtr = NULL;
        return NULL;
    }

    return This->StubPtr;
}
''' + s[end:]

# Keep the unused x32 entry point buildable, but route its protection changes
# through the same aligned helper and check each jump write.
start = s.index("void *Detour_DetourFunction32(Detour *This, uint64_t FunctionPtr, void *HookPtr) {")
end = s.index("\nvoid Detour_RestoreFunction", start)
old32 = s[start:end]
old32 = old32.replace(
    "Detour_WriteJump64(This, This->TrampolinePtr, (uint64_t) HookPtr);",
    "if (Detour_WriteJump64(This, This->TrampolinePtr, (uint64_t)(uintptr_t)HookPtr) != 0) { free(This->TrampolinePtr); This->TrampolinePtr = NULL; return NULL; }"
)
old32 = old32.replace(
    "sceKernelMprotect((void *) FunctionPtr, InstructionSize, VM_PROT_ALL);",
    "if (Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize, VM_PROT_ALL) < 0) { free(This->TrampolinePtr); This->TrampolinePtr = NULL; return NULL; }"
)
old32 = old32.replace(
    "Detour_WriteJump64(This, (void *) ((uint64_t)This->StubPtr + InstructionSize), (uint64_t)(FunctionPtr + InstructionSize));",
    "if (Detour_WriteJump64(This, (void *)((uintptr_t)This->StubPtr + InstructionSize), FunctionPtr + InstructionSize) != 0) { (void)Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize, VM_PROT_READ | VM_PROT_EXECUTE); (void)sceKernelMunmap(This->StubPtr, This->StubSize); free(This->TrampolinePtr); This->StubPtr = NULL; This->StubSize = 0u; This->TrampolinePtr = NULL; return NULL; }"
)
old32 = old32.replace(
    "Detour_WriteJump32(This, (void *) FunctionPtr, (uint64_t) This->TrampolinePtr);",
    "if (Detour_WriteJump32(This, (void *)(uintptr_t)FunctionPtr, (uint64_t)(uintptr_t)This->TrampolinePtr) != 0) { if (Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize, VM_PROT_ALL) == 0) { memcpy((void *)(uintptr_t)FunctionPtr, This->StubPtr, InstructionSize); (void)Detour_ProtectRange((void *)(uintptr_t)FunctionPtr, InstructionSize, VM_PROT_READ | VM_PROT_EXECUTE); } (void)sceKernelMunmap(This->StubPtr, This->StubSize); free(This->TrampolinePtr); This->StubPtr = NULL; This->StubSize = 0u; This->TrampolinePtr = NULL; return NULL; }"
)
s = s[:start] + old32 + s[end:]

# Restore original code using aligned protection, then return text to RX.
old_restore = r'''            sceKernelMprotect((void *) RestorePtr, RestoreSize, VM_PROT_ALL);
            memcpy((void *) RestorePtr, This->StubPtr, RestoreSize);'''
new_restore = r'''            if (Detour_ProtectRange(RestorePtr, RestoreSize, VM_PROT_ALL) < 0)
                return;
            memcpy(RestorePtr, This->StubPtr, RestoreSize);
            __builtin___clear_cache((char *)RestorePtr,
                                    (char *)RestorePtr + RestoreSize);
            (void)Detour_ProtectRange(RestorePtr, RestoreSize,
                                      VM_PROT_READ | VM_PROT_EXECUTE);'''
replace_once(old_restore, new_restore, "align detour restore protection")

# No raw unaligned protection calls may remain in the SDK detour source.
if "sceKernelMprotect((void *) FunctionPtr" in s or "sceKernelMprotect((void *) Address" in s or "sceKernelMprotect((void *) RestorePtr" in s:
    raise SystemExit("unaligned sceKernelMprotect call remains")
if s.count("static int Detour_ProtectRange(") != 1:
    raise SystemExit("aligned protection helper missing/duplicated")

path.write_text(s, encoding="utf-8")
print("Patched GoldHEN Detour.c: aligned page protections, checked writes, RX restore")
