// Capture lock + cap-name → bit-index mapping.
//
// Hakkun port: nn::ro::LookupSymbol → hk::ro::lookupSymbol; all other logic
// retained verbatim from production switch-mod.

#include "CaptureGate.hpp"

#include <atomic>
#include <cstring>

#include <hk/ro/RoUtil.h>

#include "../ap/ApProtocol.hpp"
#include "../ap/ApState.hpp"
#include "../ap/capture_table.h"  // kCaptureNames, kCaptureHackNames
#include "../hooks/HookSymbols.hpp"
#include "../util/Log.hpp"
#include "../util/SymLookup.hpp"

struct GameDataHolderWriter   { void* mData; };
struct GameDataHolderAccessor { void* mData; };

namespace smoap::game {

namespace {

using AddHackDictionaryFn      = void (*)(GameDataHolderWriter, const char*);
using IsExistInHackDictionaryFn = bool (*)(GameDataHolderAccessor, const char*);

// sead::SafeString as al::startSe reads it: vtable, then the string pointer.
// The only virtual it calls is assureTermination, a no-op for literals.
struct SafeStringView {
    const void* vtable;
    const char* str;
};
using SafeStringVirtualFn = void (*)(const void*);
void safeStringNoop(const void*) {}
constexpr SafeStringVirtualFn kSafeStringVtable[] = {
    safeStringNoop, safeStringNoop, safeStringNoop, safeStringNoop,
};

// al::LiveActor inherits IUseNerve, IUseEffectKeeper, IUseAudioKeeper, ...
constexpr std::size_t kLiveActorAudioKeeperOffset = 0x10;

using StartSeFn = void (*)(const void* audio_user, const SafeStringView* name);
StartSeFn s_startSe = nullptr;

AddHackDictionaryFn       s_addHackDictionary       = nullptr;
IsExistInHackDictionaryFn s_isExistInHackDictionary = nullptr;

// Always-unlocked captures whose dict entries we pre-populate at scene load,
// independent of AP grants. The apworld excludes these from the AP item pool
// (free / always-available) so the compendium needs them written here.
inline constexpr std::array<std::string_view, 3> kBaselineHacks = {
    "Frog",
    "ElectricWire",
    "Koopa",
};

// Runtime capture hack-name table populated from Bridge `capture_table` msg.
// Fixed BSS storage (zero heap allocation, M6.1 allocator-safe).
struct RuntimeCaptureAlias {
    char hack[smoap::ap::kCheckFieldCap] = {};
    std::uint8_t bit = 0xff;
};

char g_rt_hack_names[smoap::ap::kCaptureTableMaxEntries][smoap::ap::kCheckFieldCap]{};
std::size_t g_rt_hack_count = 0;
RuntimeCaptureAlias g_rt_aliases[smoap::ap::kCaptureTableMaxAliases]{};
std::size_t g_rt_alias_count = 0;
bool g_rt_capture_active = false;
std::atomic_flag g_rt_capture_lock = ATOMIC_FLAG_INIT;

struct CaptureTableGuard {
    CaptureTableGuard()  { while (g_rt_capture_lock.test_and_set(std::memory_order_acquire)) {} }
    ~CaptureTableGuard() { g_rt_capture_lock.clear(std::memory_order_release); }
};

void copyHackField(char (&dst)[smoap::ap::kCheckFieldCap], const char* src) {
    if (!src) {
        dst[0] = '\0';
        return;
    }
    std::size_t i = 0;
    while (i + 1 < smoap::ap::kCheckFieldCap && src[i] != '\0') {
        dst[i] = src[i];
        ++i;
    }
    dst[i] = '\0';
}

}  // namespace

void setRuntimeCaptureTable(const smoap::ap::CaptureTable& table) {
    CaptureTableGuard g;
    std::memset(g_rt_hack_names, 0, sizeof(g_rt_hack_names));
    g_rt_hack_count = 0;
    g_rt_alias_count = 0;

    for (std::size_t i = 0; i < table.entry_count; ++i) {
        const auto& e = table.entries[i];
        if (e.bit >= smoap::ap::kCaptureTableMaxEntries || e.hack[0] == '\0') continue;
        copyHackField(g_rt_hack_names[e.bit], e.hack);
        if (static_cast<std::size_t>(e.bit) + 1 > g_rt_hack_count) {
            g_rt_hack_count = static_cast<std::size_t>(e.bit) + 1;
        }
    }
    for (std::size_t i = 0; i < table.alias_count; ++i) {
        const auto& a = table.aliases[i];
        if (a.bit >= smoap::ap::kCaptureTableMaxEntries || a.hack[0] == '\0') continue;
        if (g_rt_alias_count >= smoap::ap::kCaptureTableMaxAliases) break;
        copyHackField(g_rt_aliases[g_rt_alias_count].hack, a.hack);
        g_rt_aliases[g_rt_alias_count].bit = a.bit;
        ++g_rt_alias_count;
    }
    g_rt_capture_active = (g_rt_hack_count > 0);
}

std::uint8_t captureBitFor(const char* cap_name) {
    if (!cap_name) return 0xff;
    const std::size_t n = std::strlen(cap_name);
    {
        CaptureTableGuard g;
        if (g_rt_capture_active) {
            for (std::size_t i = 0; i < g_rt_hack_count; ++i) {
                if (g_rt_hack_names[i][0] != '\0'
                    && std::strcmp(cap_name, g_rt_hack_names[i]) == 0) {
                    return static_cast<std::uint8_t>(i);
                }
            }
            for (std::uint8_t i = 0; i < kCaptureNames.size(); ++i) {
                const auto& sv = kCaptureNames[i];
                if (sv.size() == n && std::memcmp(cap_name, sv.data(), n) == 0) return i;
            }
            for (std::size_t i = 0; i < g_rt_alias_count; ++i) {
                if (std::strcmp(cap_name, g_rt_aliases[i].hack) == 0) {
                    return g_rt_aliases[i].bit;
                }
            }
            return 0xff;
        }
    }
    for (std::uint8_t i = 0; i < kCaptureHackNames.size(); ++i) {
        const auto& sv = kCaptureHackNames[i];
        if (sv.size() == n && std::memcmp(cap_name, sv.data(), n) == 0) return i;
    }
    for (std::uint8_t i = 0; i < kCaptureNames.size(); ++i) {
        const auto& sv = kCaptureNames[i];
        if (sv.size() == n && std::memcmp(cap_name, sv.data(), n) == 0) return i;
    }
    for (const auto& alias : kCaptureHackAliases) {
        if (alias.hack_name.size() == n
            && std::memcmp(cap_name, alias.hack_name.data(), n) == 0) {
            return alias.bit;
        }
    }
    return 0xff;
}

bool captureBlocked(const char* cap_name) {
    const std::uint8_t bit = captureBitFor(cap_name);
    if (bit == 0xff) return false;
    return !smoap::ap::ApState::instance().captures_unlocked.test(bit);
}

std::string nameForHackData(/* const PlayerHackData* data */) {
    return {};
}

void playSE_NG(const void* player_actor) {
    if (!player_actor || !s_startSe) return;
    // Entry in the player's own sound table ("Mario" user).
    static const SafeStringView kName{kSafeStringVtable, "UIInvalid"};
    s_startSe(static_cast<const std::uint8_t*>(player_actor) +
                  kLiveActorAudioKeeperOffset,
              &kName);
}

void enumerateOwnedCaptures(CaptureEnumerationCallback cb, void* ctx) {
    if (!cb || !s_isExistInHackDictionary) {
        SMOAP_LOG_WARN("[snapshot] enumerateOwnedCaptures skipped: cb=%p sym=%p",
                       reinterpret_cast<void*>(cb),
                       reinterpret_cast<void*>(s_isExistInHackDictionary));
        return;
    }
    void* gdh = smoap::ap::ApState::instance().game_data_holder_cache.load(
        std::memory_order_relaxed);
    if (!gdh) {
        SMOAP_LOG_WARN("[snapshot] enumerateOwnedCaptures: GameDataHolder not cached yet");
        return;
    }
    GameDataHolderAccessor acc{gdh};
    int emitted = 0;
    bool used_rt = false;
    {
        CaptureTableGuard g;
        if (g_rt_capture_active) {
            used_rt = true;
            for (std::size_t i = 0; i < g_rt_hack_count; ++i) {
                const char* name = g_rt_hack_names[i];
                if (!name[0]) continue;
                if (s_isExistInHackDictionary(acc, name)) {
                    cb(ctx, name);
                    ++emitted;
                }
            }
            for (std::size_t i = 0; i < g_rt_alias_count; ++i) {
                const char* name = g_rt_aliases[i].hack;
                if (!name[0]) continue;
                if (s_isExistInHackDictionary(acc, name)) {
                    cb(ctx, name);
                    ++emitted;
                }
            }
        }
    }
    if (!used_rt) {
        for (const auto& sv : kCaptureHackNames) {
            if (sv.empty()) continue;
            const char* name = sv.data();
            if (s_isExistInHackDictionary(acc, name)) {
                cb(ctx, name);
                ++emitted;
            }
        }
        for (const auto& alias : kCaptureHackAliases) {
            if (alias.hack_name.empty()) continue;
            const char* name = alias.hack_name.data();
            if (s_isExistInHackDictionary(acc, name)) {
                cb(ctx, name);
                ++emitted;
            }
        }
    }
    SMOAP_LOG_INFO("[snapshot] enumerateOwnedCaptures emitted=%d", emitted);
}

bool captureAlreadyInDictionary(const char* hack_name) {
    if (!hack_name || !*hack_name) return false;
    if (!s_isExistInHackDictionary) return false;
    void* gdh = smoap::ap::ApState::instance().game_data_holder_cache.load(
        std::memory_order_relaxed);
    if (!gdh) return false;
    GameDataHolderAccessor acc{gdh};
    return s_isExistInHackDictionary(acc, hack_name);
}

bool grantCapture(const char* cap_name, const char* hack_name) {
    if (!hack_name || !*hack_name) {
        SMOAP_LOG_WARN("[m6-capture] dropped: empty hack_name (cap='%s')",
                       cap_name ? cap_name : "");
        return false;
    }
    if (!s_addHackDictionary || !s_isExistInHackDictionary) {
        SMOAP_LOG_WARN("[m6-capture] dropped: symbols unresolved "
                       "(cap='%s' hack='%s')",
                       cap_name ? cap_name : "", hack_name);
        return false;
    }
    auto& st = smoap::ap::ApState::instance();
    if (!st.scene_cache.load(std::memory_order_relaxed)) {
        SMOAP_LOG_WARN("[m6-capture] dropped: scene not loaded yet "
                       "(cap='%s' hack='%s') — reconciler will retry",
                       cap_name ? cap_name : "", hack_name);
        return false;
    }
    void* gdh = st.game_data_holder_cache.load(std::memory_order_relaxed);
    if (!gdh) {
        SMOAP_LOG_WARN("[m6-capture] dropped: GameDataHolder not cached yet "
                       "(cap='%s' hack='%s')",
                       cap_name ? cap_name : "", hack_name);
        return false;
    }
    GameDataHolderAccessor acc{gdh};
    if (s_isExistInHackDictionary(acc, hack_name)) {
        SMOAP_LOG_INFO("[m6-capture] already in dictionary cap='%s' hack='%s'",
                       cap_name ? cap_name : "", hack_name);
        return true;
    }
    GameDataHolderWriter w{gdh};
    SMOAP_LOG_INFO("[m6-capture] grantCapture firing cap='%s' hack='%s'",
                   cap_name ? cap_name : "", hack_name);
    s_addHackDictionary(w, hack_name);
    SMOAP_LOG_INFO("[m6-capture] addHackDictionary OK cap='%s' hack='%s'",
                   cap_name ? cap_name : "", hack_name);
    return true;
}

void reconcileCaptureDictionary() {
    auto& s = smoap::ap::ApState::instance();
    if (!s_addHackDictionary || !s_isExistInHackDictionary) return;
    if (!s.scene_cache.load(std::memory_order_relaxed)) return;
    void* gdh = s.game_data_holder_cache.load(std::memory_order_relaxed);
    if (!gdh) return;

    GameDataHolderAccessor acc{gdh};
    GameDataHolderWriter   w{gdh};

    for (const auto& sv : kBaselineHacks) {
        if (sv.empty()) continue;
        const char* hack = sv.data();
        if (s_isExistInHackDictionary(acc, hack)) continue;
        SMOAP_LOG_INFO("[m6-capture] baseline pre-populate hack='%s'", hack);
        s_addHackDictionary(w, hack);
    }

    if (s.captures_unlocked.none()) return;

    bool used_rt = false;
    {
        CaptureTableGuard g;
        if (g_rt_capture_active) {
            used_rt = true;
            for (std::size_t i = 0; i < g_rt_hack_count; ++i) {
                if (!s.captures_unlocked.test(i)) continue;
                const char* hack = g_rt_hack_names[i];
                if (!hack[0]) continue;
                if (s_isExistInHackDictionary(acc, hack)) continue;
                SMOAP_LOG_INFO("[m6-capture] reconcile firing for bit=%u hack='%s'",
                               static_cast<unsigned>(i), hack);
                s_addHackDictionary(w, hack);
            }
            for (std::size_t i = 0; i < g_rt_alias_count; ++i) {
                const auto& alias = g_rt_aliases[i];
                if (!s.captures_unlocked.test(alias.bit)) continue;
                if (!alias.hack[0]) continue;
                if (s_isExistInHackDictionary(acc, alias.hack)) continue;
                SMOAP_LOG_INFO("[m6-capture] reconcile alias firing for bit=%u hack='%s'",
                               static_cast<unsigned>(alias.bit), alias.hack);
                s_addHackDictionary(w, alias.hack);
            }
        }
    }
    if (used_rt) return;

    for (std::uint8_t i = 0; i < kCaptureHackNames.size(); ++i) {
        if (!s.captures_unlocked.test(i)) continue;
        const auto& sv = kCaptureHackNames[i];
        if (sv.empty()) continue;
        const char* hack = sv.data();
        if (s_isExistInHackDictionary(acc, hack)) continue;
        SMOAP_LOG_INFO("[m6-capture] reconcile firing for bit=%u hack='%s'",
                       static_cast<unsigned>(i), hack);
        s_addHackDictionary(w, hack);
    }

    // Alias entries: ensure Lake-Puzzle / Goomba-PicMatch dict entries land
    // when the player owns the (single) AP item that gates both Nintendo
    // variants. Without this the Lake puzzle piece compendium slot stays
    // empty even after the AP grant.
    for (const auto& alias : kCaptureHackAliases) {
        if (!s.captures_unlocked.test(alias.bit)) continue;
        if (alias.hack_name.empty()) continue;
        const char* hack = alias.hack_name.data();
        if (s_isExistInHackDictionary(acc, hack)) continue;
        SMOAP_LOG_INFO("[m6-capture] reconcile alias firing for bit=%u hack='%s'",
                       static_cast<unsigned>(alias.bit), hack);
        s_addHackDictionary(w, hack);
    }
}

void installCaptureGrantSymbols() {
    ptr addr = smoap::util::lookupSymbol(smoap::sym::kGameDataFunctionAddHackDictionary);
    if (addr == 0) {
        SMOAP_LOG_ERROR("addHackDictionary lookup FAILED");
    } else {
        s_addHackDictionary = reinterpret_cast<AddHackDictionaryFn>(addr);
        SMOAP_LOG_INFO("addHackDictionary resolved @ 0x%lx",
                       static_cast<unsigned long>(addr));
    }
    addr = smoap::util::lookupSymbol(smoap::sym::kGameDataFunctionIsExistInHackDictionary);
    if (addr == 0) {
        SMOAP_LOG_ERROR("isExistInHackDictionary lookup FAILED");
    } else {
        s_isExistInHackDictionary = reinterpret_cast<IsExistInHackDictionaryFn>(addr);
        SMOAP_LOG_INFO("isExistInHackDictionary resolved @ 0x%lx",
                       static_cast<unsigned long>(addr));
    }
    addr = smoap::util::lookupSymbol(
        "_ZN2al7startSeEPKNS_15IUseAudioKeeperERKN4sead14SafeStringBaseIcEE");
    if (addr == 0) {
        SMOAP_LOG_WARN("al::startSe lookup FAILED — no locked-capture sound");
    } else {
        s_startSe = reinterpret_cast<StartSeFn>(addr);
    }
}

}  // namespace smoap::game
