#pragma once

namespace DockFxShaders {

inline constexpr const char* DOCKFX_VERT_SRC = R"glsl(#version 300 es
precision highp float;

layout(location = 0) in vec2 a_uv;

uniform vec4  u_winRect;       // (x, y, w, h) in FBO pixels
uniform vec4  u_iconRect;      // (x, y, w, h) in FBO pixels
uniform vec2  u_fbSize;        // (fbW, fbH) in FBO pixels
uniform float u_progress;      // class-eased progress: 0.0 = full window, 1.0 = tucked into dock icon
uniform float u_rawT;          // raw normalized elapsed time [0, 1]
uniform int   u_style;         // 0=genie, 1=scale, 2=suction, 3=fold, 4=elastic, 5=beam
uniform int   u_edge;          // 0=bottom, 1=top, 2=left, 3=right
uniform float u_isOut;         // 1.0 = OUT (minimize/stash), 0.0 = IN (open/restore)
uniform float u_curveStrength; // 0.0 .. 1.0
uniform vec4  u_animParams;    // per-class custom parameters (param0..param3)

out vec2  v_uv;
out float v_alpha;
out float v_bend;
out float v_shade;

float easeInOutCubic(float t) {
    return t < 0.5 ? 4.0 * t * t * t : 1.0 - pow(-2.0 * t + 2.0, 3.0) * 0.5;
}

float easeOutQuart(float t) {
    float inv = 1.0 - t;
    return 1.0 - inv * inv * inv * inv;
}

float easeOutCubic(float t) {
    float inv = 1.0 - t;
    return 1.0 - inv * inv * inv;
}

float hermite(float t) {
    float x = clamp(t, 0.0, 1.0);
    return x * x * (3.0 - 2.0 * x);
}

void main() {
    v_uv    = a_uv;
    v_alpha = 1.0;
    v_bend  = 0.0;
    v_shade = 1.0;

    // Normalize coordinates so `along = 0` is the dock-side edge and `along = 1` is the far edge.
    float along  = 0.0;
    float across = 0.0;
    float winA0, winA1, winC0, winC1;
    float icoA0, icoA1, icoC0, icoC1;
    bool  isHorizEdge = (u_edge == 0 || u_edge == 1);

    if (u_edge == 0) { // BOTTOM
        along  = 1.0 - a_uv.y;
        across = a_uv.x;
        winA0  = u_winRect.y + u_winRect.w;
        winA1  = u_winRect.y;
        icoA0  = u_iconRect.y + u_iconRect.w;
        icoA1  = u_iconRect.y;
        winC0  = u_winRect.x;
        winC1  = u_winRect.x + u_winRect.z;
        icoC0  = u_iconRect.x;
        icoC1  = u_iconRect.x + u_iconRect.z;
    } else if (u_edge == 1) { // TOP
        along  = a_uv.y;
        across = a_uv.x;
        winA0  = u_winRect.y;
        winA1  = u_winRect.y + u_winRect.w;
        icoA0  = u_iconRect.y;
        icoA1  = u_iconRect.y + u_iconRect.w;
        winC0  = u_winRect.x;
        winC1  = u_winRect.x + u_winRect.z;
        icoC0  = u_iconRect.x;
        icoC1  = u_iconRect.x + u_iconRect.z;
    } else if (u_edge == 2) { // LEFT
        along  = a_uv.x;
        across = a_uv.y;
        winA0  = u_winRect.x;
        winA1  = u_winRect.x + u_winRect.z;
        icoA0  = u_iconRect.x;
        icoA1  = u_iconRect.x + u_iconRect.z;
        winC0  = u_winRect.y;
        winC1  = u_winRect.y + u_winRect.w;
        icoC0  = u_iconRect.y;
        icoC1  = u_iconRect.y + u_iconRect.w;
    } else { // RIGHT
        along  = 1.0 - a_uv.x;
        across = a_uv.y;
        winA0  = u_winRect.x + u_winRect.z;
        winA1  = u_winRect.x;
        icoA0  = u_iconRect.x + u_iconRect.z;
        icoA1  = u_iconRect.x;
        winC0  = u_winRect.y;
        winC1  = u_winRect.y + u_winRect.w;
        icoC0  = u_iconRect.y;
        icoC1  = u_iconRect.y + u_iconRect.w;
    }

    float rawP = clamp(u_rawT, 0.0, 1.0);
    float p    = u_progress;

    float posAlong  = mix(winA0, winA1, along);
    float posCross  = mix(winC0, winC1, across);

    if (u_style == 0) {
        // GENIE (Magic Lamp): curved funnel pinch + staggered glide toward icon
        float pc     = clamp(p, 0.0, 1.0);
        float pPinch = smoothstep(0.0, 0.58, pc);
        float pSlide = smoothstep(0.12, 1.0, pc);

        // Dock-side vertices glide earlier; far vertices follow through the curved neck
        float localSlide = clamp((pSlide * 1.28) - along * 0.28, 0.0, 1.0);
        localSlide = hermite(localSlide);

        // Funnel curve: strong S-curve neck near the dock edge when sliding in/out
        float neckProfile = mix(1.0, hermite(1.0 - along * 0.92), u_curveStrength);
        float funnelT = clamp(pPinch * (0.35 + 0.85 * neckProfile) + localSlide * 0.45, 0.0, 1.0);
        funnelT = hermite(funnelT);

        float targetA = mix(icoA0, icoA1, along);
        float targetC = mix(icoC0, icoC1, across);

        posAlong = mix(mix(winA0, winA1, along), targetA, localSlide);
        posCross = mix(mix(winC0, winC1, across), targetC, funnelT);

        v_bend  = sin(3.14159265 * pc) * (1.0 - abs(2.0 * along - 1.0));
        v_alpha = 1.0 - smoothstep(0.84, 1.0, pc);
    } else if (u_style == 1) {
        // SCALE: crisp spring pop-in / cubic scale-out
        float scaleP = clamp(p, 0.0, 1.0);
        if (u_isOut < 0.5) {
            float openT  = rawP;
            float settle = smoothstep(1.0, 0.78, openT);
            float spring = 1.0 - exp(-openT * 6.2) * cos(openT * 8.2) * settle;
            scaleP = clamp(1.0 - spring, -0.035 * settle, 1.0);
        }
        float targetA = mix(icoA0, icoA1, along);
        float targetC = mix(icoC0, icoC1, across);
        posAlong = mix(winA0, winA1, along) * (1.0 - scaleP) + targetA * scaleP;
        posCross = mix(winC0, winC1, across) * (1.0 - scaleP) + targetC * scaleP;
        v_bend   = sin(3.14159265 * clamp(scaleP, 0.0, 1.0)) * 0.35;
        v_alpha  = 1.0 - smoothstep(0.82, 1.0, clamp(p, 0.0, 1.0));
    } else if (u_style == 2) {
        // SUCTION: asymmetric vortex pull anchored by proximity to icon center
        float pc = clamp(p, 0.0, 1.0);
        float icoMidC = 0.5 * (icoC0 + icoC1);
        float winSpanC = max(abs(winC1 - winC0), 1.0);
        float cornerBias = clamp(abs(mix(winC0, winC1, across) - icoMidC) / winSpanC, 0.0, 1.0);
        float lead = clamp(pc * (1.35 - 0.25 * cornerBias) - along * 0.28, 0.0, 1.0);
        lead = hermite(lead);

        float crossPull = hermite(clamp(pc * 1.15 - along * 0.30 * u_curveStrength, 0.0, 1.0));
        float targetA = mix(icoA0, icoA1, along);
        float targetC = mix(icoC0, icoC1, across);

        posAlong = mix(mix(winA0, winA1, along), targetA, lead);
        posCross = mix(mix(winC0, winC1, across), targetC, crossPull);
        v_bend   = sin(3.14159265 * pc) * (0.65 + 0.35 * (1.0 - along));
        v_alpha  = 1.0 - smoothstep(0.84, 1.0, pc);
    } else if (u_style == 3) {
        // FOLD: 3D perspective tilt + parabolic arc into dock icon
        float pc    = clamp(p, 0.0, 1.0);
        float spanA = clamp(winA1 - winA0, -680.0, 680.0);
        float arc   = sin(3.14159265 * pc) * 0.14 * spanA * (1.0 - along * 0.5);
        float depth = sin(3.14159265 * pc) * along * 0.42 * u_curveStrength;
        float persp = 1.0 / (1.0 + depth);

        float targetA = mix(icoA0, icoA1, along);
        float targetC = mix(icoC0, icoC1, across);
        float midC    = 0.5 * (mix(winC0, winC1, 0.5) + 0.5 * (icoC0 + icoC1));

        float baseA = mix(mix(winA0, winA1, along), targetA, hermite(pc)) + arc;
        float baseC = mix(mix(winC0, winC1, across), targetC, hermite(smoothstep(0.08, 1.0, pc)));
        posAlong = baseA;
        posCross = midC + (baseC - midC) * persp;

        v_shade = clamp(1.0 - depth * 0.38, 0.72, 1.0);
        v_bend  = sin(3.14159265 * pc) * (1.0 - along * 0.5);
        v_alpha = 1.0 - smoothstep(0.83, 1.0, pc);
    } else if (u_style == 4) {
        // ELASTIC: ribbon squash-and-stretch along dock axis with crisp endpoint lock
        float pc = clamp(p, 0.0, 1.0);
        float stretch = max(0.05, u_animParams.x > 0.01 ? u_animParams.x : 0.22) * (0.4 + 0.6 * u_curveStrength);
        float lagA = clamp(pc * (1.0 + stretch) - along * stretch, 0.0, 1.0);
        float crossP = hermite(smoothstep(0.10, 0.92, pc));

        // Slight inward waist pinch mid-flight for fluid ribbon feel
        float waist = sin(3.14159265 * pc) * (1.0 - abs(2.0 * along - 1.0)) * 0.18 * u_curveStrength;
        float targetA = mix(icoA0, icoA1, along);
        float targetC = mix(icoC0, icoC1, across);
        float baseC   = mix(mix(winC0, winC1, across), targetC, crossP);
        float centerC = 0.5 * (icoC0 + icoC1);

        posAlong = mix(mix(winA0, winA1, along), targetA, hermite(lagA));
        posCross = mix(baseC, centerC, waist);

        // Preserve mild overshoot only from C++ evalProgress when opening
        if (u_isOut < 0.5 && p < 0.0) {
            float over = -p;
            posAlong -= (winA1 - winA0) * (along - 0.5) * over * 0.7;
            posCross -= (winC1 - winC0) * (across - 0.5) * over * 0.7;
        }
        v_bend  = sin(3.14159265 * pc) * (0.75 + 0.25 * (1.0 - along));
        v_alpha = 1.0 - smoothstep(0.84, 1.0, pc);
    } else {
        // BEAM (style == 5): rapid cross-axis compression to luminous beam then zip into icon
        float pc         = clamp(p, 0.0, 1.0);
        float pinchPhase = clamp(u_animParams.x > 0.05 ? u_animParams.x : 0.55, 0.25, 0.85);
        float glowBoost  = max(0.0, u_animParams.y);

        float beamT = hermite(clamp(pc / pinchPhase, 0.0, 1.0));
        float zipT  = hermite(clamp((pc - pinchPhase * 0.45) / (1.0 - pinchPhase * 0.45), 0.0, 1.0));

        float targetA = mix(icoA0, icoA1, along);
        float targetC = mix(icoC0, icoC1, across);

        // First compress cross-axis to a tight beam aligned with icon center, then zip along primary axis
        float beamC = mix(icoC0, icoC1, 0.35 + 0.30 * across);
        float midCross = mix(mix(winC0, winC1, across), beamC, beamT);
        posCross = mix(midCross, targetC, zipT);
        posAlong = mix(mix(winA0, winA1, along), targetA, zipT);

        v_bend  = sin(3.14159265 * pc) * (1.0 + glowBoost);
        v_alpha = 1.0 - smoothstep(0.86, 1.0, pc);
    }

    vec2 px  = isHorizEdge ? vec2(posCross, posAlong) : vec2(posAlong, posCross);
    vec2 ndc = (px / u_fbSize) * 2.0 - 1.0;
    gl_Position = vec4(ndc, 0.0, 1.0);
}
)glsl";

inline constexpr const char* DOCKFX_FRAG_SRC = R"glsl(#version 300 es
precision highp float;

in vec2  v_uv;
in float v_alpha;
in float v_bend;
in float v_shade;

uniform sampler2D u_tex;
uniform float     u_sheen;
uniform vec4      u_animParams;

layout(location = 0) out vec4 fragColor;

void main() {
    vec4 col = texture(u_tex, v_uv);
    col.rgb *= v_shade;
    col.rgb += vec3(0.95, 0.97, 1.0) * (u_sheen * 0.22 * v_bend * col.a);
    col *= v_alpha;
    fragColor = col;
}
)glsl";

inline constexpr const char* DOCKFX_FRAG_MIRROR_SRC = R"glsl(#version 300 es
precision highp float;

in vec2  v_uv;
in float v_alpha;
in float v_bend;
in float v_shade;

uniform sampler2D u_tex;
uniform float     u_sheen;
uniform vec4      u_animParams;

layout(location = 0) out vec4 fragColor;
layout(location = 1) out vec4 fragColorMirror;

void main() {
    vec4 col = texture(u_tex, v_uv);
    col.rgb *= v_shade;
    col.rgb += vec3(0.95, 0.97, 1.0) * (u_sheen * 0.22 * v_bend * col.a);
    col *= v_alpha;
    fragColor = col;
    fragColorMirror = col;
}
)glsl";

} // namespace DockFxShaders
