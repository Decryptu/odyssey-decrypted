// Hooks for slot options that change a game rule: the moon totals that open
// Dark Side and Darker Side, and the Cappy trap.

#include "hk/hook/Trampoline.h"
#include "hk/types.h"

#include "../ap/ApState.hpp"
#include "../game/Kaizo.hpp"
#include "../util/Log.hpp"

class GameDataHolder;
class PlayerInput;

namespace smoap::hooks {

namespace {

constexpr int kWorldIdDark   = 15;
constexpr int kWorldIdDarker = 16;

// Moons needed to unlock a kingdom. For Dark Side and Darker Side the game
// compares it with the total number of moons given to the Odyssey.
HkTrampoline<int, const GameDataHolder*, bool*, int> findUnlockShineNumHook =
    hk::hook::trampoline([](const GameDataHolder* self, bool* is_total, int world_id) -> int {
        const int vanilla = findUnlockShineNumHook.orig(self, is_total, world_id);
        const auto& st = smoap::ap::ApState::instance();
        int wanted = 0;
        if (world_id == kWorldIdDark) wanted = st.dark_side_moons.load(std::memory_order_relaxed);
        if (world_id == kWorldIdDarker) wanted = st.darker_side_moons.load(std::memory_order_relaxed);
        return wanted > 0 ? wanted : vanilla;
    });

HkTrampoline<bool, const PlayerInput*> isTriggerSpinCapHook =
    hk::hook::trampoline([](const PlayerInput* self) -> bool {
        auto& st = smoap::ap::ApState::instance();
        const auto now = smoap::ap::ApState::nowMs();
        st.last_spin_input_ms = now;
        const bool pressed = isTriggerSpinCapHook.orig(self);
        return pressed && now >= st.cappy_trap_until_ms && smoap::kaizo::allowCapThrow();
    });

}  // namespace

void installSeedRuleHooks() {
    findUnlockShineNumHook.installAtSym<"_ZNK14GameDataHolder18findUnlockShineNumEPbi">();
    isTriggerSpinCapHook.installAtSym<"_ZNK11PlayerInput16isTriggerSpinCapEv">();
}

}  // namespace smoap::hooks
