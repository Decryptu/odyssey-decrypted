#include "OdysseyStyle.hpp"

#ifdef SMOAP_HAS_DEBUG_RENDERER

#include <cmath>

namespace smoap::ui {

namespace {

float clamp01(float v) {
    return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v);
}

}  // namespace

ImU32 withAlpha(ImU32 col, float alpha_mul) {
    const float m = clamp01(alpha_mul);
    const unsigned a = (col >> IM_COL32_A_SHIFT) & 0xFFu;
    const unsigned na = static_cast<unsigned>(static_cast<float>(a) * m);
    return (col & ~IM_COL32_A_MASK) | (na << IM_COL32_A_SHIFT);
}

ImVec2 displaySize() {
    ImVec2 sz = ImGui::GetIO().DisplaySize;
    if (sz.x < 100.0f || sz.y < 100.0f) return ImVec2(1280.0f, 720.0f);
    return sz;
}

float uiUnit() {
    return displaySize().y / 720.0f;
}

ImVec2 measureText(float px, const char* text, const char* text_end) {
    if (!text || text[0] == '\0') return ImVec2(0.0f, px);
    return ImGui::GetFont()->CalcTextSizeA(px, 1.0e6f, 0.0f, text, text_end);
}

void drawShadowText(ImDrawList* dl, const ImVec2& pos, float px, ImU32 color,
                    const char* text, const char* text_end, float alpha_mul) {
    if (!dl || !text || text[0] == '\0' || alpha_mul <= 0.01f) return;
    ImFont* font = ImGui::GetFont();
    const float off = px * 0.075f < 1.25f ? 1.25f : px * 0.075f;
    const ImU32 shadow_col = withAlpha(IM_COL32(0, 0, 0, 185), alpha_mul);
    dl->AddText(font, px, ImVec2(pos.x + off, pos.y + off), shadow_col, text, text_end);
    dl->AddText(font, px, pos, withAlpha(color, alpha_mul), text, text_end);
}

void drawCenteredText(ImDrawList* dl, float cx, float y, float px, ImU32 color,
                      const char* text, float alpha_mul) {
    const ImVec2 sz = measureText(px, text);
    drawShadowText(dl, ImVec2(cx - sz.x * 0.5f, y), px, color, text, nullptr, alpha_mul);
}

void drawCard(ImDrawList* dl, const ImVec2& min, const ImVec2& max,
              float radius, ImU32 accent_col, float alpha_mul) {
    if (!dl || alpha_mul <= 0.01f) return;
    const float u = uiUnit();

    // Soft two-step drop shadow for depth over bright 3D scenes.
    dl->AddRectFilled(
        ImVec2(min.x - 2.0f * u, min.y + 3.0f * u),
        ImVec2(max.x + 2.0f * u, max.y + 6.0f * u),
        withAlpha(IM_COL32(0, 0, 0, 72), alpha_mul),
        radius + 3.0f * u);
    dl->AddRectFilled(
        ImVec2(min.x, min.y + 2.0f * u),
        ImVec2(max.x, max.y + 3.0f * u),
        withAlpha(theme::kShadow, alpha_mul),
        radius + 1.0f * u);

    // Translucent obsidian body.
    dl->AddRectFilled(min, max, withAlpha(theme::kSurface, alpha_mul), radius);

    // Subtle top sheen + crisp thin rim.
    dl->AddRectFilled(
        ImVec2(min.x + radius * 0.6f, min.y + 1.0f),
        ImVec2(max.x - radius * 0.6f, min.y + 2.5f * u),
        withAlpha(theme::kHighlight, alpha_mul),
        1.0f);
    dl->AddRect(min, max, withAlpha(theme::kBorder, alpha_mul), radius, 0,
                1.1f * u);

    // Signature Odyssey top accent bar (e.g. #E60012 red strip).
    if (accent_col != 0) {
        const float bar_h = 3.2f * u;
        dl->AddRectFilled(
            min,
            ImVec2(max.x, min.y + bar_h),
            withAlpha(accent_col, alpha_mul),
            radius,
            ImDrawFlags_RoundCornersTop);
    }
}

void drawPill(ImDrawList* dl, const ImVec2& min, const ImVec2& max,
              ImU32 fill_col, ImU32 border_col, float alpha_mul) {
    if (!dl || alpha_mul <= 0.01f) return;
    const float u = uiUnit();
    const float r = (max.y - min.y) * 0.5f;

    dl->AddRectFilled(
        ImVec2(min.x, min.y + 2.0f * u),
        ImVec2(max.x, max.y + 3.0f * u),
        withAlpha(IM_COL32(0, 0, 0, 105), alpha_mul),
        r);
    dl->AddRectFilled(min, max, withAlpha(fill_col, alpha_mul), r);
    if (border_col != 0) {
        dl->AddRect(min, max, withAlpha(border_col, alpha_mul), r, 0, 1.15f * u);
    }
}

float drawTagPill(ImDrawList* dl, const ImVec2& pos, float font_px,
                  const char* label, ImU32 tint_col, float alpha_mul) {
    const float u = uiUnit();
    const ImVec2 ts = measureText(font_px, label);
    const float pad_x = 9.0f * u;
    const float pad_y = 3.0f * u;
    const float w = ts.x + pad_x * 2.0f;
    const float h = ts.y + pad_y * 2.0f;

    // Tinted translucent fill + matching bright border.
    const unsigned r = (tint_col >> IM_COL32_R_SHIFT) & 0xFFu;
    const unsigned g = (tint_col >> IM_COL32_G_SHIFT) & 0xFFu;
    const unsigned b = (tint_col >> IM_COL32_B_SHIFT) & 0xFFu;
    const ImU32 fill = IM_COL32(r / 4, g / 4, b / 4, 210);
    const ImU32 border = IM_COL32(r, g, b, 175);

    const ImVec2 pmax(pos.x + w, pos.y + h);
    drawPill(dl, pos, pmax, fill, border, alpha_mul);
    drawShadowText(dl, ImVec2(pos.x + pad_x, pos.y + pad_y - 0.5f * u),
                   font_px, tint_col, label, nullptr, alpha_mul);
    return w;
}

void drawFeatheredBand(ImDrawList* dl, float x0, float x1, float y0, float y1,
                       float feather_w, ImU32 center_col) {
    if (!dl || x1 <= x0 || y1 <= y0) return;
    const float max_f = (x1 - x0) * 0.45f;
    const float fw = feather_w < max_f ? feather_w : max_f;
    const ImU32 edge_col = center_col & ~IM_COL32_A_MASK;

    // Left fade
    dl->AddRectFilledMultiColor(
        ImVec2(x0, y0), ImVec2(x0 + fw, y1),
        edge_col, center_col, center_col, edge_col);
    // Solid center
    dl->AddRectFilled(
        ImVec2(x0 + fw, y0), ImVec2(x1 - fw, y1),
        center_col);
    // Right fade
    dl->AddRectFilledMultiColor(
        ImVec2(x1 - fw, y0), ImVec2(x1, y1),
        center_col, edge_col, edge_col, center_col);
}

void drawMoonIcon(ImDrawList* dl, const ImVec2& c, float r,
                  ImU32 fill_col, float alpha_mul) {
    if (!dl || alpha_mul <= 0.01f) return;
    // Crescent Power Moon built from two intersecting arcs (outer convex arc
    // + inner concave bite), rendered as a clean triangle strip so it stays
    // crisp and works over any background without needing a mask color.
    constexpr int kSteps = 14;
    // Outer circle centered at c, radius r, spanning from -70 deg to +250 deg
    // rotated slightly to match SMO's tilted crescent moon!
    const float a_start = -1.15f;
    const float a_end   =  2.75f;
    ImVec2 outer[kSteps + 1];
    ImVec2 inner[kSteps + 1];

    for (int i = 0; i <= kSteps; ++i) {
        const float t = static_cast<float>(i) / kSteps;
        const float a = a_start + (a_end - a_start) * t;
        outer[i] = ImVec2(c.x + std::cos(a) * r, c.y + std::sin(a) * r);
        // Smooth taper from tips (t=0, t=1) to thick belly at t=0.5.
        const float belly = std::sin(t * 3.14159265f);
        const float ir = r * (1.0f - 0.56f * belly);
        inner[i] = ImVec2(c.x + std::cos(a) * ir + r * 0.14f * belly,
                          c.y + std::sin(a) * ir - r * 0.06f * belly);
    }

    const ImVec2 uv = ImGui::GetFontTexUvWhitePixel();
    const float off = r * 0.14f;
    const ImU32 sh = withAlpha(IM_COL32(0, 0, 0, 170), alpha_mul);
    const ImU32 col = withAlpha(fill_col, alpha_mul);

    auto emitStrip = [&](float dx, float dy, ImU32 strip_col) {
        dl->PrimReserve(kSteps * 6, (kSteps + 1) * 2);
        const unsigned base = dl->_VtxCurrentIdx;
        for (int i = 0; i <= kSteps; ++i) {
            dl->PrimWriteVtx(ImVec2(outer[i].x + dx, outer[i].y + dy), uv, strip_col);
            dl->PrimWriteVtx(ImVec2(inner[i].x + dx, inner[i].y + dy), uv, strip_col);
        }
        for (int i = 0; i < kSteps; ++i) {
            const unsigned a = base + i * 2;
            const unsigned q[6] = {a, a + 1, a + 3, a, a + 3, a + 2};
            for (unsigned idx : q) dl->PrimWriteIdx(static_cast<ImDrawIdx>(idx));
        }
    };

    emitStrip(off, off, sh);
    emitStrip(0.0f, 0.0f, col);
}

void drawCappyIcon(ImDrawList* dl, const ImVec2& c, float r,
                   ImU32 cap_col, float alpha_mul) {
    if (!dl || alpha_mul <= 0.01f) return;
    const ImU32 sh = withAlpha(IM_COL32(0, 0, 0, 165), alpha_mul);
    const ImU32 col = withAlpha(cap_col, alpha_mul);
    const ImU32 white = withAlpha(IM_COL32(255, 255, 255, 245), alpha_mul);
    const ImU32 eye = withAlpha(IM_COL32(22, 24, 34, 240), alpha_mul);
    const float off = r * 0.14f;

    // Brim shadow + brim
    dl->AddEllipseFilled(ImVec2(c.x + r * 0.12f + off, c.y + r * 0.30f + off),
                         ImVec2(r * 1.05f, r * 0.34f), sh, -0.06f, 20);
    dl->AddEllipseFilled(ImVec2(c.x + r * 0.12f, c.y + r * 0.30f),
                         ImVec2(r * 1.05f, r * 0.34f), col, -0.06f, 20);
    // Dome
    dl->AddEllipseFilled(ImVec2(c.x - r * 0.04f, c.y - r * 0.06f),
                         ImVec2(r * 0.78f, r * 0.62f), col, 0.0f, 20);
    // Cappy's two white eyes on the front of the cap
    dl->AddEllipseFilled(ImVec2(c.x - r * 0.20f, c.y - r * 0.05f),
                         ImVec2(r * 0.21f, r * 0.28f), white, 0.0f, 14);
    dl->AddEllipseFilled(ImVec2(c.x + r * 0.22f, c.y - r * 0.05f),
                         ImVec2(r * 0.21f, r * 0.28f), white, 0.0f, 14);
    dl->AddCircleFilled(ImVec2(c.x - r * 0.18f, c.y - r * 0.03f), r * 0.10f, eye, 10);
    dl->AddCircleFilled(ImVec2(c.x + r * 0.24f, c.y - r * 0.03f), r * 0.10f, eye, 10);
}

void drawShieldHeartIcon(ImDrawList* dl, const ImVec2& c, float r,
                         ImU32 fill_col, float alpha_mul) {
    if (!dl || alpha_mul <= 0.01f) return;
    const ImU32 sh = withAlpha(IM_COL32(0, 0, 0, 165), alpha_mul);
    const ImU32 col = withAlpha(fill_col, alpha_mul);
    const ImU32 hi = withAlpha(IM_COL32(255, 255, 255, 190), alpha_mul);
    const float off = r * 0.14f;

    auto drawHeart = [&](float dx, float dy, ImU32 hc) {
        const ImVec2 l(c.x - r * 0.38f + dx, c.y - r * 0.18f + dy);
        const ImVec2 ri(c.x + r * 0.38f + dx, c.y - r * 0.18f + dy);
        dl->AddCircleFilled(l, r * 0.44f, hc, 14);
        dl->AddCircleFilled(ri, r * 0.44f, hc, 14);
        dl->AddTriangleFilled(
            ImVec2(c.x - r * 0.78f + dx, c.y - r * 0.02f + dy),
            ImVec2(c.x + r * 0.78f + dx, c.y - r * 0.02f + dy),
            ImVec2(c.x + dx, c.y + r * 0.88f + dy),
            hc);
    };

    drawHeart(off, off, sh);
    drawHeart(0.0f, 0.0f, col);
    // Tiny specular highlight dot (Life-Up Heart sheen)
    dl->AddCircleFilled(ImVec2(c.x - r * 0.36f, c.y - r * 0.26f), r * 0.14f, hi, 10);
}

void drawShadowEyeIcon(ImDrawList* dl, const ImVec2& c, float r,
                       ImU32 glow_col, float alpha_mul) {
    if (!dl || alpha_mul <= 0.01f) return;
    const ImU32 aura = withAlpha(glow_col, alpha_mul * 0.35f);
    const ImU32 rim = withAlpha(glow_col, alpha_mul);
    const ImU32 core = withAlpha(IM_COL32(255, 198, 72, 255), alpha_mul);
    const ImU32 slit = withAlpha(IM_COL32(18, 4, 28, 255), alpha_mul);

    dl->AddCircleFilled(c, r * 1.15f, aura, 16);
    dl->AddEllipseFilled(c, ImVec2(r * 0.85f, r * 0.62f), rim, 0.0f, 16);
    dl->AddEllipseFilled(c, ImVec2(r * 0.56f, r * 0.46f), core, 0.0f, 14);
    dl->AddEllipseFilled(c, ImVec2(r * 0.18f, r * 0.44f), slit, 0.0f, 10);
}

void drawStatusDot(ImDrawList* dl, const ImVec2& c, float r,
                   ImU32 col, float pulse_01, float alpha_mul) {
    if (!dl || alpha_mul <= 0.01f) return;
    const float p = clamp01(pulse_01);
    dl->AddCircleFilled(c, r * (1.55f + 0.55f * p),
                        withAlpha(col, alpha_mul * (0.28f - 0.14f * p)), 16);
    dl->AddCircleFilled(c, r, withAlpha(col, alpha_mul), 16);
}

void applyImGuiFallbackTheme() {
    ImGuiStyle& s = ImGui::GetStyle();
    s.WindowRounding    = 10.0f;
    s.ChildRounding     = 8.0f;
    s.FrameRounding     = 6.0f;
    s.PopupRounding     = 8.0f;
    s.ScrollbarRounding = 6.0f;
    s.WindowBorderSize  = 1.0f;
    s.WindowPadding     = ImVec2(14.0f, 12.0f);
    s.ItemSpacing       = ImVec2(8.0f, 6.0f);

    ImVec4* c = s.Colors;
    c[ImGuiCol_Text]            = ImVec4(1.00f, 1.00f, 1.00f, 0.96f);
    c[ImGuiCol_TextDisabled]    = ImVec4(0.61f, 0.64f, 0.71f, 0.80f);
    c[ImGuiCol_WindowBg]        = ImVec4(0.06f, 0.07f, 0.10f, 0.88f);
    c[ImGuiCol_ChildBg]         = ImVec4(0.04f, 0.04f, 0.07f, 0.75f);
    c[ImGuiCol_Border]          = ImVec4(1.00f, 1.00f, 1.00f, 0.16f);
    c[ImGuiCol_TitleBg]         = ImVec4(0.10f, 0.11f, 0.16f, 0.96f);
    c[ImGuiCol_TitleBgActive]   = ImVec4(0.90f, 0.00f, 0.07f, 0.92f);
    c[ImGuiCol_Separator]       = ImVec4(1.00f, 1.00f, 1.00f, 0.14f);
    c[ImGuiCol_ScrollbarBg]     = ImVec4(0.04f, 0.04f, 0.07f, 0.45f);
    c[ImGuiCol_ScrollbarGrab]   = ImVec4(0.90f, 0.00f, 0.07f, 0.55f);
}

}  // namespace smoap::ui

#endif  // SMOAP_HAS_DEBUG_RENDERER
