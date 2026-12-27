// Shared Super Mario Odyssey-inspired visual design system for all in-game
// mod overlays (ApHudOverlay, KaizoOverlay, ApDebugConsole).
//
// All overlays draw directly through ImDrawList with a unified palette,
// resolution-scaled geometry (720p base unit), drop-shadowed medium-bold
// typography, translucent obsidian cards/pills, and crisp vector emblems —
// avoiding default ImGui window chrome so mod UI feels native to SMO.

#pragma once

#ifdef SMOAP_HAS_DEBUG_RENDERER
#  include "imgui.h"
#endif

namespace smoap::ui {

#ifdef SMOAP_HAS_DEBUG_RENDERER

namespace theme {

// Core surfaces
inline constexpr ImU32 kSurface          = IM_COL32(15, 17, 25, 224);
inline constexpr ImU32 kSurfaceDeep      = IM_COL32(9, 11, 18, 232);
inline constexpr ImU32 kSurfacePill      = IM_COL32(18, 21, 31, 218);
inline constexpr ImU32 kBorder           = IM_COL32(255, 255, 255, 42);
inline constexpr ImU32 kHighlight        = IM_COL32(255, 255, 255, 22);
inline constexpr ImU32 kDivider          = IM_COL32(255, 255, 255, 36);
inline constexpr ImU32 kShadow           = IM_COL32(0, 0, 0, 128);

// Odyssey signature accents
inline constexpr ImU32 kOdysseyRed       = IM_COL32(230, 0, 18, 255);
inline constexpr ImU32 kOdysseyRedSoft   = IM_COL32(255, 74, 86, 255);
inline constexpr ImU32 kMoonGold         = IM_COL32(255, 216, 56, 255);
inline constexpr ImU32 kMoonAmber        = IM_COL32(246, 174, 42, 255);
inline constexpr ImU32 kLifeCyan         = IM_COL32(84, 216, 255, 255);
inline constexpr ImU32 kShadowViolet     = IM_COL32(190, 118, 255, 255);
inline constexpr ImU32 kOkGreen          = IM_COL32(82, 224, 132, 255);

// Typography
inline constexpr ImU32 kTextPrimary      = IM_COL32(255, 255, 255, 246);
inline constexpr ImU32 kTextSecondary    = IM_COL32(216, 222, 234, 222);
inline constexpr ImU32 kTextMuted        = IM_COL32(156, 164, 182, 204);

}  // namespace theme

// Multiply a packed ImU32 color's alpha channel by `alpha_mul` (clamped 0..1).
ImU32 withAlpha(ImU32 col, float alpha_mul);

// Safe display size (falls back to 1280x720 if NVN hasn't reported size yet).
ImVec2 displaySize();

// Resolution scale factor normalized to 720p (1.0 at 720p, 1.5 at 1080p).
float uiUnit();

// Measure single-line text at `px` using the active Odyssey font.
ImVec2 measureText(float px, const char* text, const char* text_end = nullptr);

// Crisp text with a subtle Odyssey-style dark drop shadow for readability over
// bright snow, desert sand, and dark stages alike.
void drawShadowText(ImDrawList* dl, const ImVec2& pos, float px, ImU32 color,
                    const char* text, const char* text_end = nullptr,
                    float alpha_mul = 1.0f);

// Centered convenience wrapper around drawShadowText.
void drawCenteredText(ImDrawList* dl, float cx, float y, float px, ImU32 color,
                      const char* text, float alpha_mul = 1.0f);

// Translucent obsidian rounded card with soft outer shadow, thin light border,
// and an optional Odyssey accent bar along the top edge (accent_col != 0).
void drawCard(ImDrawList* dl, const ImVec2& min, const ImVec2& max,
              float radius, ImU32 accent_col = 0, float alpha_mul = 1.0f);

// Full capsule pill (radius = half height) with soft shadow and subtle border.
void drawPill(ImDrawList* dl, const ImVec2& min, const ImVec2& max,
              ImU32 fill_col, ImU32 border_col, float alpha_mul = 1.0f);

// Compact tag pill with centered label text. Returns the pill's width.
float drawTagPill(ImDrawList* dl, const ImVec2& pos, float font_px,
                  const char* label, ImU32 tint_col, float alpha_mul = 1.0f);

// Horizontal ribbon that fades smoothly to transparent on both left and right
// edges (used for SMO-style kingdom/curse title cards).
void drawFeatheredBand(ImDrawList* dl, float x0, float x1, float y0, float y1,
                       float feather_w, ImU32 center_col);

// Vector emblems (resolution-independent, drawn with ImDrawList).
void drawMoonIcon(ImDrawList* dl, const ImVec2& center, float r,
                  ImU32 fill_col, float alpha_mul = 1.0f);
void drawCappyIcon(ImDrawList* dl, const ImVec2& center, float r,
                   ImU32 cap_col, float alpha_mul = 1.0f);
void drawShieldHeartIcon(ImDrawList* dl, const ImVec2& center, float r,
                         ImU32 fill_col, float alpha_mul = 1.0f);
void drawShadowEyeIcon(ImDrawList* dl, const ImVec2& center, float r,
                       ImU32 glow_col, float alpha_mul = 1.0f);
void drawStatusDot(ImDrawList* dl, const ImVec2& center, float r,
                   ImU32 col, float pulse_01, float alpha_mul = 1.0f);

// Configures ImGui::GetStyle() to our Odyssey palette as a clean baseline.
void applyImGuiFallbackTheme();

#endif  // SMOAP_HAS_DEBUG_RENDERER

}  // namespace smoap::ui
