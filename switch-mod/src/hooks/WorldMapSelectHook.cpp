// M7 Path A — fork-cinematic kingdom-order gate.
//
// See production switch-mod's WorldMapSelectHook.cpp for the full design
// narrative. This port keeps logic identical and swaps HOOK_DEFINE_TRAMPOLINE
// → HkTrampoline + installAtSym.

#include "hk/hook/Trampoline.h"
#include "hk/types.h"

#include <cstdint>
#include <cstring>

#include "../ap/ApFrameBridge.hpp"
#include "../ap/ApState.hpp"
#include "../game/KingdomOrderGate.hpp"
#include "../game/KingdomUnlock.hpp"
#include "../game/SeedEffects.hpp"
#include "../util/Log.hpp"

namespace smoap::hooks {

namespace {

struct GameDataHolderWriter { void* mData; };

constexpr bool kGateEnabled = true;

int substituteSlotWorldId(const char* origin, int index, int orig_world_id) {
    if (!kGateEnabled) return orig_world_id;
    const char* kingdom = smoap::game::kingdomShortFromWorldId(orig_world_id);
    if (!kingdom) return orig_world_id;
    auto decision = smoap::game::evaluateOrderGateForKingdom(kingdom);
    // A missing pass keeps its real map slot, so the player sees which kingdom
    // is next. The flight itself is turned back below.
    if (!decision.blocked || decision.missing_pass) return orig_world_id;
    const int prereq_id = smoap::game::worldIdFromKingdomShort(
        decision.required_kingdom_short);
    if (prereq_id < 0) {
        SMOAP_LOG_WARN("[wmap.%s] gate misconfigured: prereq='%s' not in "
                       "kKingdoms; passing original worldId=%d through",
                       origin,
                       decision.required_kingdom_short ?
                           decision.required_kingdom_short : "(null)",
                       orig_world_id);
        return orig_world_id;
    }
    static const char* s_last_origin   = nullptr;
    static int         s_last_index    = -1;
    static int         s_last_orig_id  = -1;
    const bool changed =
        s_last_origin  != origin  ||
        s_last_index   != index   ||
        s_last_orig_id != orig_world_id;
    if (changed) {
        SMOAP_LOG_INFO("[wmap.%s] SUB slot=%d origId=%d (%s) -> prereqId=%d (%s)",
                       origin, index, orig_world_id, kingdom,
                       prereq_id, decision.required_kingdom_short);
        s_last_origin = origin;
        s_last_index = index;
        s_last_orig_id = orig_world_id;
    }
    return prereq_id;
}

void markVisitedFromStage(const char* origin, const char* stage) {
    if (!stage) return;
    const char* kingdom = smoap::game::kingdomShortFromHomeStage(stage);
    if (!kingdom) return;
    const std::uint8_t bit = smoap::game::kingdomBitFor(kingdom);
    if (bit >= 17) return;
    auto& st = smoap::ap::ApState::instance();
    const bool was_visited = st.isKingdomBitVisited(static_cast<int>(bit));
    if (!was_visited) {
        SMOAP_LOG_INFO("[wmap.%s] visited[%s] = true (stage='%s')",
                       origin, kingdom, stage);
    }
    st.markKingdomBitVisited(static_cast<int>(bit));
}

HkTrampoline<int, const void*, int> calcNextLockedLayoutHook =
    hk::hook::trampoline([](const void* p, int index) -> int {
        return substituteSlotWorldId("menu.NextLocked.Layout", index,
                                     calcNextLockedLayoutHook.orig(p, index));
    });

HkTrampoline<int, const void*, int> calcNextLockedSceneHook =
    hk::hook::trampoline([](const void* p, int index) -> int {
        return substituteSlotWorldId("menu.NextLocked.Scene", index,
                                     calcNextLockedSceneHook.orig(p, index));
    });

// How many "next kingdom" slots the map offers: 2 at the post-Sand and
// post-Metro forks, otherwise 1. While a fork is gated, substitution maps both
// slots to the prerequisite kingdom, so report a single slot instead of
// listing it twice. The map's only caller reads the count first and then
// queries slot ids 0..count-1.
HkTrampoline<int, const void*> calcNextLockedNumSceneHook =
    hk::hook::trampoline([](const void* scene) -> int {
        const int count = calcNextLockedNumSceneHook.orig(scene);
        if (count != 2) return count;
        const int first = substituteSlotWorldId(
            "menu.NextLockedNum", 0, calcNextLockedSceneHook.orig(scene, 0));
        const int second = substituteSlotWorldId(
            "menu.NextLockedNum", 1, calcNextLockedSceneHook.orig(scene, 1));
        return first == second ? 1 : count;
    });

HkTrampoline<bool, GameDataHolderWriter, const char*> tryChangeDemoWarpHook =
    hk::hook::trampoline([](GameDataHolderWriter writer, const char* stage) -> bool {
        const char* final_stage = stage;
        const char* kingdom = stage ? smoap::game::kingdomShortFromHomeStage(stage)
                                     : nullptr;
        if (kGateEnabled && kingdom) {
            const auto decision = smoap::game::evaluateOrderGateForKingdom(kingdom);
            if (decision.blocked && decision.required_stage) {
                SMOAP_LOG_WARN("[wmap.tryChange.Demo] BACKSTOP substituting "
                               "stage='%s' -> '%s'",
                               stage, decision.required_stage);
                final_stage = decision.required_stage;
                if (decision.missing_pass) smoap::game::notifyMissingPass(kingdom);
            }
        }
        markVisitedFromStage("tryChange.Demo", final_stage);
        // Snapshot the kingdom being LEFT before the warp commits — the
        // current worldId only flips once the destination scene loads, but
        // reading it pre-orig keeps this independent of when that happens.
        const char* departing = smoap::game::currentKingdomShort();
        const bool ok = tryChangeDemoWarpHook.orig(writer, final_stage);
        // `kingdom_exit` wire message for the bridge's sweep_kingdom_on_exit
        // option. Only when the warp actually committed and the destination
        // resolves to a DIFFERENT kingdom (or none at all — unknown stages
        // are still treated as leaving). Painting / warp-hole transitions go
        // through tryChangeWarpHoleHook and never emit.
        if (ok && departing) {
            const char* dest_kingdom = final_stage ?
                smoap::game::kingdomShortFromHomeStage(final_stage) : nullptr;
            if (!dest_kingdom || std::strcmp(dest_kingdom, departing) != 0) {
                SMOAP_LOG_INFO("[wmap.tryChange.Demo] kingdom_exit %s -> '%s'",
                               departing, final_stage ? final_stage : "(null)");
                smoap::ap::reportKingdomExit(departing, final_stage);
            }
        }
        return ok;
    });

HkTrampoline<bool, GameDataHolderWriter, const char*> tryChangeWarpHoleHook =
    hk::hook::trampoline([](GameDataHolderWriter writer, const char* stage) -> bool {
        markVisitedFromStage("tryChange.Hole", stage);
        return tryChangeWarpHoleHook.orig(writer, stage);
    });

}  // namespace

void installWorldMapSelectHook() {
    // SMO 1.4.0 dead-stripped the unused LayoutActor* overload of
    // calcNextLockedWorldIdForWorldMap; only the Scene* overload exists.
    SMOAP_LOG_INFO("installing M7 Path A Layer 1 (calcNextLocked, Scene* overload)");
    calcNextLockedSceneHook.installAtSym<
        "_ZN16GameDataFunction32calcNextLockedWorldIdForWorldMapEPKN2al5SceneEi">();
    calcNextLockedNumSceneHook.installAtSym<
        "_ZN16GameDataFunction33calcNextLockedWorldNumForWorldMapEPKN2al5SceneE">();

    SMOAP_LOG_INFO("installing M7 Path A Layer 2 (DemoWorldWarp backstop + visited)");
    tryChangeDemoWarpHook.installAtSym<
        "_ZN16GameDataFunction35tryChangeNextStageWithDemoWorldWarpE20GameDataHolderWriterPKc">();

    SMOAP_LOG_INFO("installing M7 Path A WorldWarpHole (visited-only, no gate)");
    tryChangeWarpHoleHook.installAtSym<
        "_ZN16GameDataFunction35tryChangeNextStageWithWorldWarpHoleE20GameDataHolderWriterPKc">();
}

}  // namespace smoap::hooks
