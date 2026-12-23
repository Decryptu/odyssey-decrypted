// Hook on GameDataFile::initializeData(). Clears session dedupe state and
// requests a fresh HELLO replay from the bridge. Debounces a burst of
// initializeData calls that SMO emits for a single save-load event.

#include "hk/hook/Trampoline.h"
#include "hk/ro/RoUtil.h"
#include "hk/types.h"

#include <atomic>
#include <cstdint>

#include "../ap/ApClient.hpp"
#include "../ap/ApState.hpp"
#include "../game/Kaizo.hpp"
#include "../ui/CappyMessenger.hpp"
#include "../util/Log.hpp"

class GameDataFile;

namespace smoap::hooks {

namespace {

std::atomic<std::uint64_t> g_fire_counter{0};
std::atomic<std::int64_t>  g_last_fire_ms{0};
std::atomic<std::int64_t>  g_last_side_effect_ms{0};
constexpr std::int64_t kSaveLoadDebounceMs = 500;

HkTrampoline<void, GameDataFile*> saveLoadHook =
    hk::hook::trampoline([](GameDataFile* self) -> void {
        const std::uint64_t fire_n =
            g_fire_counter.fetch_add(1, std::memory_order_relaxed) + 1;
        const std::int64_t now_ms = smoap::ap::ApState::nowMs();
        const std::int64_t prev_ms =
            g_last_fire_ms.exchange(now_ms, std::memory_order_relaxed);
        const std::int64_t delta_ms = prev_ms ? (now_ms - prev_ms) : -1;

        SMOAP_LOG_INFO("[saveload-diag] fire#%llu dt=%lldms self=%p",
                       static_cast<unsigned long long>(fire_n),
                       static_cast<long long>(delta_ms),
                       self);

        auto& st = smoap::ap::ApState::instance();
        st.save_load_passthrough.store(true, std::memory_order_release);
        saveLoadHook.orig(self);

        const std::int64_t prev_side_effect =
            g_last_side_effect_ms.load(std::memory_order_relaxed);
        if (prev_side_effect != 0 && (now_ms - prev_side_effect) < kSaveLoadDebounceMs) {
            SMOAP_LOG_INFO("[saveload-diag] fire#%llu debounced "
                           "(last side-effect %lldms ago, window=%lldms)",
                           static_cast<unsigned long long>(fire_n),
                           static_cast<long long>(now_ms - prev_side_effect),
                           static_cast<long long>(kSaveLoadDebounceMs));
            st.save_load_passthrough.store(false, std::memory_order_release);
            return;
        }
        g_last_side_effect_ms.store(now_ms, std::memory_order_relaxed);

        SMOAP_LOG_INFO("SaveLoadHook: clearing session state + requesting re-HELLO");
        st.locations_checked.reset();
        st.visited_kingdoms.store(0, std::memory_order_relaxed);
        st.captures_unlocked.reset();
        st.goal_sent = false;
        st.goal_pending_generation.store(0, std::memory_order_relaxed);
        st.save_generation.fetch_add(1, std::memory_order_release);
        smoap::kaizo::onSaveLoad();
        st.death_pending_send.store(false, std::memory_order_release);
        st.inbound_kill_pending.store(false, std::memory_order_release);
        st.coin_baseline_stale.store(true, std::memory_order_release);
        st.snapshot_sent.store(false, std::memory_order_release);
        smoap::ui::CappyMessenger::instance().clearDispatchLatch();
        st.drop_pending_captures.store(true, std::memory_order_release);
        // The keeper belongs to the scene being replaced.
        st.pending_kill_keeper.store(nullptr, std::memory_order_release);
        st.save_was_loaded.store(true, std::memory_order_release);
        smoap::ap::ApClient::instance().requestRehello();

        smoap::ap::ApClient::instance().deferSaveLoadStatusBubble();
        st.save_load_passthrough.store(false, std::memory_order_release);
    });

}  // namespace

void installSaveLoadHook() {
    SMOAP_LOG_INFO("installing SaveLoadHook -> GameDataFile::initializeData");
    saveLoadHook.installAtSym<"_ZN12GameDataFile14initializeDataEv">();
}

}  // namespace smoap::hooks
