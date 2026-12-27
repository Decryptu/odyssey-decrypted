// On-Switch Odyssey-styled connection status & log overlay, plus shared
// ImGui NVN frame driver for ApHudOverlay and KaizoOverlay.
//
// Init flow (matches Kgamer's pattern):
//   1. hkMain calls `ImGuiBackendNvn::instance()->installHooks(false)` —
//      this asks the Nvn addon's bootstrap trampoline to NOT auto-init
//      ImGui when NVN comes up. We'll do it lazily.
//   2. initDebugConsole() / first draw: creates a 2 MiB sead::ExpHeap,
//      wires allocator, calls tryInitialize, loads Roboto Medium at 28px
//      with linear filtering, and applies the Odyssey palette.
//   3. Subsequent draws: NewFrame -> render active overlays via ImDrawList
//      -> Render -> backend draws into the current NVN command buffer.
//
// Visibility rule for the connection overlay: hidden until 5s after boot
// AND TCP has been down for >5s. Hides instantly on TCP-up. See header.

#include "ApDebugConsole.hpp"
#include "ApHudOverlay.hpp"
#include "KaizoOverlay.hpp"

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "../ap/ApDiscovery.hpp"
#include "../ap/ApState.hpp"
#include "../util/Log.hpp"

#ifdef SMOAP_HAS_DEBUG_RENDERER
#  include "imgui.h"
#  include "hk/gfx/ImGuiBackendNvn.h"
#  include <sead/heap/seadExpHeap.h>
#  include "al/Library/Memory/HeapUtil.h"
#  include "al/Library/System/GameSystemInfo.h"  // al::DrawSystemInfo definition
#  include "game/System/Application.h"
#  include "agl/common/aglDrawContext.h"
#  include "EmbeddedFontRobotoMedium.hpp"
#  include "OdysseyStyle.hpp"
#endif

namespace smoap::ui {

namespace {

// Boot-time + connect-time grace windows (ms).
constexpr std::int64_t kBootGraceMs       = 5000;
constexpr std::int64_t kDisconnectGraceMs = 5000;

// State inputs. Written from any thread; read on the frame thread.
std::atomic<bool>         s_tcp_connected{false};
std::atomic<std::int64_t> s_last_connect_ms{0};
std::atomic<std::int64_t> s_boot_ms{0};

#ifdef SMOAP_HAS_DEBUG_RENDERER
sead::Heap* s_imgui_heap = nullptr;
bool        s_setup_done = false;
bool        s_setup_failed = false;
#endif

bool overlayShouldShow() {
    const std::int64_t boot_ms = s_boot_ms.load(std::memory_order_relaxed);
    if (boot_ms == 0) return false;
    const std::int64_t now = ap::ApState::nowMs();
    const std::int64_t since_boot = now - boot_ms;
    if (since_boot < kBootGraceMs) return false;
    if (s_tcp_connected.load(std::memory_order_acquire)) return false;
    const std::int64_t last_conn = s_last_connect_ms.load(std::memory_order_relaxed);
    const std::int64_t since_disconnect =
        (last_conn == 0) ? since_boot : (now - last_conn);
    return since_disconnect > kDisconnectGraceMs;
}

#ifdef SMOAP_HAS_DEBUG_RENDERER

void formatIp(char* out, std::size_t cap, std::uint32_t ip_ho) {
    std::snprintf(out, cap, "%u.%u.%u.%u",
                  (ip_ho >> 24) & 0xFF, (ip_ho >> 16) & 0xFF,
                  (ip_ho >> 8)  & 0xFF, (ip_ho >> 0)  & 0xFF);
}

ImU32 logLineColor(const char* begin, const char* end) {
    const std::size_t len = static_cast<std::size_t>(end - begin);
    auto hasTag = [&](const char* tag) -> bool {
        const std::size_t tlen = std::strlen(tag);
        if (len < tlen) return false;
        for (std::size_t i = 0; i + tlen <= len && i < 24; ++i) {
            if (std::memcmp(begin + i, tag, tlen) == 0) return true;
        }
        return false;
    };
    if (hasTag("[ERR") || hasTag("ERROR")) return theme::kOdysseyRedSoft;
    if (hasTag("[WRN") || hasTag("[WARN") || hasTag("WARN")) return theme::kMoonAmber;
    if (hasTag("[DBG") || hasTag("DEBUG")) return theme::kTextMuted;
    return theme::kTextSecondary;
}

// Kgamer-style lazy setup. Called from initDebugConsole / first draw.
// Allocates 2 MiB ExpHeap + wires allocator + tryInitialize + Roboto Medium.
bool ensureSetup() {
    if (s_setup_done) return true;
    if (s_setup_failed) return false;

    s_imgui_heap = sead::ExpHeap::create(
        2 * 1024 * 1024, "ApImGuiHeap", al::getStationedHeap(),
        8, sead::Heap::cHeapDirection_Forward, false);
    if (!s_imgui_heap) {
        SMOAP_LOG_ERROR("[overlay] sead::ExpHeap::create failed; overlay disabled");
        s_setup_failed = true;
        return false;
    }

    auto* backend = hk::gfx::ImGuiBackendNvn::instance();
    backend->setAllocator({
        [](::size sz, ::size align) -> void* {
            return s_imgui_heap->tryAlloc(sz, align);
        },
        [](void* p) -> void {
            if (s_imgui_heap) s_imgui_heap->free(p);
        },
    });
    if (!backend->tryInitialize()) {
        SMOAP_LOG_ERROR("[overlay] ImGuiBackendNvn::tryInitialize failed; overlay disabled");
        s_setup_failed = true;
        return false;
    }

    // Rasterize Roboto Medium at 28px with 2x2 oversampling and linear NVN
    // filtering so both small HUD labels and large Kaizo title cards stay
    // smooth and medium-bold like SMO's native UI typography.
    auto& io = ImGui::GetIO();
    io.Fonts->Clear();
    ImFontConfig cfg;
    cfg.FontDataOwnedByAtlas = false;  // backing array is our static const
    cfg.OversampleH = 2;
    cfg.OversampleV = 2;
    cfg.PixelSnapH  = false;
    ImFont* font = io.Fonts->AddFontFromMemoryTTF(
        const_cast<unsigned char*>(kRobotoMediumTtfData),
        static_cast<int>(kRobotoMediumTtfSize),
        28.0f, &cfg);
    if (!font) {
        SMOAP_LOG_WARN("[overlay] AddFontFromMemoryTTF returned null; falling back to default");
        io.Fonts->AddFontDefault();
    }
    backend->initTexture(true);  // linear filtering for crisp scaling
    applyImGuiFallbackTheme();
    s_setup_done = true;
    SMOAP_LOG_INFO("[overlay] ImGui NVN backend ready (Roboto Medium 28px, linear)");
    return true;
}

void renderOverlayWindow() {
    ap::DiscoveryReport rep{};
    ap::snapshotDiscoveryReport(rep);

    char seed_s[24] = "?";
    if (rep.self_ip != 0) formatIp(seed_s, sizeof(seed_s), rep.self_ip);

    const bool tcp_up = s_tcp_connected.load(std::memory_order_acquire);
    const std::int64_t now = ap::ApState::nowMs();
    const std::int64_t since_boot = now - s_boot_ms.load(std::memory_order_relaxed);

    const ImVec2 disp = displaySize();
    const float u = uiUnit();
    ImDrawList* dl = ImGui::GetForegroundDrawList();

    const float margin = 22.0f * u;
    const float card_w = (540.0f * u) < (disp.x - margin * 2.0f)
                       ? (540.0f * u) : (disp.x - margin * 2.0f);
    const float card_h = (324.0f * u) < (disp.y - margin * 2.0f)
                       ? (324.0f * u) : (disp.y - margin * 2.0f);
    const ImVec2 cmin(margin, margin);
    const ImVec2 cmax(margin + card_w, margin + card_h);

    drawCard(dl, cmin, cmax, 11.0f * u,
             tcp_up ? theme::kOkGreen : theme::kOdysseyRed);

    const float pad_x = 16.0f * u;
    const float pad_y = 12.0f * u;
    const float x0 = cmin.x + pad_x;
    const float x1 = cmax.x - pad_x;
    float y = cmin.y + pad_y + 3.0f * u;

    const float f_title  = 18.0f * u;
    const float f_status = 12.5f * u;
    const float f_label  = 12.5f * u;
    const float f_val    = 14.0f * u;
    const float f_log    = 12.5f * u;

    // --- Header bar: Cappy emblem + Title + Status pill + Uptime ---
    const float header_h = 24.0f * u;
    const float hcy = y + header_h * 0.5f;
    drawCappyIcon(dl, ImVec2(x0 + 9.0f * u, hcy), 9.0f * u, theme::kOdysseyRed);
    drawShadowText(dl, ImVec2(x0 + 25.0f * u, hcy - f_title * 0.52f),
                   f_title, theme::kTextPrimary, "Odyssey Decrypted");

    const float pulse = 0.5f + 0.5f * std::sin(static_cast<float>(ImGui::GetFrameCount()) * 0.09f);
    const ImU32 status_col = tcp_up ? theme::kOkGreen : theme::kMoonAmber;
    const char* status_txt = tcp_up ? "Connected" : "Searching for client";

    char uptime_s[24];
    std::snprintf(uptime_s, sizeof(uptime_s), "%llds",
                  static_cast<long long>(since_boot / 1000));
    const float up_w = measureText(f_label, uptime_s).x;
    drawShadowText(dl, ImVec2(x1 - up_w, hcy - f_label * 0.50f),
                   f_label, theme::kTextMuted, uptime_s);

    const float pill_w = measureText(f_status, status_txt).x + 18.0f * u;
    const float pill_x = x1 - up_w - 10.0f * u - pill_w;
    drawTagPill(dl, ImVec2(pill_x, hcy - (f_status + 6.0f * u) * 0.5f),
                f_status, status_txt, status_col);
    drawStatusDot(dl, ImVec2(pill_x - 10.0f * u, hcy), 3.6f * u, status_col, pulse);

    y += header_h + 9.0f * u;
    dl->AddLine(ImVec2(x0, y), ImVec2(x1, y), theme::kDivider, 1.0f * u);
    y += 9.0f * u;

    // --- Info strip: Client target + Discovery stats ---
    char bridge_s[96];
    if (rep.last_bridge_port != 0) {
        std::snprintf(bridge_s, sizeof(bridge_s), "%s:%u  (last seen %llds)",
                      rep.last_bridge_host, rep.last_bridge_port,
                      static_cast<long long>(rep.last_success_ms / 1000));
    } else {
        std::snprintf(bridge_s, sizeof(bridge_s),
                      "Waiting for Odyssey Decrypted Client on LAN...");
    }

    drawShadowText(dl, ImVec2(x0, y), f_label, theme::kTextMuted, "CLIENT");
    const float val_x = x0 + 62.0f * u;
    drawShadowText(dl, ImVec2(val_x, y - 0.5f * u), f_val,
                   rep.last_bridge_port != 0 ? theme::kTextPrimary : theme::kMoonGold,
                   bridge_s);
    y += 20.0f * u;

    char net_s[128];
    std::snprintf(net_s, sizeof(net_s),
                  "Seed %s   |   Probed %u   |   Replies %u   |   Loopback %s",
                  seed_s,
                  static_cast<unsigned>(rep.probed_count),
                  static_cast<unsigned>(rep.replies),
                  rep.loopback_used ? "yes" : "no");
    drawShadowText(dl, ImVec2(x0, y), f_label, theme::kTextMuted, "LAN");
    drawShadowText(dl, ImVec2(val_x, y - 0.5f * u), f_label, theme::kTextSecondary, net_s);
    y += 22.0f * u;

    // --- Recessed log viewport (tail lines, color-coded, clipped) ---
    drawShadowText(dl, ImVec2(x0, y), 11.5f * u, theme::kTextMuted, "RECENT LOG");
    y += 15.0f * u;

    const ImVec2 log_min(x0, y);
    const ImVec2 log_max(x1, cmax.y - pad_y);
    const float log_r = 7.0f * u;
    dl->AddRectFilled(log_min, log_max, theme::kSurfaceDeep, log_r);
    dl->AddRect(log_min, log_max, theme::kBorder, log_r, 0, 1.0f * u);

    // 16 KiB scratch lives at file scope to keep frame-thread stack small.
    static char s_log_buf[16 * 1024];
    std::size_t log_len = 0;
    util::snapshotRecentLogs(s_log_buf, sizeof(s_log_buf) - 1, &log_len);
    s_log_buf[log_len] = '\0';

    // Split into line spans and render only the bottom-most lines that fit.
    struct LineSpan { const char* b; const char* e; };
    static LineSpan s_lines[256];
    int line_count = 0;
    const char* p = s_log_buf;
    const char* end = s_log_buf + log_len;
    while (p < end && line_count < 256) {
        const char* nl = static_cast<const char*>(std::memchr(p, '\n', static_cast<std::size_t>(end - p)));
        const char* le = nl ? nl : end;
        if (le > p && *(le - 1) == '\r') --le;
        if (le > p) s_lines[line_count++] = {p, le};
        p = nl ? (nl + 1) : end;
    }

    const float log_pad_x = 10.0f * u;
    const float log_pad_y = 7.0f * u;
    const float line_h = 15.5f * u;
    const float avail_h = (log_max.y - log_min.y) - log_pad_y * 2.0f;
    const int max_vis = avail_h > line_h ? static_cast<int>(avail_h / line_h) : 1;
    const int first = line_count > max_vis ? (line_count - max_vis) : 0;

    dl->PushClipRect(ImVec2(log_min.x + 2.0f * u, log_min.y + 2.0f * u),
                     ImVec2(log_max.x - 2.0f * u, log_max.y - 2.0f * u), true);
    float ly = log_min.y + log_pad_y;
    for (int i = first; i < line_count; ++i) {
        const ImU32 lcol = logLineColor(s_lines[i].b, s_lines[i].e);
        drawShadowText(dl, ImVec2(log_min.x + log_pad_x, ly),
                       f_log, lcol, s_lines[i].b, s_lines[i].e);
        ly += line_h;
    }
    dl->PopClipRect();
}

#endif  // SMOAP_HAS_DEBUG_RENDERER

}  // namespace

void notifyConnectChange(bool connected_now) {
    const bool was = s_tcp_connected.exchange(connected_now, std::memory_order_acq_rel);
    if (connected_now != was) {
        s_last_connect_ms.store(ap::ApState::nowMs(), std::memory_order_relaxed);
        SMOAP_LOG_INFO("[overlay] TCP %s -> %s",
                       was ? "up" : "down",
                       connected_now ? "up" : "down");
    }
}

void initDebugConsole() {
    s_boot_ms.store(ap::ApState::nowMs(), std::memory_order_release);
#ifdef SMOAP_HAS_DEBUG_RENDERER
    // Kgamer-pattern: do the ImGui setup HERE (called from gameSystemInit
    // pre-orig in main.cpp), BEFORE SMO does its NVN init. That way the
    // addon's nvnDeviceInitialize override (which fires later inside
    // SMO's NVN bring-up via our installHooks-installed bootstrap hook)
    // hands the device to an ALREADY-initialized ImGui backend instead
    // of one waiting to be set up.
    if (!ensureSetup()) {
        SMOAP_LOG_WARN("[overlay] initDebugConsole: ensureSetup failed");
    }
#else
    SMOAP_LOG_INFO("[overlay] built without SMOAP_HAS_DEBUG_RENDERER — debug overlay disabled");
#endif
}

void drawDebugConsole() {
#ifdef SMOAP_HAS_DEBUG_RENDERER
    const bool show_debug = overlayShouldShow();
    const bool show_hud = shouldDrawHudOverlay();
    smoap::kaizo::Frame kaizo;
    const bool show_kaizo = smoap::kaizo::currentFrame(kaizo);
    if (!show_debug && !show_hud && !show_kaizo) return;

    auto* backend = hk::gfx::ImGuiBackendNvn::instance();
    // Lazy-setup on first eligible draw, once NVN has come up. If NVN
    // hasn't bootstrapped yet, the addon won't have a device wired and
    // tryInitialize will return false — keep retrying each frame until
    // it succeeds. (s_setup_failed gates this if we want to give up.)
    if (!ensureSetup()) return;

    // Need the current frame's NVN command buffer.
    auto* app = Application::instance();
    if (!app || !app->mDrawSystemInfo) return;
    auto* drawContext = app->mDrawSystemInfo->drawContext;
    if (!drawContext) return;

    ImGui::NewFrame();
    if (show_kaizo) renderKaizoOverlay(kaizo);
    if (show_debug) renderOverlayWindow();
    if (show_hud)   renderHudOverlayWindow();
    ImGui::Render();
    // Inline the NVN cmd-buffer pointer — it's a detail::Ptr<void>
    // wrapper, not a raw pointer, so we can't `auto*` it locally
    // without an explicit cast. Pass it through verbatim, matching
    // Kgamer77/SMOO-Plus-Hakkun:src/main.cpp.
    backend->draw(ImGui::GetDrawData(),
                  drawContext->getCommandBuffer()->ToData()->pNvnCommandBuffer);
#endif
}

}  // namespace smoap::ui
