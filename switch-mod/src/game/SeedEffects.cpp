#include "SeedEffects.hpp"

#include <cstdint>
#include <cstdio>
#include <cstring>

#include "../ap/ApFrameBridge.hpp"
#include "../ap/ApState.hpp"
#include "../hooks/DeathHook.hpp"
#include "../hooks/HookSymbols.hpp"
#include "../ui/CappyMessenger.hpp"
#include "../util/Log.hpp"
#include "../util/SymLookup.hpp"
#include "Kaizo.hpp"
#include "KingdomUnlock.hpp"

namespace smoap::game {

// StageWarp.cpp: send Mario back to his last checkpoint.
void restartFromCheckpoint(void* game_data_holder);

namespace {

using smoap::ap::ApState;

struct GameDataHolderAccessor { void* mData; };
struct GameDataHolderWriter   { void* mData; };

using GetCoinNumFn    = int  (*)(GameDataHolderAccessor);
using AddCoinFn       = void (*)(void* game_data_file, int);
using SubCoinFn       = void (*)(GameDataHolderWriter, int);
using UnlockWorldFn   = void (*)(GameDataHolderWriter, int);
using IsUnlockWorldFn = bool (*)(const void* game_progress_data, int);

GetCoinNumFn    s_getCoinNum    = nullptr;
AddCoinFn       s_addCoin       = nullptr;
SubCoinFn       s_subCoin       = nullptr;
UnlockWorldFn   s_unlockWorld   = nullptr;
IsUnlockWorldFn s_isUnlockWorld = nullptr;

constexpr int kMaxCoins = 9999;

// SMO 1.4.0 offsets.
constexpr std::size_t kHolderGameDataFile  = 0x20;
constexpr std::size_t kFileProgressData    = 0x6a0;
constexpr std::size_t kHitPointKidsMode    = 0x8;
constexpr std::size_t kHitPointHealth      = 0xc;
constexpr std::size_t kHitPointHasMaxUp    = 0x10;
constexpr std::size_t kHitPointForceNormal = 0x11;

// GameDataFile's bought-item lists: a pointer to 64 fixed-size name strings,
// the first empty one ending the list.
struct BoughtList {
    const char* type;  // wire name, matched by the bridge's shop_checks.py
    std::size_t offset;
};
constexpr BoughtList kBoughtLists[] = {
    {"cap", 0x6f8}, {"clothes", 0x700}, {"sticker", 0x708}, {"gift", 0x710},
};
constexpr std::size_t kBoughtEntries    = 64;
constexpr std::size_t kBoughtStride     = 0x58;
constexpr std::size_t kBoughtNameOffset = 0x8;

// How long a checkpoint trap waits for Mario to be controllable. After this
// it is applied anyway, so it can't hold up the effects behind it for good.
constexpr std::int64_t kCheckpointWaitMs = 60 * 1000;
constexpr std::int64_t kControllableMs   = 200;

template <typename T>
T& field(void* base, std::size_t offset) {
    return *reinterpret_cast<T*>(static_cast<std::uint8_t*>(base) + offset);
}

template <typename Fn>
void resolve(Fn& slot, const char* mangled) {
    const ptr addr = smoap::util::lookupSymbol(mangled);
    if (addr == 0) SMOAP_LOG_ERROR("SeedEffects: %s lookup FAILED", mangled);
    slot = reinterpret_cast<Fn>(addr);
}

// Change the coin counter within 0..9999. Returns the change that was made.
int changeCoins(void* gdh, int amount) {
    if (!s_getCoinNum || !s_addCoin || !s_subCoin) return 0;
    const int before = s_getCoinNum({gdh});
    std::int64_t target = static_cast<std::int64_t>(before) + amount;
    if (target < 0) target = 0;
    if (target > kMaxCoins) target = kMaxCoins;
    const int delta = static_cast<int>(target) - before;
    if (delta > 0) s_addCoin(field<void*>(gdh, kHolderGameDataFile), delta);
    if (delta < 0) s_subCoin({gdh}, -delta);
    return delta;
}

void lifeUp(void* hp) {
    const bool kids = field<bool>(hp, kHitPointKidsMode) &&
                      !field<bool>(hp, kHitPointForceNormal);
    field<bool>(hp, kHitPointHasMaxUp) = true;
    field<std::int32_t>(hp, kHitPointHealth) = kids ? 9 : 6;
}

// Never lethal: a trap should not trigger DeathLink for the whole group.
int damage(void* hp, int amount) {
    auto& health = field<std::int32_t>(hp, kHitPointHealth);
    const int before = health;
    if (before <= 1) return 0;
    health = before - amount < 1 ? 1 : before - amount;
    return before - health;
}

// Set while a flight redirected for a missing pass is under way.
const char* s_missing_pass = nullptr;
bool s_left_scene = false;

// The coin counter as of the last frame, to tell natural changes from ours.
int s_coin_baseline = -1;

// Returns false when the effect has to wait.
bool applyEffect(void* gdh, const smoap::ap::Effect& e, int& applied) {
    auto& st = ApState::instance();
    applied = e.amount;
    if (std::strcmp(e.kind, "coins") == 0) {
        applied = changeCoins(gdh, e.amount);
        if (s_coin_baseline >= 0) s_coin_baseline += applied;
    } else if (std::strcmp(e.kind, "life_up") == 0) {
        auto* hp = smoap::hooks::currentHitPointData(gdh);
        if (hp && !smoap::kaizo::tryGiveShield()) lifeUp(hp);
    } else if (std::strcmp(e.kind, "damage") == 0) {
        auto* hp = smoap::hooks::currentHitPointData(gdh);
        if (hp && !smoap::kaizo::tryStartShadowTrap()) applied = damage(hp, e.amount);
    } else if (std::strcmp(e.kind, "cappy") == 0) {
        st.cappy_trap_until_ms = ApState::nowMs() + e.amount * 1000LL;
    } else if (std::strcmp(e.kind, "checkpoint") == 0) {
        static int s_waiting_seq = 0;
        static std::int64_t s_waiting_since = 0;
        const auto now = ApState::nowMs();
        if (s_waiting_seq != e.seq) {
            s_waiting_seq = e.seq;
            s_waiting_since = now;
        }
        if (now - st.last_spin_input_ms > kControllableMs &&
            now - s_waiting_since < kCheckpointWaitMs) {
            return false;
        }
        restartFromCheckpoint(gdh);
    } else {
        SMOAP_LOG_WARN("[effect] unknown kind '%s'", e.kind);
        applied = 0;
    }
    return true;
}

void pumpEffects(void* gdh) {
    auto& st = ApState::instance();
    static smoap::ap::EffectDone s_last{};
    const smoap::ap::Effect* next = st.inbound_effects.peekRef();
    if (!next) return;
    // A repeated seq means the bridge missed our answer: answer again only.
    if (next->seq != s_last.seq) {
        int applied = 0;
        if (!applyEffect(gdh, *next, applied)) return;
        SMOAP_LOG_INFO("[effect] seq=%d %s %d -> %d", next->seq, next->kind,
                       next->amount, applied);
        s_last = {next->seq, applied};
    }
    if (st.outbound_effect_done.push(s_last)) st.inbound_effects.popDiscard();
}

void trackCoins(void* gdh) {
    auto& st = ApState::instance();
    if (st.coin_baseline_stale.exchange(false, std::memory_order_acq_rel)) {
        s_coin_baseline = -1;
    }
    if (!s_getCoinNum || !st.coin_link.load(std::memory_order_relaxed)) {
        s_coin_baseline = -1;
        return;
    }
    const int coins = s_getCoinNum({gdh});
    // Coins that change while the PC is away are not shared later.
    if (s_coin_baseline >= 0 && coins != s_coin_baseline &&
        st.conn.load(std::memory_order_relaxed) == smoap::ap::ConnState::Ready) {
        st.outbound_coin_delta.fetch_add(coins - s_coin_baseline,
                                         std::memory_order_relaxed);
    }
    s_coin_baseline = coins;
}

// Report everything the save has bought. Session dedupe drops repeats, so this
// covers new purchases and ones made while the PC client was closed.
void reportPurchases(void* gdh) {
    void* file = field<void*>(gdh, kHolderGameDataFile);
    if (!file) return;
    for (const auto& list : kBoughtLists) {
        auto* entries = field<std::uint8_t*>(file, list.offset);
        if (!entries) continue;
        for (std::size_t i = 0; i < kBoughtEntries; ++i) {
            const char* name = field<const char*>(
                entries, i * kBoughtStride + kBoughtNameOffset);
            if (!name || !*name) break;
            smoap::ap::reportShopPurchase(list.type, name);
        }
    }
}

// Once Mario is in one branch of a fork, open the other one too. The game
// would otherwise ask for this branch's moons first.
void openOtherBranch(void* gdh) {
    if (!s_unlockWorld || !s_isUnlockWorld) return;
    const char* here = currentKingdomShort();
    void* file = field<void*>(gdh, kHolderGameDataFile);
    if (!here || !file) return;
    constexpr const char* kForks[][2] = {
        {"Lake", "Wooded"}, {"Wooded", "Lake"}, {"Snow", "Seaside"}, {"Seaside", "Snow"},
    };
    for (const auto& fork : kForks) {
        if (std::strcmp(here, fork[0]) != 0) continue;
        const int other = worldIdFromKingdomShort(fork[1]);
        if (other < 0 || !field<void*>(file, kFileProgressData) ||
            isGameWorldUnlocked(gdh, other)) return;
        SMOAP_LOG_INFO("[forks] in %s: unlocking %s", fork[0], fork[1]);
        s_unlockWorld({gdh}, other);
        return;
    }
}

}  // namespace

bool isGameWorldUnlocked(void* holder, int world_id) {
    if (!holder || world_id < 0 || !s_isUnlockWorld) return false;
    void* file = field<void*>(holder, kHolderGameDataFile);
    const void* progress = file ? field<void*>(file, kFileProgressData) : nullptr;
    return progress && s_isUnlockWorld(progress, world_id);
}

void installSeedEffectSymbols() {
    resolve(s_getCoinNum, "_ZN16GameDataFunction10getCoinNumE22GameDataHolderAccessor");
    resolve(s_addCoin, "_ZN12GameDataFile7addCoinEi");
    resolve(s_subCoin, "_ZN16GameDataFunction7subCoinE20GameDataHolderWriteri");
    resolve(s_unlockWorld, smoap::sym::kGameDataFunctionUnlockWorld);
    resolve(s_isUnlockWorld, "_ZNK16GameProgressData13isUnlockWorldEi");
}

void notifyMissingPass(const char* kingdom) {
    s_missing_pass = kingdom;
    s_left_scene = false;
}

void tickSeedEffects() {
    auto& st = ApState::instance();
    // A message queued before the flight is wiped by the scene change.
    if (s_missing_pass) {
        if (!st.scene_cache.load(std::memory_order_relaxed)) {
            s_left_scene = true;
        } else if (s_left_scene) {
            char text[64];
            std::snprintf(text, sizeof(text), "You need the %s Pass!", s_missing_pass);
            smoap::ui::CappyMessenger::instance().enqueueSystem(text);
            s_missing_pass = nullptr;
        }
    }
    void* gdh = st.game_data_holder_cache.load(std::memory_order_relaxed);
    // Same gate as an inbound DeathLink: Mario is in a loaded save's stage.
    if (!gdh || !st.scene_cache.load(std::memory_order_relaxed) ||
        !smoap::ui::CappyMessenger::instance().hasDispatchedSinceReset()) {
        return;
    }
    trackCoins(gdh);
    pumpEffects(gdh);

    static int s_tick = 0;
    if (++s_tick < 60) return;
    s_tick = 0;
    // Wait for the snapshot: the bridge uses it to spot another seed's save.
    if (st.shop_checks.load(std::memory_order_relaxed) &&
        st.snapshot_sent.load(std::memory_order_acquire)) {
        reportPurchases(gdh);
    }
    if (st.kingdom_order.load(std::memory_order_relaxed) !=
        smoap::ap::kKingdomOrderLinear) {
        openOtherBranch(gdh);
    }
}

}  // namespace smoap::game
