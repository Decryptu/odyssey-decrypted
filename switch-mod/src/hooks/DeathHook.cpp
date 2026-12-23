// Hook on PlayerHitPointData::kill().
//
// Three responsibilities:
//   1. Outbound: emit a debounced death event for the bridge.
//   2. Inbound apply support: synthKillMario re-invokes kill() via the
//      trampoline's orig (skipping our callback).
//   3. Loopback guard: synthetic kills set ApState::synthetic_death_this_frame
//      before calling orig.

#include "hk/hook/Trampoline.h"
#include "hk/types.h"

#include <cstddef>
#include <cstdint>

#include "DeathHook.hpp"

#include "../ap/ApFrameBridge.hpp"
#include "../ap/ApState.hpp"
#include "../game/Kaizo.hpp"
#include "../util/Log.hpp"
#include "../util/SymLookup.hpp"

class GameDataFile;
class PlayerHitPointData;

namespace smoap::hooks {

namespace {

constexpr std::size_t kGameDataHolder_mGameDataFileOffset = 0x20;

using GetPlayerHitPointDataFn = PlayerHitPointData* (*)(const GameDataFile*);
GetPlayerHitPointDataFn s_getPlayerHitPointData = nullptr;

HkTrampoline<void, PlayerHitPointData*> deathHook =
    hk::hook::trampoline([](PlayerHitPointData* self) -> void {
        auto& st = smoap::ap::ApState::instance();
        deathHook.orig(self);
        // Stamp AFTER orig so the timestamp reflects "Mario is now dead".
        st.last_observed_death_ms.store(smoap::ap::ApState::nowMs(),
                                        std::memory_order_relaxed);
        smoap::kaizo::onDeath();
        if (st.synthetic_death_this_frame) return;
        smoap::ap::reportDeath();  // debounced inside reportDeath
    });

}  // namespace

void installDeathHook() {
    SMOAP_LOG_INFO("installing DeathHook -> PlayerHitPointData::kill");
    deathHook.installAtSym<"_ZN18PlayerHitPointData4killEv">();

    const ptr addr = smoap::util::lookupSymbol(
        "_ZNK12GameDataFile21getPlayerHitPointDataEv");
    if (addr == 0) {
        SMOAP_LOG_ERROR("getPlayerHitPointData lookup FAILED — inbound "
                        "DeathLink disabled");
    } else {
        s_getPlayerHitPointData = reinterpret_cast<GetPlayerHitPointDataFn>(addr);
    }
}

PlayerHitPointData* currentHitPointData(void* game_data_holder) {
    if (!game_data_holder || !s_getPlayerHitPointData) return nullptr;
    const auto* file = *reinterpret_cast<const GameDataFile* const*>(
        static_cast<const std::uint8_t*>(game_data_holder) +
        kGameDataHolder_mGameDataFileOffset);
    return file ? s_getPlayerHitPointData(file) : nullptr;
}

void synthKillMario(PlayerHitPointData* hp) {
    // Direct call to the trampoline's stored original. Bypasses our callback,
    // so the only thing the game sees is a normal PlayerHitPointData::kill
    // invocation. Caller is responsible for setting synthetic_death_this_frame
    // (already done by maybeApplyInboundKill) and for non-null hp.
    deathHook.orig(hp);
    smoap::kaizo::onDeath();
}

void killMario(PlayerHitPointData* hp) {
    deathHook.orig(hp);
    smoap::ap::ApState::instance().last_observed_death_ms.store(
        smoap::ap::ApState::nowMs(), std::memory_order_relaxed);
    smoap::kaizo::onDeath();
    smoap::ap::reportDeath();
}

}  // namespace smoap::hooks
