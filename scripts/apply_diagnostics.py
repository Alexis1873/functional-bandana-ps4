from pathlib import Path
import sys

path = Path(sys.argv[1])
s = path.read_text()
old = '''/* Disable varargs logging in the runtime path; the GoldHEN SDK documents
 * PRX crashes associated with printf-based logging. */
#define printf(...) ((void)0)
'''
assert old in s, 'logging-disable block not found'
s = s.replace(old, '''/* Diagnostic build: printf is routed through the GoldHEN SDK libc logger. */
#define FB_DIAGNOSTIC_READ_ONLY 1
''', 1)

old = '''static int player_is_wearing_known_mask(int ped) {
    init_mask_hashes();
    /* Arthur story bandana CLOTHING_ITEM hash, not the drawable-name JOAAT. */
    if (gh_is_using_component(g_base, ped, HASH_PLAYER_ZERO_BANDANA)) return 1;
    /* Preserve the original Functional Bandana hash query. The target
     * _IS_META_PED_USING_COMPONENT helper searches the MetaPed component
     * and drawable hash lists; it is not a category-only native.
     * Use asset-GUID enumeration as a fallback for additional drawables. */
    for (uint32_t i = 0; i < MASK_NAME_COUNT; ++i) {
        if (gh_is_using_component(g_base, ped, g_mask_hashes[i]))
            return 1;
    }
    for (uint32_t index = 0; index < MASK_ASSET_SCAN_LIMIT; ++index) {
        uint32_t drawable = 0u, albedo = 0u, normal = 0u, material = 0u;
        if (!gh_get_meta_ped_asset_guids(g_base, ped, (int32_t)index,
                                         &drawable, &albedo, &normal, &material))
            break;
        if (drawable == 0u) continue;
        for (uint32_t i = 0; i < MASK_NAME_COUNT; ++i) {
            if (drawable == g_mask_hashes[i]) return 1;
        }
    }
    return 0;
}
'''
new = '''typedef struct {
    int item_hash_result;
    int bandana_model_result;
    int match_source;
    uint32_t matched_hash;
    uint32_t assets_seen;
    uint32_t first_drawable;
    uint32_t second_drawable;
    int bandana_asset_match;
} MaskProbeDiagnostic;

static int player_is_wearing_known_mask(int ped, MaskProbeDiagnostic *diag) {
    init_mask_hashes();
    if (diag) memset(diag, 0, sizeof(*diag));

    /* 0x9F37DDC6 is the Arthur KIT_BANDANA CLOTHING_ITEM hash. Keep it as a
     * separate probe; the original ASI's component query uses drawable-name
     * JOAAT values such as player_zero_mask_001_shirt. */
    int item_result = gh_is_using_component(g_base, ped, HASH_PLAYER_ZERO_BANDANA);
    if (diag) diag->item_hash_result = item_result;
    if (item_result) {
        if (diag) { diag->match_source = 1; diag->matched_hash = HASH_PLAYER_ZERO_BANDANA; }
        return 1;
    }

    const uint32_t bandana_model_hash = joaat_ci("player_zero_mask_001_shirt");
    /* Preserve the original Functional Bandana list and record the precise
     * component hash that matched (if any). */
    for (uint32_t i = 0; i < MASK_NAME_COUNT; ++i) {
        int component_result = gh_is_using_component(g_base, ped, g_mask_hashes[i]);
        if (diag && g_mask_hashes[i] == bandana_model_hash)
            diag->bandana_model_result = component_result;
        if (component_result) {
            if (diag) { diag->match_source = 2; diag->matched_hash = g_mask_hashes[i]; }
            return 1;
        }
    }

    /* GET_META_PED_ASSET_GUIDS is only a fallback; capture a small sample for
     * the first on-console diagnostic so we can compare live asset GUIDs. */
    for (uint32_t index = 0; index < MASK_ASSET_SCAN_LIMIT; ++index) {
        uint32_t drawable = 0u, albedo = 0u, normal = 0u, material = 0u;
        if (!gh_get_meta_ped_asset_guids(g_base, ped, (int32_t)index,
                                         &drawable, &albedo, &normal, &material))
            break;
        if (diag) {
            ++diag->assets_seen;
            if (index == 0u) diag->first_drawable = drawable;
            if (index == 1u) diag->second_drawable = drawable;
            if (drawable == bandana_model_hash) diag->bandana_asset_match = 1;
        }
        if (drawable == 0u) continue;
        for (uint32_t i = 0; i < MASK_NAME_COUNT; ++i) {
            if (drawable == g_mask_hashes[i]) {
                if (diag) { diag->match_source = 3; diag->matched_hash = drawable; }
                return 1;
            }
        }
    }
    return 0;
}

static unsigned int g_diag_mask_probe_count = 0u;
static unsigned int g_diag_honor_log_count = 0u;
static int g_diag_identity_snapshot_valid = 0;
static uint64_t g_diag_identity_last[10];
static uint32_t g_diag_identity_valid_mask = 0u;

static void log_identity_global_snapshot(int masked) {
    static const uint32_t ids[10] = {
        0x1D8443u, 0x1D8446u, 0x1D8447u,
        0x1D8448u, 0x1D8449u, 0x1D844Au,
        0x1D844Bu, 0x1D844Cu, 0x1D844Du, 0x1D891Fu
    };
    uint64_t values[10] = {0};
    uint32_t valid_mask = 0u;
    for (uint32_t i = 0; i < 10u; ++i) {
        const volatile uint64_t *slot = gh_get_global_ptr(g_base, ids[i]);
        if (slot) {
            values[i] = *slot;
            valid_mask |= (1u << i);
        }
    }
    if (!g_diag_identity_snapshot_valid || valid_mask != g_diag_identity_valid_mask ||
        memcmp(values, g_diag_identity_last, sizeof(values)) != 0) {
        printf("[FB-DIAG] identity mask=%u valid=%03X gate=%016llX reset=%016llX state=%016llX textA=%016llX,%016llX,%016llX textB=%016llX,%016llX,%016llX bounty=%016llX\\n",
               (unsigned int)(masked != 0), (unsigned int)valid_mask,
               (unsigned long long)values[0], (unsigned long long)values[1],
               (unsigned long long)values[2], (unsigned long long)values[3],
               (unsigned long long)values[4], (unsigned long long)values[5],
               (unsigned long long)values[6], (unsigned long long)values[7],
               (unsigned long long)values[8], (unsigned long long)values[9]);
        memcpy(g_diag_identity_last, values, sizeof(values));
        g_diag_identity_valid_mask = valid_mask;
        g_diag_identity_snapshot_valid = 1;
    }
}

static void log_honor_global_snapshot(int masked) {
    const volatile uint64_t *honor = gh_get_global_ptr(g_base, GLOBAL_HONOR_VALUE);
    const volatile uint64_t *unlock = gh_get_global_ptr(g_base, GLOBAL_HONOR_RANGE_FLAG);
    uint64_t raw_honor = honor ? *honor : 0u;
    uint64_t raw_unlock = unlock ? *unlock : 0u;
    if (g_diag_honor_log_count < 8u ||
        (g_diag_honor_log_count > 8u && (g_diag_honor_log_count % 128u) == 0u)) {
        printf("[FB-DIAG] honor mask=%u ptr=%u/%u raw=%016llX low=%d rangeRaw=%016llX\\n",
               (unsigned int)(masked != 0), (unsigned int)(honor != NULL),
               (unsigned int)(unlock != NULL), (unsigned long long)raw_honor,
               (int32_t)(uint32_t)raw_honor, (unsigned long long)raw_unlock);
    }
    ++g_diag_honor_log_count;
}
'''
assert old in s, 'mask detector function not found'
s = s.replace(old, new, 1)

old = '''static void refresh_honor_global_guard(int masked) {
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
new = '''static void refresh_honor_global_guard(int masked) {
    log_honor_global_snapshot(masked);
    const volatile uint64_t *honor_raw = gh_get_global_ptr(g_base, GLOBAL_HONOR_VALUE);
    const volatile uint64_t *unlock_raw = gh_get_global_ptr(g_base, GLOBAL_HONOR_RANGE_FLAG);
    if (!honor_raw || !unlock_raw) {
        g_honor_global_active = 0;
        return;
    }

    const uint64_t raw = *honor_raw;
    const uint64_t raw_unlock = *unlock_raw;
    const int32_t current = (int32_t)(uint32_t)raw;
    const int32_t unlock = (int32_t)(uint32_t)raw_unlock;
    const int32_t limit = ((unlock & (1 << 6)) != 0) ? 320 : 240;
    if (current < -limit || current > limit) {
        g_honor_global_active = 0;
        return;
    }

    if (!masked) {
        g_honor_global_active = 0;
        return;
    }
    if (!g_honor_global_active) {
        g_honor_global_baseline = current;
        g_honor_global_active = 1;
        printf("[FB-DIAG] honor baseline established=%d raw=%016llX\\n",
               current, (unsigned long long)raw);
        return;
    }
    if (current < g_honor_global_baseline) {
        printf("[FB-DIAG] honor decrease observed baseline=%d current=%d raw=%016llX (write disabled)\\n",
               g_honor_global_baseline, current, (unsigned long long)raw);
        if (!FB_DIAGNOSTIC_READ_ONLY) {
            *get_story_honor_slot(GLOBAL_HONOR_VALUE) = g_honor_global_baseline;
            write_honor_current_stat(g_honor_global_baseline);
        }
    } else if (current > g_honor_global_baseline) {
        g_honor_global_baseline = current;
        printf("[FB-DIAG] honor increase accepted=%d\\n", current);
    }
}
'''
assert old in s, 'honor guard block not found'
s = s.replace(old, new, 1)

old = '''static void apply_honor_controls(int ped, int wearing_mask) {
    if (ped <= 0) return;

    /* Register these keys on the game script thread at the first player-ped
     * callback, not only after a bandana is equipped. */
    refresh_honor_global_guard(wearing_mask);
    (void)ensure_honor_override_decorator();

    /* Do not set PCF_DisableHonorModifiers on the player: that flag can
     * suppress positive honor modifiers as well. Victim decorators neutralize
     * kill/KO honor events while masked. */
    if (wearing_mask) {
        if (g_honor_ped_scan_throttle == 0u ||
            ++g_honor_ped_scan_throttle >= HONOR_PED_SCAN_INTERVAL_CALLS) {
            scan_and_mark_honor_peds(ped);
            g_honor_ped_scan_throttle = 1u;
        }
    } else {
        g_honor_ped_scan_throttle = 0u;
        restore_honor_ped_decorators();
    }
}
'''
new = '''static void apply_honor_controls(int ped, int wearing_mask) {
    if (ped <= 0) return;

    /* Temporary diagnostic build: observe the honor and identity globals but
     * do not write script globals, stats, or NPC decorators until the console
     * confirms the target slots and mask detector. */
    refresh_honor_global_guard(wearing_mask);
    log_identity_global_snapshot(wearing_mask);
    if (FB_DIAGNOSTIC_READ_ONLY) return;

    (void)ensure_honor_override_decorator();
    if (wearing_mask) {
        if (g_honor_ped_scan_throttle == 0u ||
            ++g_honor_ped_scan_throttle >= HONOR_PED_SCAN_INTERVAL_CALLS) {
            scan_and_mark_honor_peds(ped);
            g_honor_ped_scan_throttle = 1u;
        }
    } else {
        g_honor_ped_scan_throttle = 0u;
        restore_honor_ped_decorators();
    }
}
'''
assert old in s, 'apply honor controls block not found'
s = s.replace(old, new, 1)

old = '''    int was_mask_active = g_mask_active;
    int wearing_mask = player_is_wearing_known_mask(ped);
    g_mask_active = wearing_mask;
'''
new = '''    int was_mask_active = g_mask_active;
    MaskProbeDiagnostic probe;
    int wearing_mask = player_is_wearing_known_mask(ped, &probe);
    g_mask_active = wearing_mask;
    if (g_diag_mask_probe_count < 12u || wearing_mask != was_mask_active) {
        printf("[FB-DIAG] mask ped=%08X active=%u itemHashResult=%d bandanaModelHash=%08X modelResult=%d source=%d matched=%08X assets=%u first=%08X second=%08X bandanaAsset=%d\\n",
               (unsigned int)ped, (unsigned int)(wearing_mask != 0),
               probe.item_hash_result,
               (unsigned int)joaat_ci("player_zero_mask_001_shirt"),
               probe.bandana_model_result, probe.match_source,
               (unsigned int)probe.matched_hash, (unsigned int)probe.assets_seen,
               (unsigned int)probe.first_drawable, (unsigned int)probe.second_drawable,
               probe.bandana_asset_match);
        ++g_diag_mask_probe_count;
    }
'''
assert old in s, 'refresh mask detect code not found'
s = s.replace(old, new, 1)

# Snapshot the identity-related globals after REPORT_CRIME's original handler.
old = '''    if (changed_bounty) args[2] = old_bounty;
    if (changed_known) args[4] = old_known;
}
'''
new = '''    if (changed_bounty) args[2] = old_bounty;
    if (changed_known) args[4] = old_known;
    /* Capture post-native identity transitions as well as periodic changes. */
    log_identity_global_snapshot(g_mask_active);
}
'''
assert old in s, 'REPORT_CRIME handler tail not found'
s = s.replace(old, new, 1)

# Reset diagnostics cleanly on unload.
old = '''    g_honor_global_active = 0;
    g_honor_global_baseline = 0;
}
'''
new = '''    g_honor_global_active = 0;
    g_honor_global_baseline = 0;
    g_diag_mask_probe_count = 0u;
    g_diag_honor_log_count = 0u;
    g_diag_identity_snapshot_valid = 0;
    memset(g_diag_identity_last, 0, sizeof(g_diag_identity_last));
    g_diag_identity_valid_mask = 0u;
}
'''
assert old in s, 'shutdown reset block not found'
s = s.replace(old, new, 1)

# The GoldHEN SDK documents PRINTF=1 as the alternate logger when KLog
# varargs logging causes crashes. Make the same option reach this plugin's
# translation units, not only the SDK library.
makefile = path.parent.parent / 'Makefile'
if makefile.exists():
    m = makefile.read_text()
    marker = 'LDFLAGS :='
    if 'ifeq ($(PRINTF),1)\nCFLAGS += -D__USE_PRINTF__\nendif' not in m:
        assert marker in m, 'Makefile LDFLAGS marker not found'
        m = m.replace(marker, 'ifeq ($(PRINTF),1)\nCFLAGS += -D__USE_PRINTF__\nendif\n\n' + marker, 1)
        makefile.write_text(m)

path.write_text(s)
print(f'patched {path}')
