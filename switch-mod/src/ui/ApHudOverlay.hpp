// Connection-status heartbeat log and optional ImGui AP-credit HUD overlay.
//
// In-game item notifications are owned by CappyMessenger. When the player
// opts into the dedicated HUD overlay (via SMOClient config or `/hud on`),
// `renderHudOverlayWindow()` renders a compact corner summary alongside
// Cappy speech bubbles and the vanilla moon counter, sharing the single
// ImGui NVN frame pass driven by ApDebugConsole.

#pragma once

namespace smoap::ui {

// Called once after GameSystemInit completes.
void initHud();

// Called from the drawMain trampoline once per frame (after applyOnFrame).
// Logs an AP-connection heartbeat to lm.log every ~1s.
void drawHudFrame();

// True when the optional ImGui AP-credit HUD overlay should be rendered
// this frame (enabled via hello_ack and connected to the bridge).
bool shouldDrawHudOverlay();

// Renders the compact AP-credit summary ImGui window. Must be called inside
// an active ImGui::NewFrame() ... ImGui::Render() block (owned by
// ApDebugConsole::drawDebugConsole). No-op when built without
// SMOAP_HAS_DEBUG_RENDERER.
void renderHudOverlayWindow();

}  // namespace smoap::ui
