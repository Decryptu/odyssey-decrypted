// Connection-status heartbeat log + optional Odyssey-styled AP-credit HUD.
//
// Renders a compact top-right summary of AP moon credits (current kingdom,
// total outstanding across kingdoms, non-zero per-kingdom breakdown),
// unlocked captures, session checks, and active mode pills using the shared
// OdysseyStyle draw-list primitives so it blends naturally with SMO's native
// HUD rather than default ImGui window chrome.

#include "ApHudOverlay.hpp"

#include <cstdint>
#include <cstdio>

#include "../ap/ApState.hpp"
#include "../game/KingdomUnlock.hpp"
#include "../util/Log.hpp"

#ifdef SMOAP_HAS_DEBUG_RENDERER
#  include "imgui.h"
#  include "OdysseyStyle.hpp"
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
    SMOAP_LOG_INFO("HUD initialized (heartbeat + optional Odyssey AP-credit HUD)");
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
    struct PendingRow {
        int bit;
        const char* name;
        int count;
    };
    PendingRow pending[kKingdomCount];
    int nonzero_kingdoms = 0;
    for (int i = 0; i < kKingdomCount; ++i) {
        const int c = st.ap_moons_kingdom[i].load(std::memory_order_relaxed);
        total_credit += c;
        if (c > 0) {
            const char* kname = smoap::game::kingdomForBit(static_cast<std::uint8_t>(i));
            if (kname && kname[0]) {
                pending[nonzero_kingdoms++] = {i, kname, c};
            }
        }
    }

    const unsigned caps = static_cast<unsigned>(st.captures_unlocked.count());
    const unsigned checks = static_cast<unsigned>(st.locations_checked.size());
    const bool talkatoo = st.talkatoo_mode.load(std::memory_order_relaxed);
    const bool deathlink = st.deathlink_enabled.load(std::memory_order_relaxed);

    const ImVec2 disp = displaySize();
    const float u = uiUnit();
    ImDrawList* dl = ImGui::GetForegroundDrawList();

    // Typography sizes (scaled to 720p base unit).
    const float f_header = 15.5f * u;
    const float f_hero   = 23.0f * u;
    const float f_label  = 13.5f * u;
    const float f_stat   = 15.0f * u;
    const float f_tag    = 12.0f * u;
    const float f_grid   = 13.5f * u;

    const float pad_x = 14.0f * u;
    const float pad_y = 11.0f * u;
    const float gap_y = 7.0f * u;

    // Prepare formatted strings for layout measurement.
    const char* title = (st.local_slot[0] != '\0') ? st.local_slot : "Archipelago";
    char cur_num_s[16];
    char tot_num_s[16];
    char caps_s[32];
    char checks_s[32];
    std::snprintf(cur_num_s, sizeof(cur_num_s), "%d", cur_credit);
    std::snprintf(tot_num_s, sizeof(tot_num_s), "%d", total_credit);
    std::snprintf(caps_s, sizeof(caps_s), "%u", caps);
    std::snprintf(checks_s, sizeof(checks_s), "%u", checks);

    // Compute card width dynamically with a clean minimum so it never feels cramped.
    const float min_card_w = 248.0f * u;
    float content_w = min_card_w - pad_x * 2.0f;

    // Header row width (icon + title + optional mode pills).
    float header_w = 22.0f * u + measureText(f_header, title).x;
    if (talkatoo) header_w += 8.0f * u + measureText(f_tag, "Talkatoo%").x + 18.0f * u;
    if (deathlink) header_w += 6.0f * u + measureText(f_tag, "DeathLink").x + 18.0f * u;
    if (header_w > content_w) content_w = header_w;

    // Hero moon row width.
    const char* hero_label = (cur_name && cur_name[0]) ? cur_name : "AP Moons";
    const float hero_left_w = 26.0f * u + measureText(f_label, hero_label).x
                            + 8.0f * u + measureText(f_hero, cur_num_s).x;
    const float hero_right_w = measureText(f_label, "Total").x
                             + 7.0f * u + measureText(f_hero, tot_num_s).x;
    const float hero_row_w = (cur_name && cur_name[0])
        ? (hero_left_w + 22.0f * u + hero_right_w)
        : (26.0f * u + measureText(f_label, "AP Moons").x + 10.0f * u + measureText(f_hero, tot_num_s).x);
    if (hero_row_w > content_w) content_w = hero_row_w;

    // Pending grid: 2 columns.
    const int grid_rows = (nonzero_kingdoms + 1) / 2;
    const float grid_row_h = 18.0f * u;
    if (grid_rows > 0) {
        const float col_gap = 16.0f * u;
        const float min_grid_w = 2.0f * (108.0f * u) + col_gap;
        if (min_grid_w > content_w) content_w = min_grid_w;
    }

    const float header_h = 22.0f * u;
    const float hero_h   = 28.0f * u;
    const float stats_h  = 19.0f * u;

    float card_h = pad_y + 3.0f * u  // top accent bar + padding
                 + header_h
                 + gap_y + 1.0f + gap_y
                 + hero_h
                 + gap_y
                 + stats_h
                 + pad_y;
    if (grid_rows > 0) {
        card_h += gap_y + 1.0f + gap_y + static_cast<float>(grid_rows) * grid_row_h;
    }

    const float card_w = content_w + pad_x * 2.0f;
    const float margin = 20.0f * u;
    const ImVec2 cmax(disp.x - margin, margin + card_h);
    const ImVec2 cmin(cmax.x - card_w, margin);

    drawCard(dl, cmin, cmax, 10.0f * u, theme::kOdysseyRed);

    const float x0 = cmin.x + pad_x;
    const float x1 = cmax.x - pad_x;
    float y = cmin.y + pad_y + 3.0f * u;

    // --- Row 1: Header (Cappy emblem + slot name + active mode pills) ---
    drawCappyIcon(dl, ImVec2(x0 + 8.0f * u, y + header_h * 0.5f), 8.0f * u, theme::kOdysseyRed);
    drawShadowText(dl, ImVec2(x0 + 22.0f * u, y + (header_h - f_header) * 0.5f),
                   f_header, theme::kTextPrimary, title);

    // Right-aligned mode pills.
    float rx = x1;
    if (deathlink) {
        const float pw = measureText(f_tag, "DeathLink").x + 18.0f * u;
        rx -= pw;
        drawTagPill(dl, ImVec2(rx, y + (header_h - (f_tag + 6.0f * u)) * 0.5f),
                    f_tag, "DeathLink", theme::kOdysseyRedSoft);
        rx -= 6.0f * u;
    }
    if (talkatoo) {
        const float pw = measureText(f_tag, "Talkatoo%").x + 18.0f * u;
        rx -= pw;
        drawTagPill(dl, ImVec2(rx, y + (header_h - (f_tag + 6.0f * u)) * 0.5f),
                    f_tag, "Talkatoo%", theme::kMoonGold);
    }

    y += header_h + gap_y;
    dl->AddLine(ImVec2(x0, y), ImVec2(x1, y), theme::kDivider, 1.0f * u);
    y += 1.0f + gap_y;

    // --- Row 2: Hero Moon Counter ---
    const float hero_cy = y + hero_h * 0.5f;
    drawMoonIcon(dl, ImVec2(x0 + 9.0f * u, hero_cy), 9.5f * u, theme::kMoonGold);

    if (cur_name && cur_name[0]) {
        const float lbl_y = hero_cy - f_label * 0.48f;
        const float num_y = hero_cy - f_hero * 0.52f;
        drawShadowText(dl, ImVec2(x0 + 25.0f * u, lbl_y), f_label, theme::kTextSecondary, cur_name);
        const float cur_num_x = x0 + 25.0f * u + measureText(f_label, cur_name).x + 8.0f * u;
        drawShadowText(dl, ImVec2(cur_num_x, num_y), f_hero,
                       cur_credit > 0 ? theme::kMoonGold : theme::kTextPrimary, cur_num_s);

        // Right side: vertical hairline + Total
        const float tot_num_w = measureText(f_hero, tot_num_s).x;
        const float tot_lbl_w = measureText(f_label, "Total").x;
        const float tot_num_x = x1 - tot_num_w;
        const float tot_lbl_x = tot_num_x - tot_lbl_w - 7.0f * u;
        const float div_x = tot_lbl_x - 10.0f * u;

        dl->AddLine(ImVec2(div_x, y + 3.0f * u), ImVec2(div_x, y + hero_h - 3.0f * u),
                    theme::kDivider, 1.0f * u);
        drawShadowText(dl, ImVec2(tot_lbl_x, lbl_y), f_label, theme::kTextMuted, "Total");
        drawShadowText(dl, ImVec2(tot_num_x, num_y), f_hero,
                       total_credit > 0 ? theme::kMoonGold : theme::kTextPrimary, tot_num_s);
    } else {
        drawShadowText(dl, ImVec2(x0 + 25.0f * u, hero_cy - f_label * 0.48f),
                       f_label, theme::kTextSecondary, "AP Moons");
        const float tot_num_w = measureText(f_hero, tot_num_s).x;
        drawShadowText(dl, ImVec2(x1 - tot_num_w, hero_cy - f_hero * 0.52f),
                       f_hero, total_credit > 0 ? theme::kMoonGold : theme::kTextPrimary, tot_num_s);
    }

    y += hero_h + gap_y;

    // --- Row 3: Captures & Checks ---
    const float stat_cy = y + stats_h * 0.5f;
    // Left: Captures
    dl->AddCircleFilled(ImVec2(x0 + 4.5f * u, stat_cy), 3.2f * u, theme::kLifeCyan, 12);
    drawShadowText(dl, ImVec2(x0 + 13.0f * u, stat_cy - f_label * 0.50f),
                   f_label, theme::kTextMuted, "Captures");
    const float caps_x = x0 + 13.0f * u + measureText(f_label, "Captures").x + 6.0f * u;
    drawShadowText(dl, ImVec2(caps_x, stat_cy - f_stat * 0.52f),
                   f_stat, theme::kLifeCyan, caps_s);

    // Right: Checks
    const float chk_num_w = measureText(f_stat, checks_s).x;
    const float chk_lbl_w = measureText(f_label, "Checks").x;
    const float chk_num_x = x1 - chk_num_w;
    const float chk_lbl_x = chk_num_x - chk_lbl_w - 6.0f * u;
    dl->AddCircleFilled(ImVec2(chk_lbl_x - 8.0f * u, stat_cy), 3.2f * u, theme::kMoonAmber, 12);
    drawShadowText(dl, ImVec2(chk_lbl_x, stat_cy - f_label * 0.50f),
                   f_label, theme::kTextMuted, "Checks");
    drawShadowText(dl, ImVec2(chk_num_x, stat_cy - f_stat * 0.52f),
                   f_stat, theme::kTextPrimary, checks_s);

    y += stats_h;

    // --- Row 4: Per-kingdom pending AP credits (2-column aligned grid) ---
    if (grid_rows > 0) {
        y += gap_y;
        dl->AddLine(ImVec2(x0, y), ImVec2(x1, y), theme::kDivider, 1.0f * u);
        y += 1.0f + gap_y;

        const float col_gap = 16.0f * u;
        const float col_w = (content_w - col_gap) * 0.5f;

        for (int idx = 0; idx < nonzero_kingdoms; ++idx) {
            const int row = idx / 2;
            const int col = idx % 2;
            const float cx0 = x0 + static_cast<float>(col) * (col_w + col_gap);
            const float cx1 = cx0 + col_w;
            const float ry = y + static_cast<float>(row) * grid_row_h;
            const float rcy = ry + grid_row_h * 0.5f;

            const bool is_cur = (static_cast<std::uint8_t>(pending[idx].bit) == cur_bit);
            const ImU32 pip_col = is_cur ? theme::kMoonGold : theme::kMoonAmber;
            const ImU32 name_col = is_cur ? theme::kTextPrimary : theme::kTextSecondary;

            dl->AddCircleFilled(ImVec2(cx0 + 3.5f * u, rcy), 2.6f * u, pip_col, 10);
            drawShadowText(dl, ImVec2(cx0 + 10.5f * u, rcy - f_grid * 0.50f),
                           f_grid, name_col, pending[idx].name);

            char cnt_s[16];
            std::snprintf(cnt_s, sizeof(cnt_s), "%d", pending[idx].count);
            const float cnt_w = measureText(f_grid, cnt_s).x;
            drawShadowText(dl, ImVec2(cx1 - cnt_w, rcy - f_grid * 0.50f),
                           f_grid, theme::kMoonGold, cnt_s);
        }
    }
#endif  // SMOAP_HAS_DEBUG_RENDERER
}

}  // namespace smoap::ui
