// Connection-status heartbeat log + optional ImGui AP-credit HUD overlay.
//
// Renders a compact top-right summary of AP moon credits (current kingdom,
// total outstanding across kingdoms, non-zero per-kingdom breakdown),
// unlocked captures, session checks, and active mode flags. Shares the
// LibHakkun ImGui NVN backend initialized by ApDebugConsole so both
// overlays draw in a single NewFrame/Render pass without extra heap
// allocations.

#include "ApHudOverlay.hpp"

#include <cstdint>
#include <cstdio>

#include "../ap/ApState.hpp"
#include "../game/KingdomUnlock.hpp"
#include "../util/Log.hpp"

#ifdef SMOAP_HAS_DEBUG_RENDERER
#  include "imgui.h"
#endif

namespace smoap::ui {

namespace {

const char* connStateName(smoap::ap::ConnState s) {
    using S = smoap::ap::ConnState;
    switch (s) {
        case S::Disconnected: return "DISC";
        case S::Connecting:   return "CONN";
        case S::Hello:        return "HELO";
        case S::Ready:        return "RDY ";
    }
    return "????";
}

constexpr std::uint32_t kHeartbeatInterval = 60;  // frames
constexpr int kKingdomCount = 17;

}  // namespace

void initHud() {
#ifdef SMOAP_HAS_DEBUG_RENDERER
    SMOAP_LOG_INFO("HUD initialized (heartbeat + optional ImGui credit overlay)");
#else
    SMOAP_LOG_INFO("HUD initialized (heartbeat mode; built without ImGui renderer)");
#endif
}

void drawHudFrame() {
    auto& st = smoap::ap::ApState::instance();

    static std::uint32_t s_frame = 0;
    if ((++s_frame % kHeartbeatInterval) == 0) {
        // DEBUG-level so it stays in svcOutputDebugString + smo_ap.txt
        // (local-only diagnostic) but does NOT cross the wire to the PC
        // client's Odyssey-tab log.
        SMOAP_LOG_DEBUG("AP heartbeat: conn=%s checked=%u captures=%u hud=%d",
                        connStateName(st.conn.load()),
                        static_cast<unsigned>(st.locations_checked.size()),
                        static_cast<unsigned>(st.captures_unlocked.count()),
                        st.hud_overlay_enabled.load(std::memory_order_relaxed) ? 1 : 0);
    }
}

bool shouldDrawHudOverlay() {
#ifdef SMOAP_HAS_DEBUG_RENDERER
    auto& st = smoap::ap::ApState::instance();
    return st.hud_overlay_enabled.load(std::memory_order_relaxed)
        && st.bridge_connected.load(std::memory_order_relaxed);
#else
    return false;
#endif
}

void renderHudOverlayWindow() {
#ifdef SMOAP_HAS_DEBUG_RENDERER
    auto& st = smoap::ap::ApState::instance();

    const std::uint8_t cur_bit = smoap::game::currentKingdomBit();
    const char* cur_name = (cur_bit < kKingdomCount)
        ? smoap::game::kingdomForBit(cur_bit)
        : nullptr;
    const int cur_credit = (cur_bit < kKingdomCount)
        ? st.ap_moons_kingdom[cur_bit].load(std::memory_order_relaxed)
        : 0;

    int total_credit = 0;
    int credits[kKingdomCount] = {};
    int nonzero_kingdoms = 0;
    for (int i = 0; i < kKingdomCount; ++i) {
        const int c = st.ap_moons_kingdom[i].load(std::memory_order_relaxed);
        credits[i] = c;
        total_credit += c;
        if (c > 0) ++nonzero_kingdoms;
    }

    const unsigned caps = static_cast<unsigned>(st.captures_unlocked.count());
    const unsigned checks = static_cast<unsigned>(st.locations_checked.size());
    const bool talkatoo = st.talkatoo_mode.load(std::memory_order_relaxed);
    const bool deathlink = st.deathlink_enabled.load(std::memory_order_relaxed);

    const auto& io = ImGui::GetIO();
    const float display_w = (io.DisplaySize.x > 100.0f) ? io.DisplaySize.x : 1280.0f;
    ImGui::SetNextWindowPos(ImVec2(display_w - 16.0f, 16.0f),
                            ImGuiCond_Always, ImVec2(1.0f, 0.0f));
    ImGui::SetNextWindowBgAlpha(0.72f);

    constexpr int kFlags = ImGuiWindowFlags_NoDecoration
                         | ImGuiWindowFlags_AlwaysAutoResize
                         | ImGuiWindowFlags_NoMove
                         | ImGuiWindowFlags_NoFocusOnAppearing
                         | ImGuiWindowFlags_NoNav
                         | ImGuiWindowFlags_NoInputs
                         | ImGuiWindowFlags_NoSavedSettings;
    if (!ImGui::Begin("##ap_credit_hud", nullptr, kFlags)) {
        ImGui::End();
        return;
    }

    if (st.local_slot[0] != '\0') {
        ImGui::Text("AP Credit (%s)", st.local_slot);
    } else {
        ImGui::TextUnformatted("AP Credit");
    }
    ImGui::Separator();

    if (cur_name && cur_name[0] != '\0') {
        ImGui::Text("%s: %d   |   Total: %d", cur_name, cur_credit, total_credit);
    } else {
        ImGui::Text("Total AP Moons: %d", total_credit);
    }

    ImGui::Text("Captures: %u   Checks: %u", caps, checks);

    if (talkatoo || deathlink) {
        if (talkatoo && deathlink) {
            ImGui::TextUnformatted("[Talkatoo%] [DeathLink]");
        } else if (talkatoo) {
            ImGui::TextUnformatted("[Talkatoo%]");
        } else {
            ImGui::TextUnformatted("[DeathLink]");
        }
    }

    if (nonzero_kingdoms > 0) {
        ImGui::Separator();
        // Compact 2-per-row breakdown of kingdoms with pending AP credits.
        char row[128];
        int col = 0;
        std::size_t pos = 0;
        for (int i = 0; i < kKingdomCount; ++i) {
            if (credits[i] <= 0) continue;
            const char* kname = smoap::game::kingdomForBit(static_cast<std::uint8_t>(i));
            if (!kname || !kname[0]) continue;
            const int n = std::snprintf(
                row + pos, sizeof(row) - pos,
                (col == 0) ? "%s: %d" : "   %s: %d",
                kname, credits[i]);
            if (n > 0) {
                const std::size_t added = static_cast<std::size_t>(n);
                pos = (pos + added < sizeof(row)) ? (pos + added) : (sizeof(row) - 1);
            }
            ++col;
            if (col == 2) {
                ImGui::TextUnformatted(row);
                col = 0;
                pos = 0;
            }
        }
        if (col > 0) {
            ImGui::TextUnformatted(row);
        }
    }

    ImGui::End();
#endif  // SMOAP_HAS_DEBUG_RENDERER
}

}  // namespace smoap::ui
