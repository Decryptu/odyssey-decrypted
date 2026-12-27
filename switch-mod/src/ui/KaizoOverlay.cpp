#include "KaizoOverlay.hpp"

#include <cmath>
#include <cstdio>
#include <cstring>

#ifdef SMOAP_HAS_DEBUG_RENDERER
#  include "imgui.h"
#  include "OdysseyStyle.hpp"
#endif

namespace smoap::ui {

#ifdef SMOAP_HAS_DEBUG_RENDERER

namespace {

using smoap::kaizo::Vec3;

constexpr float kDarkAlpha = 0.97f;
constexpr float kBodyHeight = 160.0f;  // world units, about Mario's size

// World to screen. False when the point is behind the camera.
bool project(const smoap::kaizo::Frame& f, const Vec3& p, const ImVec2& size, ImVec2& out) {
    const float* v = f.view_mtx;
    const float* m = f.proj_mtx;
    if (!v || !m) return false;
    const float x = v[0] * p.x + v[1] * p.y + v[2] * p.z + v[3];
    const float y = v[4] * p.x + v[5] * p.y + v[6] * p.z + v[7];
    const float z = v[8] * p.x + v[9] * p.y + v[10] * p.z + v[11];
    const float cx = m[0] * x + m[1] * y + m[2] * z + m[3];
    const float cy = m[4] * x + m[5] * y + m[6] * z + m[7];
    const float cw = m[12] * x + m[13] * y + m[14] * z + m[15];
    if (cw < 1.0f) return false;
    out.x = (cx / cw * 0.5f + 0.5f) * size.x;
    out.y = (0.5f - cy / cw * 0.5f) * size.y;
    return true;
}

// Everything black except a soft-edged circle: one ring that fades in, then
// one that reaches past the corners of the screen.
void drawDarkness(ImDrawList* dl, const ImVec2& center, float radius, float alpha,
                  const ImVec2& size) {
    constexpr int kSegments = 48;
    const ImU32 clear = IM_COL32(0, 0, 0, 0);
    const ImU32 dark = IM_COL32(0, 0, 0, static_cast<int>(alpha * 255.0f));
    const float rings[3] = {radius, radius * 1.6f, (size.x + size.y) * 2.0f};
    const ImU32 colors[3] = {clear, dark, dark};
    const ImVec2 uv = ImGui::GetFontTexUvWhitePixel();

    dl->PrimReserve(kSegments * 12, kSegments * 3);
    const unsigned base = dl->_VtxCurrentIdx;
    for (int i = 0; i < kSegments; ++i) {
        const float a = 6.2831853f * static_cast<float>(i) / kSegments;
        const float c = std::cos(a), s = std::sin(a);
        for (int r = 0; r < 3; ++r) {
            dl->PrimWriteVtx(ImVec2(center.x + c * rings[r], center.y + s * rings[r]), uv,
                             colors[r]);
        }
    }
    for (int i = 0; i < kSegments; ++i) {
        const unsigned here = base + i * 3;
        const unsigned next = base + ((i + 1) % kSegments) * 3;
        for (int r = 0; r < 2; ++r) {
            const unsigned quad[6] = {here + r, here + r + 1, next + r + 1,
                                      here + r, next + r + 1, next + r};
            for (unsigned idx : quad) dl->PrimWriteIdx(static_cast<ImDrawIdx>(idx));
        }
    }
}

ImU32 rgba(int r, int g, int b, float a) {
    a = a < 0.0f ? 0.0f : (a > 1.0f ? 1.0f : a);
    return IM_COL32(r, g, b, static_cast<int>(a * 255.0f));
}

// A disc that fades out toward its edge.
void softDisc(ImDrawList* dl, const ImVec2& c, float rx, float ry, ImU32 color) {
    constexpr int kSegments = 24;
    const ImVec2 uv = ImGui::GetFontTexUvWhitePixel();
    dl->PrimReserve(kSegments * 3, kSegments + 1);
    const unsigned base = dl->_VtxCurrentIdx;
    dl->PrimWriteVtx(c, uv, color);
    for (int i = 0; i < kSegments; ++i) {
        const float a = 6.2831853f * static_cast<float>(i) / kSegments;
        dl->PrimWriteVtx(ImVec2(c.x + std::cos(a) * rx, c.y + std::sin(a) * ry), uv,
                         color & ~IM_COL32_A_MASK);
    }
    for (int i = 0; i < kSegments; ++i) {
        dl->PrimWriteIdx(static_cast<ImDrawIdx>(base));
        dl->PrimWriteIdx(static_cast<ImDrawIdx>(base + 1 + i));
        dl->PrimWriteIdx(static_cast<ImDrawIdx>(base + 1 + (i + 1) % kSegments));
    }
}

// Fills between two edges, with one color per row.
void fillStrip(ImDrawList* dl, const ImVec2* left, const ImVec2* right, const ImU32* colors,
               int rows) {
    const ImVec2 uv = ImGui::GetFontTexUvWhitePixel();
    dl->PrimReserve((rows - 1) * 6, rows * 2);
    const unsigned base = dl->_VtxCurrentIdx;
    for (int i = 0; i < rows; ++i) {
        dl->PrimWriteVtx(left[i], uv, colors[i]);
        dl->PrimWriteVtx(right[i], uv, colors[i]);
    }
    for (int i = 0; i + 1 < rows; ++i) {
        const unsigned a = base + i * 2;
        const unsigned quad[6] = {a, a + 1, a + 3, a, a + 3, a + 2};
        for (unsigned idx : quad) dl->PrimWriteIdx(static_cast<ImDrawIdx>(idx));
    }
}

// From 0 (far) to 1 (about to touch Mario).
float nearness(const smoap::kaizo::Frame& f, const smoap::kaizo::ShadowView& s, float range) {
    const float dx = f.mario.x - s.pos.x, dy = f.mario.y - s.pos.y, dz = f.mario.z - s.pos.z;
    const float near = 1.0f - (std::sqrt(dx * dx + dy * dy + dz * dz) - 150.0f) / range;
    return near < 0.0f ? 0.0f : (near > 1.0f ? 1.0f : near);
}

// A Shadow the camera can't see glares from the edge of the screen it is
// coming from, so it never strikes without a warning.
void drawOffscreenWarning(ImDrawList* dl, const smoap::kaizo::Frame& f,
                          const smoap::kaizo::ShadowView& s, const ImVec2& size) {
    const float near = nearness(f, s, 1500.0f);
    const float* v = f.view_mtx;
    if (near <= 0.0f || !v) return;
    Vec3 mid = s.pos;
    mid.y += kBodyHeight * 0.8f;
    ImVec2 on_screen;
    if (project(f, mid, size, on_screen) && on_screen.x > 0.0f && on_screen.x < size.x &&
        on_screen.y > 0.0f && on_screen.y < size.y) {
        return;
    }
    // Direction from Mario in camera axes. The camera looks at him from
    // behind, so nearer to the camera reads as "from below".
    const float dx = mid.x - f.mario.x, dy = mid.y - f.mario.y, dz = mid.z - f.mario.z;
    float ex = v[0] * dx + v[1] * dy + v[2] * dz;
    float ey = v[8] * dx + v[9] * dy + v[10] * dz - (v[4] * dx + v[5] * dy + v[6] * dz);
    const float reach = std::fmax(std::fabs(ex), std::fabs(ey));
    if (reach < 1.0f) return;
    ex /= reach;
    ey /= reach;
    const float unit = size.y / 720.0f;
    const ImVec2 at(size.x * (0.5f + 0.5f * ex), size.y * (0.5f + 0.5f * ey));
    softDisc(dl, at, 300.0f * unit, 190.0f * unit, rgba(48, 4, 90, 0.70f + 0.3f * near));
    const ImVec2 face(at.x - ex * 62.0f * unit, at.y - ey * 62.0f * unit);
    for (int side = -1; side <= 1; side += 2) {
        const float x = face.x + side * 22.0f * unit;
        const ImU32 fire = rgba(255, 90, 40, 0.65f + 0.35f * near);
        softDisc(dl, ImVec2(x, face.y), 34.0f * unit, 34.0f * unit, fire);
        dl->AddTriangleFilled(ImVec2(x - side * 16.0f * unit, face.y - 2.0f * unit),
                              ImVec2(x + side * 15.0f * unit, face.y - 15.0f * unit),
                              ImVec2(x + side * 6.0f * unit, face.y + 11.0f * unit),
                              rgba(255, 205, 80, 0.65f + 0.35f * near));
    }
}

// The Shadow: Cappy's dark twin, a crooked top hat on a body of smoke.
// `index` keeps several of them from moving in step.
void drawShadow(ImDrawList* dl, const smoap::kaizo::Frame& f,
                const smoap::kaizo::ShadowView& s, int index, const ImVec2& size) {
    const float time = static_cast<float>(ImGui::GetFrameCount()) / 60.0f + index * 1.7f;
    Vec3 head = s.pos;
    head.y += kBodyHeight;
    ImVec2 feet, top;
    if (!project(f, s.pos, size, feet) || !project(f, head, size, top)) return;
    const float h = std::fabs(feet.y - top.y);
    // Next to the camera it would cover the whole screen.
    if (h < 4.0f || h > size.y * 0.9f) return;

    // Smoke left along its path, so where it comes from is readable.
    float lean = 0.0f;
    for (int i = s.tail_count - 1; i >= 0; --i) {
        Vec3 low = s.tail[i], high = s.tail[i];
        low.y += kBodyHeight * 0.35f;
        high.y += kBodyHeight * 0.75f;
        ImVec2 a, b;
        if (!project(f, low, size, a) || !project(f, high, size, b)) continue;
        const float r = std::fabs(a.y - b.y);
        if (r > size.y * 0.4f) continue;
        const float fade = 1.0f - 0.2f * static_cast<float>(i);
        const float drift = std::sin(time * 3.0f + i) * r * 0.12f;
        softDisc(dl, ImVec2(a.x + drift, a.y), r * (0.7f + 0.3f * fade), r * fade,
                 rgba(24, 4, 44, 0.92f * fade));
        softDisc(dl, ImVec2(a.x - drift, a.y - r * 0.35f), r * 0.45f, r * 0.4f,
                 rgba(110, 25, 180, 0.50f * fade));
        if (i == 0) lean = (feet.x - a.x) / h * 0.5f;
    }
    lean = lean > 0.28f ? 0.28f : (lean < -0.28f ? -0.28f : lean);
    lean += std::sin(time * 2.1f) * 0.05f;

    // Local space: x right, y up from the feet, 1 = the body's height.
    const float c = std::cos(lean), n = std::sin(lean);
    const float bob = std::sin(time * 3.4f) * 0.025f;
    const auto at = [&](float x, float y) {
        y += bob;
        return ImVec2(feet.x + (x * c + y * n) * h, feet.y - (y * c - x * n) * h);
    };

    softDisc(dl, feet, h * 0.42f, h * 0.13f, rgba(10, 0, 18, 0.75f));
    softDisc(dl, at(0.0f, 0.62f), h * 0.75f, h * 0.72f, rgba(130, 25, 200, 0.42f));

    // Body: smoke that thins out toward the ground.
    constexpr int kRows = 9;
    ImVec2 left[kRows], right[kRows];
    ImU32 colors[kRows];
    for (int i = 0; i < kRows; ++i) {
        const float t = static_cast<float>(i) / (kRows - 1);
        const float wave = std::sin(time * 5.0f - t * 5.0f) * 0.07f * t;
        const float half = 0.27f * (1.0f - t * t * 0.92f);
        left[i] = at(wave - half, 0.46f * (1.0f - t));
        right[i] = at(wave + half, 0.46f * (1.0f - t));
        colors[i] = rgba(20, 4, 36, 1.0f - 0.35f * t);
    }
    softDisc(dl, at(0.0f, 0.26f), h * 0.38f, h * 0.30f, rgba(24, 4, 44, 0.85f));
    fillStrip(dl, left, right, colors, kRows);

    // Crown: pinched above the brim, flared and bent at the top.
    for (int i = 0; i < kRows; ++i) {
        const float t = static_cast<float>(i) / (kRows - 1);  // 0 brim, 1 top
        const float half = 0.235f + 0.085f * t * t;
        const float bend = 0.10f * t * t;
        left[i] = at(bend - half, 0.44f + 0.54f * t);
        right[i] = at(bend + half, 0.44f + 0.50f * t);
        colors[i] = rgba(static_cast<int>(16 + 40 * t), static_cast<int>(4 + 8 * t),
                         static_cast<int>(28 + 62 * t), 1.0f);
    }
    const ImU32 rim = rgba(178, 84, 255, 0.95f);
    const float line = h * 0.022f < 1.0f ? 1.0f : h * 0.022f;
    fillStrip(dl, left, right, colors, kRows);
    dl->AddPolyline(left, kRows, rim, 0, line);
    dl->AddPolyline(right, kRows, rim, 0, line);
    const float slope = std::atan2(right[kRows - 1].y - left[kRows - 1].y,
                                   right[kRows - 1].x - left[kRows - 1].x);
    const ImVec2 lid((left[kRows - 1].x + right[kRows - 1].x) * 0.5f,
                     (left[kRows - 1].y + right[kRows - 1].y) * 0.5f);
    dl->AddEllipseFilled(lid, ImVec2(h * 0.325f, h * 0.065f), rgba(74, 24, 116, 1.0f), slope, 24);
    dl->AddEllipse(lid, ImVec2(h * 0.325f, h * 0.065f), rim, slope, 24, line);

    // Brim.
    const ImVec2 brim = at(0.0f, 0.45f);
    dl->AddEllipseFilled(brim, ImVec2(h * 0.47f, h * 0.10f), rgba(20, 4, 34, 1.0f), lean, 28);
    dl->AddEllipse(brim, ImVec2(h * 0.47f, h * 0.10f), rim, lean, 28, line);
    dl->AddEllipseFilled(at(0.0f, 0.485f), ImVec2(h * 0.25f, h * 0.05f), rgba(20, 4, 34, 1.0f),
                         lean, 20);

    const float near = nearness(f, s, 700.0f);

    // Eyes: slit pupils that follow Mario under angry lids.
    float look_x = 0.0f, look_y = 0.0f;
    ImVec2 mario;
    if (project(f, f.mario, size, mario)) {
        const float lx = mario.x - feet.x, ly = mario.y - feet.y;
        const float len = std::sqrt(lx * lx + ly * ly) + 1.0f;
        look_x = lx / len * 0.030f;
        look_y = -ly / len * 0.030f;
    }
    const bool blink = std::fmod(time, 3.7f) < 0.10f;
    for (int side = -1; side <= 1; side += 2) {
        const float x = 0.045f + side * 0.108f, y = 0.785f;
        softDisc(dl, at(x, y), h * 0.17f, h * 0.20f, rgba(255, 40, 30, 0.45f + 0.35f * near));
        if (blink) {
            dl->AddLine(at(x - 0.07f, y), at(x + 0.07f, y), rgba(255, 70, 40, 1.0f), line * 1.5f);
            continue;
        }
        dl->AddEllipseFilled(at(x, y), ImVec2(h * 0.085f, h * 0.115f), rgba(255, 58, 30, 1.0f),
                             lean, 20);
        dl->AddEllipseFilled(at(x, y - 0.01f), ImVec2(h * 0.060f, h * 0.085f),
                             rgba(255, 196, 70, 1.0f), lean, 18);
        dl->AddEllipseFilled(at(x + look_x, y + look_y - 0.01f), ImVec2(h * 0.020f, h * 0.068f),
                             rgba(14, 0, 20, 1.0f), lean, 12);
        const ImVec2 brow[4] = {at(x - side * 0.115f, y + 0.045f), at(x + side * 0.090f, y + 0.105f),
                                at(x + side * 0.085f, y + 0.135f), at(x - side * 0.115f, y + 0.105f)};
        dl->AddQuadFilled(brow[0], brow[1], brow[2], brow[3], rgba(34, 7, 56, 1.0f));
        dl->AddLine(brow[0], brow[1], rim, line);
    }

    // Grin: a row of teeth that opens as it closes in.
    constexpr int kTeeth = 6;
    const float open = 0.020f + 0.055f * near;
    for (int i = 0; i < kTeeth; ++i) {
        const auto mouth = [&](float k) {
            const float x = -0.155f + 0.36f * k;
            const float curve = (k - 0.5f) * (k - 0.5f) * 0.20f;
            return ImVec2(x, 0.605f + curve);
        };
        const ImVec2 a = mouth(static_cast<float>(i) / kTeeth);
        const ImVec2 b = mouth(static_cast<float>(i + 1) / kTeeth);
        const ImVec2 m = mouth((static_cast<float>(i) + 0.5f) / kTeeth);
        dl->AddTriangleFilled(at(a.x, a.y + open * 0.5f), at(b.x, b.y + open * 0.5f),
                              at(m.x, m.y - open), rgba(255, 120, 50, 1.0f));
    }
}

enum class BannerKind {
    Curse,
    Shadow,
    Cleared,
    Shield,
};

BannerKind classifyBanner(const char* title) {
    if (!title) return BannerKind::Curse;
    if (std::strcmp(title, "Cleared") == 0) return BannerKind::Cleared;
    if (std::strcmp(title, "Shield") == 0) return BannerKind::Shield;
    if (std::strstr(title, "Shadow") != nullptr) return BannerKind::Shadow;
    return BannerKind::Curse;
}

void drawKaizoBanner(ImDrawList* dl, const ImVec2& size, float u,
                     const smoap::kaizo::Frame& f) {
    if (!f.banner || f.banner_alpha <= 0.01f) return;

    const float alpha = f.banner_alpha;
    const float slide_y = (1.0f - f.banner_slide) * (-14.0f * u);
    const float cx = size.x * 0.5f;

    const BannerKind kind = classifyBanner(f.banner->title);
    ImU32 accent = theme::kOdysseyRedSoft;
    ImU32 title_col = theme::kTextPrimary;
    switch (kind) {
        case BannerKind::Cleared:
            accent = theme::kMoonGold;
            title_col = theme::kMoonGold;
            break;
        case BannerKind::Shield:
            accent = theme::kLifeCyan;
            title_col = theme::kLifeCyan;
            break;
        case BannerKind::Shadow:
            accent = theme::kShadowViolet;
            title_col = theme::kTextPrimary;
            break;
        case BannerKind::Curse:
            accent = theme::kOdysseyRedSoft;
            title_col = theme::kTextPrimary;
            break;
    }

    const float f_title = 36.0f * u;
    const float f_sub   = 18.5f * u;
    const ImVec2 title_sz = measureText(f_title, f.banner->title);
    const ImVec2 sub_sz   = measureText(f_sub, f.banner->text);

    const float text_w = title_sz.x > sub_sz.x ? title_sz.x : sub_sz.x;
    const float band_w = (text_w + 150.0f * u) > (420.0f * u)
                       ? (text_w + 150.0f * u)
                       : (420.0f * u);
    const float max_band_w = size.x * 0.86f;
    const float final_w = band_w < max_band_w ? band_w : max_band_w;
    const float feather = 78.0f * u;

    const float top_y = 92.0f * u + slide_y;
    const float pad_v = 14.0f * u;
    const float rule_gap = 10.0f * u;
    const float band_h = pad_v + title_sz.y + rule_gap + 2.0f * u + rule_gap + sub_sz.y + pad_v;

    // SMO-style feathered horizontal ribbon.
    drawFeatheredBand(dl, cx - final_w * 0.5f, cx + final_w * 0.5f,
                      top_y, top_y + band_h, feather,
                      withAlpha(IM_COL32(12, 14, 22, 208), alpha));

    // Crisp feathered top & bottom hairlines.
    drawFeatheredBand(dl, cx - final_w * 0.48f, cx + final_w * 0.48f,
                      top_y, top_y + 1.5f * u, feather * 0.8f,
                      withAlpha(accent, alpha * 0.72f));
    drawFeatheredBand(dl, cx - final_w * 0.48f, cx + final_w * 0.48f,
                      top_y + band_h - 1.5f * u, top_y + band_h, feather * 0.8f,
                      withAlpha(theme::kBorder, alpha * 0.85f));

    // Title
    const float title_y = top_y + pad_v;
    drawCenteredText(dl, cx, title_y, f_title, title_col, f.banner->title, alpha);

    // Accent rule with center emblem between title and subtitle.
    const float rule_y = title_y + title_sz.y + rule_gap;
    const float rule_half = (final_w * 0.32f) < (180.0f * u) ? (final_w * 0.32f) : (180.0f * u);
    const float gap_mid = 14.0f * u;
    drawFeatheredBand(dl, cx - rule_half, cx - gap_mid,
                      rule_y, rule_y + 2.0f * u, 36.0f * u,
                      withAlpha(accent, alpha * 0.90f));
    drawFeatheredBand(dl, cx + gap_mid, cx + rule_half,
                      rule_y, rule_y + 2.0f * u, 36.0f * u,
                      withAlpha(accent, alpha * 0.90f));

    const ImVec2 mid(cx, rule_y + 1.0f * u);
    if (kind == BannerKind::Cleared) {
        drawMoonIcon(dl, mid, 6.5f * u, theme::kMoonGold, alpha);
    } else if (kind == BannerKind::Shield) {
        drawShieldHeartIcon(dl, mid, 6.0f * u, theme::kLifeCyan, alpha);
    } else if (kind == BannerKind::Shadow) {
        drawShadowEyeIcon(dl, mid, 6.5f * u, theme::kShadowViolet, alpha);
    } else {
        // Small Odyssey diamond pip
        const float dr = 4.2f * u;
        const ImVec2 pts[4] = {
            ImVec2(mid.x, mid.y - dr), ImVec2(mid.x + dr, mid.y),
            ImVec2(mid.x, mid.y + dr), ImVec2(mid.x - dr, mid.y),
        };
        dl->AddConvexPolyFilled(pts, 4, withAlpha(accent, alpha));
    }

    // Subtitle
    const float sub_y = rule_y + 2.0f * u + rule_gap;
    drawCenteredText(dl, cx, sub_y, f_sub, theme::kTextSecondary, f.banner->text, alpha);
}

void drawKaizoHud(ImDrawList* dl, const ImVec2& size, float u,
                  const smoap::kaizo::Frame& f) {
    const float x = 24.0f * u;
    const float pill_h = 30.0f * u;
    const float pill_gap = 8.0f * u;
    const float f_lbl = 13.0f * u;
    const float f_val = 18.0f * u;
    float y = size.y - 24.0f * u - pill_h;

    // --- Row 1 (bottom): Attempt pill + optional Life-Up Shield pill ---
    char num_s[16];
    std::snprintf(num_s, sizeof(num_s), "%d", f.attempt);
    const ImVec2 lbl_sz = measureText(f_lbl, "ATTEMPT");
    const ImVec2 num_sz = measureText(f_val, num_s);
    const float att_w = 14.0f * u + 8.0f * u + lbl_sz.x + 8.0f * u + num_sz.x + 14.0f * u;

    const ImVec2 att_min(x, y);
    const ImVec2 att_max(x + att_w, y + pill_h);
    drawPill(dl, att_min, att_max, theme::kSurfacePill, theme::kBorder);

    const float cy = y + pill_h * 0.5f;
    dl->AddCircleFilled(ImVec2(x + 13.0f * u, cy), 3.6f * u, theme::kOdysseyRed, 12);
    drawShadowText(dl, ImVec2(x + 22.0f * u, cy - f_lbl * 0.50f),
                   f_lbl, theme::kTextMuted, "ATTEMPT");
    drawShadowText(dl, ImVec2(x + 22.0f * u + lbl_sz.x + 8.0f * u, cy - f_val * 0.52f),
                   f_val, theme::kTextPrimary, num_s);

    if (f.shield) {
        const float sx = att_max.x + 8.0f * u;
        const ImVec2 sh_sz = measureText(f_lbl, "SHIELD");
        const float sh_w = 14.0f * u + 16.0f * u + sh_sz.x + 14.0f * u;
        drawPill(dl, ImVec2(sx, y), ImVec2(sx + sh_w, y + pill_h),
                 IM_COL32(14, 42, 58, 224), withAlpha(theme::kLifeCyan, 0.72f));
        drawShieldHeartIcon(dl, ImVec2(sx + 18.0f * u, cy), 6.8f * u, theme::kLifeCyan);
        drawShadowText(dl, ImVec2(sx + 30.0f * u, cy - f_lbl * 0.50f),
                       f_lbl, theme::kLifeCyan, "SHIELD");
    }

    // --- Row 2: Shadow Trap countdown pill ---
    if (f.trap_seconds > 0) {
        y -= pill_h + pill_gap;
        const float tcy = y + pill_h * 0.5f;
        char sec_s[16];
        std::snprintf(sec_s, sizeof(sec_s), "%ds", f.trap_seconds);
        const ImVec2 tlbl_sz = measureText(f_lbl, "SHADOW TRAP");
        const ImVec2 tval_sz = measureText(f_val, sec_s);
        const float tw = 16.0f * u + 18.0f * u + tlbl_sz.x + 8.0f * u + tval_sz.x + 14.0f * u;

        const bool urgent = f.trap_seconds <= 5;
        const float pulse = urgent
            ? (0.5f + 0.5f * std::sin(static_cast<float>(ImGui::GetFrameCount()) * 0.25f))
            : 0.0f;
        const ImU32 border = urgent
            ? IM_COL32(255, static_cast<int>(80 + 40 * pulse), static_cast<int>(100 + 80 * pulse), 220)
            : withAlpha(theme::kShadowViolet, 0.72f);

        drawPill(dl, ImVec2(x, y), ImVec2(x + tw, y + pill_h),
                 IM_COL32(28, 12, 44, 226), border);
        drawShadowEyeIcon(dl, ImVec2(x + 19.0f * u, tcy), 7.2f * u, theme::kShadowViolet);
        drawShadowText(dl, ImVec2(x + 33.0f * u, tcy - f_lbl * 0.50f),
                       f_lbl, theme::kTextSecondary, "SHADOW TRAP");
        drawShadowText(dl, ImVec2(x + 33.0f * u + tlbl_sz.x + 8.0f * u, tcy - f_val * 0.52f),
                       f_val, urgent ? theme::kOdysseyRedSoft : theme::kShadowViolet, sec_s);
    }

    // --- Row 3: Cappy Rests capsule meter pill ---
    if (f.cappy_rest > 0.0f) {
        y -= pill_h + pill_gap;
        const float ccy = y + pill_h * 0.5f;
        const ImVec2 clbl_sz = measureText(f_lbl, "CAPPY");
        const float bar_w = 116.0f * u;
        const float bar_h = 8.0f * u;
        const float cw = 16.0f * u + 18.0f * u + clbl_sz.x + 10.0f * u + bar_w + 14.0f * u;

        drawPill(dl, ImVec2(x, y), ImVec2(x + cw, y + pill_h),
                 theme::kSurfacePill, withAlpha(theme::kMoonAmber, 0.60f));
        drawCappyIcon(dl, ImVec2(x + 19.0f * u, ccy), 7.2f * u, theme::kOdysseyRed);
        drawShadowText(dl, ImVec2(x + 34.0f * u, ccy - f_lbl * 0.50f),
                       f_lbl, theme::kTextSecondary, "CAPPY");

        const float bx = x + 34.0f * u + clbl_sz.x + 10.0f * u;
        const float by = ccy - bar_h * 0.5f;
        const float br = bar_h * 0.5f;
        dl->AddRectFilled(ImVec2(bx, by), ImVec2(bx + bar_w, by + bar_h),
                          theme::kSurfaceDeep, br);
        dl->AddRect(ImVec2(bx, by), ImVec2(bx + bar_w, by + bar_h),
                    theme::kBorder, br, 0, 1.0f * u);

        float ready = 1.0f - f.cappy_rest;
        if (ready < 0.0f) ready = 0.0f;
        if (ready > 1.0f) ready = 1.0f;
        const float fill_w = bar_w * ready;
        if (fill_w > 1.5f * u) {
            dl->AddRectFilled(ImVec2(bx, by), ImVec2(bx + fill_w, by + bar_h),
                              theme::kMoonGold, br);
            // Subtle glossy top highlight on the capsule fill
            dl->AddRectFilled(ImVec2(bx + br * 0.5f, by + 1.0f * u),
                              ImVec2(bx + fill_w - br * 0.5f, by + bar_h * 0.42f),
                              IM_COL32(255, 255, 255, 85), br * 0.5f);
        }
    }
}

}  // namespace

void renderKaizoOverlay(const smoap::kaizo::Frame& f) {
    const ImVec2 size = displaySize();
    ImDrawList* dl = ImGui::GetBackgroundDrawList();
    const float unit = uiUnit();

    if (f.darkness > 0.0f) {
        Vec3 chest = f.mario;
        chest.y += kBodyHeight * 0.5f;
        ImVec2 center;
        if (!project(f, chest, size, center)) center = ImVec2(size.x * 0.5f, size.y * 0.5f);
        drawDarkness(dl, center, f.light_radius * size.y, f.darkness * kDarkAlpha, size);
    }
    // After the darkness, so its eyes are never hidden.
    for (int i = f.shadow_count - 1; i >= 0; --i) {
        drawShadow(dl, f, f.shadows[i], i, size);
        drawOffscreenWarning(dl, f, f.shadows[i], size);
    }

    drawKaizoHud(dl, size, unit, f);
    drawKaizoBanner(dl, size, unit, f);
}

#else

void renderKaizoOverlay(const smoap::kaizo::Frame&) {}

#endif  // SMOAP_HAS_DEBUG_RENDERER

}  // namespace smoap::ui
