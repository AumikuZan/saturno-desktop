#version 300 es
precision highp float;

// ============================================================================
// Hypr-LiquidGlass Material Engine — Liquid Chrome & Polished Metal
// ============================================================================
// Reload live with:
//   hyprctl liquidglass reload
// ============================================================================

in vec2 v_uv;

uniform sampler2D u_bgSharp;
uniform sampler2D u_blur0;
uniform sampler2D u_blur1;
uniform sampler2D u_uiTex;
uniform sampler2D u_fieldTex;

uniform vec2  u_fbSize;
uniform vec2  u_fieldUVScale;
uniform vec4  u_clampUV;
uniform vec4  u_boxRect;
uniform int   u_shapeMode;
uniform float u_radius;
uniform float u_roundPower;

uniform float u_bevelPx;
uniform float u_refraction;
uniform float u_dispersion;
uniform float u_frost;
uniform float u_rim;
uniform float u_vibrancy;
uniform float u_tintAlpha;
uniform int   u_material;
uniform float u_grain;
uniform float u_alpha;

layout(location = 0) out vec4 fragColor;
#ifdef USE_MIRROR_OUT
layout(location = 1) out vec4 mirrorColor;
#endif

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

float valueNoise2D(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    float a = hash12(i);
    float b = hash12(i + vec2(1.0, 0.0));
    float c = hash12(i + vec2(0.0, 1.0));
    float d = hash12(i + vec2(1.0, 1.0));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

// Anisotropic brushed metal micro-grooves locked to widget-local physical pixels
void evalBrushedMetal(vec2 fragPx, out vec2 outBrushSlope, out float outMicroRough) {
    vec2 localPx = fragPx - u_boxRect.xy;
    // Rotate slightly (-10 deg) and stretch along X for realistic CNC hairline brushing
    float cs = 0.9848;
    float sn = -0.1736;
    vec2 rotPx = vec2(localPx.x * cs - localPx.y * sn, localPx.x * sn + localPx.y * cs);

    float streak1 = valueNoise2D(vec2(rotPx.x * 0.035, rotPx.y * 1.15));
    float streak2 = valueNoise2D(vec2(rotPx.x * 0.090 + 13.7, rotPx.y * 2.35 + 5.1));
    float groove  = streak1 * 0.65 + streak2 * 0.35;

    float dGrooveY = (valueNoise2D(vec2(rotPx.x * 0.035, rotPx.y * 1.15 + 0.5)) - streak1) * 2.0;
    float dGrooveX = (valueNoise2D(vec2(rotPx.x * 0.035 + 0.5, rotPx.y * 1.15)) - streak1) * 0.45;

    // Transform slope back into screen axes
    outBrushSlope = vec2(dGrooveX * cs + dGrooveY * sn, -dGrooveX * sn + dGrooveY * cs);
    outMicroRough = groove;
}

// Smooth superellipse rounded-box SDF & miter-free normal (matching Shaders.hpp)
void evalRoundedBox(vec2 fragPx, out float outMask, out float outRimProgress, out vec2 outInwardNormal) {
    vec2 center   = u_boxRect.xy + u_boxRect.zw * 0.5;
    vec2 halfSize = u_boxRect.zw * 0.5;
    float r = clamp(u_radius, 0.0, min(halfSize.x, halfSize.y));
    float p = max(u_roundPower, 2.0);

    vec2 rel = fragPx - center;
    vec2 sgn = sign(rel);
    vec2 q   = abs(rel) - (halfSize - vec2(r));

    float dist;
    if (q.x > 0.0 && q.y > 0.0) {
        vec2 qp = pow(q, vec2(p));
        float sumP = qp.x + qp.y;
        float cornerLen = pow(max(sumP, 1e-8), 1.0 / p);
        dist = cornerLen - r;
    } else {
        dist = max(q.x, q.y) - r;
    }

    float rNorm = clamp(max(r, u_bevelPx * 1.35), 1.0, min(halfSize.x, halfSize.y));
    vec2 qNorm  = abs(rel) - (halfSize - vec2(rNorm));
    vec2 gradOut;
    if (qNorm.x > 0.0 && qNorm.y > 0.0) {
        vec2 dCorner = pow(max(qNorm, vec2(1e-4)), vec2(p - 1.0));
        gradOut = normalize(sgn * dCorner);
    } else {
        float diagBlend = smoothstep(-u_bevelPx * 0.85, u_bevelPx * 0.85, qNorm.x - qNorm.y);
        gradOut = normalize(vec2(sgn.x * diagBlend, sgn.y * (1.0 - diagBlend)) + sgn * 1e-4);
    }

    outMask         = clamp(0.5 - dist, 0.0, 1.0);
    outRimProgress  = clamp(-dist / max(u_bevelPx, 1.0), 0.0, 1.0);
    outInwardNormal = -gradOut;
}

// Roughness-aware desktop reflection sampling
vec3 sampleDesktopReflection(vec2 uv, float frostAmt) {
    vec3 sharpCol = texture(u_bgSharp, uv).rgb;
    if (frostAmt <= 0.002)
        return sharpCol;

    vec3 b0 = texture(u_blur0, uv).rgb;
    if (frostAmt <= 0.35) {
        return mix(sharpCol, b0, frostAmt / 0.35);
    }

    vec3 b1 = texture(u_blur1, uv).rgb;
    return mix(b0, b1, clamp((frostAmt - 0.35) / 0.65, 0.0, 1.0));
}

// Procedural HDR Studio Chrome Environment Map
// Hyprland FBO Y increases downward: R.y < 0 is UP (sky/softboxes), R.y > 0 is DOWN (dark studio floor)
vec3 evalStudioChromeEnv(vec3 R, float roughness, float rimProgress) {
    float bandW = mix(0.025, 0.42, roughness * roughness);

    // Classic liquid mercury horizon transition: bright overhead sky -> crisp dark horizon -> mid-ground bounce
    float upMask  = smoothstep(0.08 + bandW, -0.06 - bandW, R.y);
    vec3 darkFloor = vec3(0.045, 0.052, 0.068);
    vec3 skyGrad   = mix(vec3(0.42, 0.47, 0.56), vec3(0.84, 0.90, 0.98), clamp(-R.y * 1.4, 0.0, 1.0));
    vec3 env       = mix(darkFloor, skyGrad, upMask);

    // Signature razor-sharp liquid chrome horizon sheen line
    float horizonLine = exp(-pow((R.y + 0.03) / max(0.03, bandW * 0.55), 2.0));
    env += vec3(0.95, 0.98, 1.0) * horizonLine * mix(0.75, 0.16, roughness);

    // Subtle ground bounce reflection near bottom grazing angles
    float groundBounce = smoothstep(0.32, 0.85, R.y) * 0.16;
    env += vec3(0.18, 0.21, 0.27) * groundBounce;

    // Two angled overhead studio softbox strips
    float stripCoord1 = dot(R.xy, normalize(vec2(0.72, 0.69)));
    float stripCoord2 = dot(R.xy, normalize(vec2(-0.62, 0.78)));
    float stripW = mix(0.055, 0.38, roughness);

    float softbox1 = smoothstep(0.24 + stripW, 0.24 - stripW, abs(stripCoord1 + 0.22)) *
                     smoothstep(0.18, -0.35, R.y);
    float softbox2 = smoothstep(0.18 + stripW, 0.18 - stripW, abs(stripCoord2 - 0.36)) *
                     smoothstep(0.25, -0.30, R.y);

    env += vec3(1.15, 1.20, 1.28) * softbox1 * mix(0.85, 0.25, roughness);
    env += vec3(0.75, 0.82, 0.92) * softbox2 * mix(0.65, 0.20, roughness);

    // Dark bevel reflection trench just inside the outer rim for crisp chrome contrast
    float trench = exp(-pow((rimProgress - 0.22) / 0.13, 2.0));
    env *= mix(1.0, 0.42, trench * (1.0 - roughness * 0.6));

    return env;
}

// Gentle ACES-like filmic tonemap keeping highlights glossy without clipping harshly
vec3 filmicChromeTonemap(vec3 x) {
    const float a = 2.51;
    const float b = 0.03;
    const float c = 2.43;
    const float d = 0.59;
    const float e = 0.14;
    return clamp((x * (a * x + b)) / (x * (c * x + d) + e), 0.0, 1.0);
}

void main() {
    float mask         = 1.0;
    float rimProgress  = 1.0;
    vec2  inwardNormal = vec2(0.0);

    if (u_shapeMode == 0) {
        float uiA     = texture(u_uiTex, v_uv).a;
        vec3  field   = texture(u_fieldTex, v_uv * u_fieldUVScale).xyz;
        float s       = clamp(field.z, 0.0, 1.0);
        float rawMask = smoothstep(0.008, 0.025, uiA);
        float smoothContour = smoothstep(0.35, 0.55, s);
        mask = rawMask * smoothContour;
        if (mask <= 0.001)
            discard;

        rimProgress = clamp((s - 0.46) / 0.52, 0.0, 1.0);
        float gLen  = length(field.xy);
        float gradConfidence = smoothstep(0.004, 0.045, gLen);
        inwardNormal = (field.xy / max(gLen, 1e-4)) * gradConfidence;
    } else {
        evalRoundedBox(gl_FragCoord.xy, mask, rimProgress, inwardNormal);
        if (mask <= 0.001)
            discard;
    }

    // 1. 3D Liquid Chrome Meniscus + Convex Pillow Dome + Brushed Anisotropy
    float bevelCurve = pow(1.0 - rimProgress, 1.55);
    float slope      = bevelCurve * (0.55 + 3.10 * u_refraction);

    vec2 centerVec    = (gl_FragCoord.xy - (u_boxRect.xy + u_boxRect.zw * 0.5)) / max(u_boxRect.zw * 0.5, vec2(1.0));
    vec2 smoothDome2D = clamp(centerVec, vec2(-1.0), vec2(1.0)) * (1.0 - bevelCurve) * (0.14 + 0.24 * u_refraction);

    vec2  brushSlope = vec2(0.0);
    float microRough = 0.5;
    if (u_grain > 0.002) {
        evalBrushedMetal(gl_FragCoord.xy, brushSlope, microRough);
    }

    vec2 combinedSlope2D = -inwardNormal * slope + smoothDome2D + brushSlope * (u_grain * 0.42);
    vec3 N = normalize(vec3(combinedSlope2D, 1.0));
    vec3 V = vec3(0.0, 0.0, 1.0);
    vec3 R = reflect(-V, N);

    float roughness = clamp(u_frost * 0.85 + u_grain * 0.25, 0.02, 0.95);

    // 2. Real Desktop Environment Mirror Reflection
    vec2  screenUV     = gl_FragCoord.xy / u_fbSize;
    vec2  pxToUV       = 1.0 / u_fbSize;
    float reflectScale = u_bevelPx * (1.4 + 3.4 * u_refraction);
    vec2  reflUV       = clamp(screenUV + R.xy * reflectScale * pxToUV, u_clampUV.xy, u_clampUV.zw);

    vec3 desktopRefl = sampleDesktopReflection(reflUV, u_frost);

    // Metallic S-curve contrast on desktop reflection + vibrancy saturation control
    desktopRefl = clamp((desktopRefl - 0.5) * 1.28 + 0.5, 0.0, 1.0);
    desktopRefl = pow(desktopRefl, vec3(0.92));
    float deskLuma = dot(desktopRefl, vec3(0.2126, 0.7152, 0.0722));
    desktopRefl = clamp(mix(vec3(deskLuma), desktopRefl, 0.35 + u_vibrancy * 1.15), 0.0, 1.0);

    // 3. Procedural HDR Studio Chrome Environment Map
    vec3 studioEnv = evalStudioChromeEnv(R, roughness, rimProgress);

    // Combine real desktop mirror (55%) + studio HDR environment (45%)
    vec3 envColor = mix(desktopRefl, studioEnv, 0.45);

    // 4. Conductor Fresnel (Chrome/Silver F0) + Thin-Film PVD Titanium Iridescence
    float NdotV = max(dot(N, V), 0.0);
    vec3  F0    = vec3(0.82, 0.86, 0.92);
    vec3  fresnel = F0 + (vec3(1.0) - F0) * pow(1.0 - NdotV, 5.0);

    // Subtle PVD thin-film interference shift at grazing angles when dispersion > 0
    if (u_dispersion > 0.002) {
        float phase = (1.0 - NdotV) * 3.8 + dot(N.xy, vec2(0.8, -0.6)) * 1.1;
        vec3  pvdTint = 0.5 + 0.5 * cos(6.28318 * (phase + vec3(0.00, 0.14, 0.28)));
        fresnel = mix(fresnel, fresnel * mix(vec3(1.0), pvdTint * 1.25, 0.65), u_dispersion * 0.72);
    }

    vec3 metalBody = envColor * fresnel;

    // 5. Smoked Chrome / Gunmetal Tinting & Dark-Mode Legibility Balance
    // Keep interior calm enough for white AGS icons/text while keeping metallic depth
    float smokedDarken = mix(0.62, 0.24, clamp(u_tintAlpha * 2.0, 0.0, 1.0));
    float interiorWeight = mix(1.0, smokedDarken, smoothstep(0.05, 0.65, rimProgress));
    vec3  gunmetalTint   = vec3(0.08, 0.10, 0.13);
    metalBody = mix(metalBody * interiorWeight, gunmetalTint, clamp(u_tintAlpha * 1.15, 0.0, 0.68) * smoothstep(0.0, 0.5, rimProgress));

    // Subtle brushed-metal micro-contrast modulation
    if (u_grain > 0.002) {
        metalBody *= mix(1.0, 0.88 + 0.24 * microRough, u_grain * 0.75);
    }

    // 6. Anisotropic Specular Glints & Crisp Chrome Rim
    vec2 outward2D     = -inwardNormal;
    vec2 lightDirMain = normalize(vec2(-0.60, -0.80));
    vec2 lightDirSub  = normalize(vec2( 0.55,  0.83));

    float dirMain = max(dot(outward2D, lightDirMain), 0.0);
    float dirSub  = max(dot(outward2D, lightDirSub),  0.0);

    float specPower = mix(28.0, 4.5, roughness);
    float lobeMain  = pow(dirMain, specPower);
    float lobeSub   = pow(dirSub,  specPower * 1.25) * 0.55;

    float bevelGlint   = pow(1.0 - rimProgress, 2.4) * (lobeMain * 1.25 + lobeSub);
    float crispRimBand = exp(-rimProgress * 9.5);
    float rimGlint     = crispRimBand * (0.28 + 0.95 * (pow(dirMain, 2.2) + pow(dirSub, 2.6) * 0.65));

    vec3 specColor = vec3(0.96, 0.98, 1.0);
    if (u_dispersion > 0.002) {
        vec3 glintTint = 0.5 + 0.5 * cos(6.28318 * (dirMain * 0.6 + vec3(0.0, 0.12, 0.25)));
        specColor = mix(specColor, mix(vec3(1.0), glintTint, 0.45), u_dispersion * 0.5);
    }

    vec3 hdrCol = metalBody + specColor * (bevelGlint * 0.85 + rimGlint * 1.05) * u_rim;

    // Filmic tonemap so interior stays legible while chrome edges pop cleanly
    vec3 col = filmicChromeTonemap(hdrCol);

    float outA = clamp(mask * u_alpha, 0.0, 1.0);
    vec4  finalOut = vec4(col * outA, outA);

    fragColor = finalOut;
#ifdef USE_MIRROR_OUT
    mirrorColor = finalOut;
#endif
}
