#pragma once

namespace LiquidGlassShaders {

// Universal ROI Vertex Shader:
// Maps a_pos in [0,1]^2 -> pixel coords in u_dstRect -> FBO NDC [-1,1]^2,
// matching Hyprland's top-left FBO convention (gl_FragCoord.xy == pixel pos).
inline constexpr const char* QUAD_VERT_SRC = R"glsl(#version 300 es
precision highp float;

layout(location = 0) in vec2 a_pos;

uniform vec4 u_dstRect;    // (x, y, w, h) in target FBO pixels
uniform vec2 u_dstFbSize;  // (fbW, fbH) in target FBO pixels
uniform vec4 u_srcUVRect;  // (u0, v0, uw, vh)

out vec2 v_uv;

void main() {
    vec2 px = u_dstRect.xy + a_pos * u_dstRect.zw;
    vec2 ndc = (px / u_dstFbSize) * 2.0 - 1.0;
    gl_Position = vec4(ndc, 0.0, 1.0);
    v_uv = u_srcUVRect.xy + a_pos * u_srcUVRect.zw;
}
)glsl";

// Dual-Kawase 5-tap Downsample Shader (clamped to valid copyBox UV region)
inline constexpr const char* KAWASE_DOWN_FRAG_SRC = R"glsl(#version 300 es
precision highp float;

in vec2 v_uv;
uniform sampler2D u_tex;
uniform vec2 u_halfPixel;
uniform vec4 u_clampUV; // (minU, minV, maxU, maxV)

layout(location = 0) out vec4 fragColor;

vec4 sampleClamped(vec2 uv) {
    return texture(u_tex, clamp(uv, u_clampUV.xy, u_clampUV.zw));
}

void main() {
    vec2 hp = u_halfPixel * 1.15; // contiguous gap-free downsample kernel (zero temporal flicker)
    vec4 sum = sampleClamped(v_uv) * 4.0;
    sum += sampleClamped(v_uv + vec2(-hp.x, -hp.y));
    sum += sampleClamped(v_uv + vec2( hp.x, -hp.y));
    sum += sampleClamped(v_uv + vec2(-hp.x,  hp.y));
    sum += sampleClamped(v_uv + vec2( hp.x,  hp.y));
    fragColor = sum * 0.125;
}
)glsl";

// Dual-Kawase 8-tap Tent Upsample Shader with contiguous footprint
inline constexpr const char* KAWASE_UP_FRAG_SRC = R"glsl(#version 300 es
precision highp float;

in vec2 v_uv;
uniform sampler2D u_tex;
uniform vec2 u_halfPixel;
uniform vec4 u_clampUV;

layout(location = 0) out vec4 fragColor;

vec4 sampleClamped(vec2 uv) {
    return texture(u_tex, clamp(uv, u_clampUV.xy, u_clampUV.zw));
}

void main() {
    vec2 hp = u_halfPixel * 1.25; // contiguous tent upsample spread for flicker-free creamy blur
    vec4 sum = vec4(0.0);
    sum += sampleClamped(v_uv + vec2(-hp.x * 2.0, 0.0));
    sum += sampleClamped(v_uv + vec2( hp.x * 2.0, 0.0));
    sum += sampleClamped(v_uv + vec2(0.0, -hp.y * 2.0));
    sum += sampleClamped(v_uv + vec2(0.0,  hp.y * 2.0));
    sum += sampleClamped(v_uv + vec2(-hp.x, -hp.y)) * 2.0;
    sum += sampleClamped(v_uv + vec2( hp.x, -hp.y)) * 2.0;
    sum += sampleClamped(v_uv + vec2(-hp.x,  hp.y)) * 2.0;
    sum += sampleClamped(v_uv + vec2( hp.x,  hp.y)) * 2.0;
    fragColor = sum / 12.0;
}
)glsl";

// Separable Pass 1 (Horizontal): Native 1:1 pixel-stride smooth silhouette + exact d/dx derivative
inline constexpr const char* FIELD_H_FRAG_SRC = R"glsl(#version 300 es
precision highp float;

in vec2 v_uv;
uniform sampler2D u_uiTex;
uniform float u_texelStepX;
uniform float u_radiusHalfPx;

layout(location = 0) out vec4 fragColor;

float readMask(vec2 uv) {
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0)
        return 0.0;
    return smoothstep(0.008, 0.025, texture(u_uiTex, uv).a);
}

void main() {
    float R = max(u_radiusHalfPx, 3.0);
    float sigma = R * 0.46;
    float invSigma2 = 1.0 / (sigma * sigma);
    float inv2Sigma2 = 0.5 * invSigma2;

    float sumVal = 0.0;
    float sumWeight = 0.0;
    float sumDerivX = 0.0;

    // 9-tap bilinear kernel (HALF_TAPS = 4) at 0.5x RGBA16F (~31% less GPU cost, identical bevel smoothness)
    const int HALF_TAPS = 4;
    float tapStride = R / float(HALF_TAPS);

    for (int i = -HALF_TAPS; i <= HALF_TAPS; ++i) {
        float dx = float(i) * tapStride;
        float w = exp(-(dx * dx) * inv2Sigma2);
        float m = readMask(v_uv + vec2(dx * u_texelStepX, 0.0));
        sumVal += w * m;
        sumWeight += w;
        sumDerivX += (dx * invSigma2) * w * m;
    }

    float normVal = sumVal / max(sumWeight, 1e-5);
    float normDerivX = sumDerivX / max(sumWeight, 1e-5);
    fragColor = vec4(normVal, normDerivX, 0.0, 1.0);
}
)glsl";

// Separable Pass 2 (Vertical): Outputs (Gx, Gy, S, 1.0) into RGBA16F
inline constexpr const char* FIELD_V_FRAG_SRC = R"glsl(#version 300 es
precision highp float;

in vec2 v_uv;
uniform sampler2D u_tempFieldTex;
uniform vec2 u_tempUVScale;
uniform float u_texelStepY;
uniform float u_radiusHalfPx;

layout(location = 0) out vec4 fragColor;

vec2 readTemp(vec2 uv) {
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0)
        return vec2(0.0);
    return texture(u_tempFieldTex, uv * u_tempUVScale).xy;
}

void main() {
    float R = max(u_radiusHalfPx, 2.5);
    float sigma = R * 0.46;
    float invSigma2 = 1.0 / (sigma * sigma);
    float inv2Sigma2 = 0.5 * invSigma2;

    float sumS = 0.0;
    float sumGx = 0.0;
    float sumGy = 0.0;
    float sumWeight = 0.0;

    const int HALF_TAPS = 4;
    float tapStride = R / float(HALF_TAPS);

    for (int j = -HALF_TAPS; j <= HALF_TAPS; ++j) {
        float dy = float(j) * tapStride;
        float w = exp(-(dy * dy) * inv2Sigma2);
        vec2 h = readTemp(v_uv + vec2(0.0, dy * u_texelStepY));
        sumS += w * h.x;
        sumGx += w * h.y;
        sumGy += (dy * invSigma2) * w * h.x;
        sumWeight += w;
    }

    float invW = 1.0 / max(sumWeight, 1e-5);
    fragColor = vec4(sumGx * invW, sumGy * invW, sumS * invW, 1.0);
}
)glsl";

// Final Physical Liquid Glass Composite Shader (Deep Frost + Snell 3D Meniscus + RGB Dispersion + Rim)
inline constexpr const char* LIQUID_GLASS_FRAG_BODY = R"glsl(
precision highp float;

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
uniform float u_contrast;
uniform float u_tintAlpha;
uniform vec3  u_tintColor;
uniform int   u_material;  // 0 = Liquid Glass, 1 = Mineral (Quartz/Obsidian/Jade)
uniform float u_grain;     // [0..1] mineral crystalline facet & vein strength
uniform float u_alpha;

layout(location = 0) out vec4 fragColor;
#ifdef USE_MIRROR_OUT
layout(location = 1) out vec4 mirrorColor;
#endif

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

// Evaluates Voronoi crystalline micro-facets, mineral ridge veins, and mica specular flakes
void evalMineralCrystal(vec2 fragPx, out vec2 outFacetNormal, out float outVeinMask, out float outMicaFlake) {
    // Scale coordinates to widget-local physical pixels so crystal facets lock onto the window
    vec2 localPx = fragPx - u_boxRect.xy;
    vec2 uvCell = localPx / 26.0;
    vec2 iCell = floor(uvCell);
    vec2 fCell = fract(uvCell);

    float d1 = 8.0;
    float d2 = 8.0;
    vec2 bestVec = vec2(0.0);
    vec2 bestId = vec2(0.0);

    for (int y = -1; y <= 1; ++y) {
        for (int x = -1; x <= 1; ++x) {
            vec2 neighbor = vec2(float(x), float(y));
            vec2 rnd = hash22(iCell + neighbor);
            vec2 pt = neighbor + 0.15 + 0.70 * rnd - fCell;
            float dist = length(pt);
            if (dist < d1) {
                d2 = d1;
                d1 = dist;
                bestVec = pt;
                bestId = iCell + neighbor;
            } else if (dist < d2) {
                d2 = dist;
            }
        }
    }

    // Smoothly attenuate cellTilt across Voronoi cell boundaries so facet normals never snap with hard cuts
    vec2 cellTilt = (hash22(bestId + vec2(17.3, 41.9)) - 0.5) * 2.0;
    float ridgeDist = max(0.0, d2 - d1);
    float smoothCell = smoothstep(0.0, 0.24, ridgeDist);
    outVeinMask = exp(-ridgeDist * 9.5);
    outFacetNormal = normalize(cellTilt * smoothCell * 0.70 - bestVec * 0.90 + vec2(1e-4));

    // Secondary fine grain for mica micro-flakes
    vec2 fineGrid = floor(localPx / 4.0);
    vec2 flakeRnd = hash22(fineGrid);
    outMicaFlake = step(0.80, flakeRnd.x) * pow(flakeRnd.y, 1.8);
}

void evalRoundedBox(vec2 fragPx, out float outMask, out float outRimProgress, out vec2 outInwardNormal) {
    vec2 center = u_boxRect.xy + u_boxRect.zw * 0.5;
    vec2 halfSize = u_boxRect.zw * 0.5;
    float r = clamp(u_radius, 0.0, min(halfSize.x, halfSize.y));
    float p = max(u_roundPower, 2.0);

    vec2 rel = fragPx - center;
    vec2 sgn = sign(rel);
    vec2 q = abs(rel) - (halfSize - vec2(r));

    float dist;
    if (q.x > 0.0 && q.y > 0.0) {
        vec2 qp = pow(q, vec2(p));
        float sumP = qp.x + qp.y;
        float cornerLen = pow(max(sumP, 1e-8), 1.0 / p);
        dist = cornerLen - r;
    } else {
        dist = max(q.x, q.y) - r;
    }

    // Smooth normal calculation using expanded inner radius so corners never produce 90-degree square miter cuts
    float rNorm = clamp(max(r, u_bevelPx * 1.35), 1.0, min(halfSize.x, halfSize.y));
    vec2 qNorm = abs(rel) - (halfSize - vec2(rNorm));
    vec2 gradOut;
    if (qNorm.x > 0.0 && qNorm.y > 0.0) {
        vec2 dCorner = pow(max(qNorm, vec2(1e-4)), vec2(p - 1.0));
        gradOut = normalize(sgn * dCorner);
    } else {
        float diagBlend = smoothstep(-u_bevelPx * 0.85, u_bevelPx * 0.85, qNorm.x - qNorm.y);
        gradOut = normalize(vec2(sgn.x * diagBlend, sgn.y * (1.0 - diagBlend)) + sgn * 1e-4);
    }

    outMask = clamp(0.5 - dist, 0.0, 1.0);
    outRimProgress = clamp(-dist / max(u_bevelPx, 1.0), 0.0, 1.0);
    outInwardNormal = -gradOut;
}

vec3 sampleFrostPyramid(vec2 uv, float frostAmt) {
    vec3 sharpCol = texture(u_bgSharp, uv).rgb;
    if (frostAmt <= 0.002)
        return sharpCol;

    vec3 b0 = texture(u_blur0, uv).rgb;
    if (frostAmt <= 0.18) {
        return mix(sharpCol, b0, frostAmt / 0.18);
    }

    vec3 b1 = texture(u_blur1, uv).rgb; // ultra-deep multi-pass frosted kawase
    return mix(b0, b1, clamp((frostAmt - 0.18) / 0.45, 0.0, 1.0));
}

void main() {
    float mask = 1.0;
    float rimProgress = 1.0;
    vec2 inwardNormal = vec2(0.0);

    if (u_shapeMode == 0) {
        float uiA = texture(u_uiTex, v_uv).a;
        vec3 field = texture(u_fieldTex, v_uv * u_fieldUVScale).xyz;
        float s = clamp(field.z, 0.0, 1.0);
        float rawMask = smoothstep(0.008, 0.025, uiA);
        float smoothContour = smoothstep(0.35, 0.55, s);
        mask = rawMask * smoothContour;
        if (mask <= 0.001)
            discard;

        rimProgress = clamp((s - 0.46) / 0.52, 0.0, 1.0);
        float gLen = length(field.xy);
        // Smoothly attenuate normal where separable Gaussian gradient approaches zero to eliminate square axis cuts
        float gradConfidence = smoothstep(0.004, 0.045, gLen);
        inwardNormal = (field.xy / max(gLen, 1e-4)) * gradConfidence;
    } else {
        evalRoundedBox(gl_FragCoord.xy, mask, rimProgress, inwardNormal);
        if (mask <= 0.001)
            discard;
    }

    // Meniscus profile: wide curved optical lens rim + smooth analytic interior dome
    float bevelCurve = pow(1.0 - rimProgress, 1.75);
    float slope = bevelCurve * (0.45 + 3.15 * u_refraction);
    vec2 centerVec = (gl_FragCoord.xy - (u_boxRect.xy + u_boxRect.zw * 0.5)) / max(u_boxRect.zw * 0.5, vec2(1.0));
    vec2 smoothDome2D = clamp(centerVec, vec2(-1.0), vec2(1.0)) * (1.0 - bevelCurve) * 0.18 * u_refraction;

    vec2 facetNormal = vec2(0.0);
    float veinMask = 0.0;
    float micaFlake = 0.0;
    float grainStrength = (u_material == 1) ? max(0.35, u_grain) : 0.0;

    if (grainStrength > 0.001) {
        evalMineralCrystal(gl_FragCoord.xy, facetNormal, veinMask, micaFlake);
    }

    // 3D outward normal of convex glass lens + mineral crystalline facets
    vec2 combinedSlope2D = -inwardNormal * slope + smoothDome2D + facetNormal * grainStrength * (0.65 + 1.45 * u_refraction);
    vec3 N = normalize(vec3(combinedSlope2D, 1.0));
    vec3 I = vec3(0.0, 0.0, -1.0);

    // Physical Snell's Law refraction with pronounced prism / birefringent dispersion
    float baseIOR = (u_material == 1) ? 1.66 : 1.52;
    float dispDelta = u_dispersion * ((u_material == 1) ? 0.44 : 0.32);

    vec2 refrR = refract(I, N, 1.0 / max(1.05, baseIOR - dispDelta)).xy;
    vec2 refrG = refract(I, N, 1.0 / baseIOR).xy;
    vec2 refrB = refract(I, N, 1.0 / (baseIOR + dispDelta)).xy;

    vec2 screenUV = gl_FragCoord.xy / u_fbSize;
    vec2 pxToUV = 1.0 / u_fbSize;
    // Scale lens displacement thickness with both refraction and frost so deformation remains strong at high blur
    float lensThicknessPx = u_bevelPx * (1.25 + 3.10 * u_refraction) * (1.0 + 0.85 * u_frost);

    vec2 uvR = clamp(screenUV + refrR * lensThicknessPx * pxToUV, u_clampUV.xy, u_clampUV.zw);
    vec2 uvG = clamp(screenUV + refrG * lensThicknessPx * pxToUV, u_clampUV.xy, u_clampUV.zw);
    vec2 uvB = clamp(screenUV + refrB * lensThicknessPx * pxToUV, u_clampUV.xy, u_clampUV.zw);

    // =========================================================================
    // LAYERED OPTICAL ENGINE (Fast-Path Interior + Full Snell Bevel -> Blur -> Beer-Lambert -> Top Fresnel)
    // =========================================================================
    float meniscusLens = clamp(bevelCurve * 0.92 + veinMask * grainStrength * 0.72, 0.0, 0.92);
    float topBlurOpacity = (u_frost > 0.002)
        ? clamp(pow(u_frost, 0.72) * 1.12 * (1.0 - meniscusLens * 0.88), 0.0, 1.0)
        : 0.0;

    vec3 col;
    vec3 meniscusCaustic = vec3(0.0);

    // Fast path: in the fully frosted flat interior, skip all 3 full-res u_bgSharp reads completely!
    if (u_frost > 0.002 && topBlurOpacity >= 0.995 && meniscusLens < 0.005) {
        float deepMix = clamp((u_frost - 0.10) / 0.90, 0.0, 1.0);
        vec3 b0 = texture(u_blur0, uvG).rgb;
        vec3 b1 = texture(u_blur1, uvG).rgb;
        col = mix(b0, b1, deepMix);
    } else {
        // LAYER 1 (Pure Background Optical Math): 1-tap in flat interior, full 3-tap RGB dispersion on bevel
        vec3 layerDeformed;
        if (bevelCurve < 0.005 && grainStrength < 0.001) {
            layerDeformed = texture(u_bgSharp, uvG).rgb;
        } else {
            layerDeformed.r = texture(u_bgSharp, uvR).r;
            layerDeformed.g = texture(u_bgSharp, uvG).g;
            layerDeformed.b = texture(u_bgSharp, uvB).b;
        }

        // LAYER 2 (Frosted Diffusion Pyramid): 5-octave kawase blur preserving the curved meniscus window
        col = layerDeformed;
        if (u_frost > 0.002) {
            float deepMix = clamp((u_frost - 0.10) / 0.90, 0.0, 1.0);
            vec3 b0 = texture(u_blur0, uvG).rgb;
            vec3 b1 = texture(u_blur1, uvG).rgb;
            vec3 layerTopBlur = mix(b0, b1, deepMix);
            col = mix(layerDeformed, layerTopBlur, topBlurOpacity);
            meniscusCaustic = (layerDeformed - b0) * meniscusLens * (0.78 + 0.65 * u_refraction);
        }
    }

    // Save local scene color so top-layer reflections subtly adapt their tint to what's behind
    vec3 localScene = col;

    // LAYER 3 (Physical Beer-Lambert Optical Glass Absorption):
    // Real colored glass is a subtractive filter: C_out = C_in * exp(-sigma * depth).
    // Applied before contrast, and contrast pivots around the transmitted tint midpoint
    // so low contrast softens dynamic range without turning colored glass into flat gray.
    vec3 contrastPivot = vec3(0.5);
    if (u_tintAlpha > 0.001) {
        vec3 absorbCoeff = -log(max(u_tintColor, vec3(0.04)));
        float opticalDepth = 1.0 + clamp(bevelCurve, 0.0, 1.0) * 1.15;
        vec3 baseTrans = exp(-absorbCoeff * (u_tintAlpha * 2.4));
        vec3 transmittance = exp(-absorbCoeff * (u_tintAlpha * 2.4) * opticalDepth);
        col *= transmittance;
        contrastPivot = 0.5 * baseTrans;
    }

    // LAYER 4 (Contrast & Vibrancy): User-adjustable optical contrast + chroma boost
    col = clamp((col - contrastPivot) * u_contrast + contrastPivot, 0.0, 1.0);
    float luma = dot(col, vec3(0.2126, 0.7152, 0.0722));
    col = clamp(mix(vec3(luma), col, 1.0 + u_vibrancy * 0.95), 0.0, 1.0);

    // LAYER 5 (TOP OPTICAL REFLECTIONS & FRESNEL SPECULAR): Rendered ON TOP of the filtered glass.
    // Dielectric surface reflections stay crisp and glassy with subtle ambient scene tint.
    vec3 localReflTint = mix(vec3(0.98, 0.99, 1.0), clamp(localScene * 1.35 + 0.22, 0.0, 1.0), 0.30);
    col = clamp(col + meniscusCaustic * mix(vec3(1.0), localReflTint, 0.30), 0.0, 1.0);

    // Mineral Mode (u_material == 1): 3D Voronoi crystalline facet shading, quartz veins & mica flakes ON TOP
    if (u_material == 1) {
        float opticalDepth = smoothstep(0.0, 0.85, rimProgress);
        vec3 mineralAbsorb = mix(vec3(0.96, 0.99, 1.0), vec3(0.70, 0.84, 0.96), opticalDepth * grainStrength * 0.65);
        col *= mineralAbsorb;

        vec2 lightFacet = normalize(vec2(-0.58, -0.81));
        float facetDot = dot(facetNormal, lightFacet);
        col *= 1.0 + facetDot * grainStrength * 0.28;

        float facetHighlight = pow(max(facetDot, 0.0), 2.2);
        float veinGlow = veinMask * (0.30 + 0.48 * facetHighlight) * grainStrength;
        float flakeSparkle = micaFlake * (0.38 + 0.85 * bevelCurve) * grainStrength * max(0.35, u_rim);
        col = clamp(col + localReflTint * (veinGlow + facetHighlight * grainStrength * 0.16 + flakeSparkle * 0.75), 0.0, 1.0);
    }

    // Specular Fresnel rim highlight (dual light source) ON TOP, subtly tinted by local background
    vec2 outward2D = -inwardNormal;
    vec2 lightDirMain = normalize(vec2(-0.62, -0.78));
    vec2 lightDirRim  = normalize(vec2( 0.62,  0.78));

    float dirMain = pow(max(dot(outward2D, lightDirMain), 0.0), 2.0);
    float dirSub  = pow(max(dot(outward2D, lightDirRim),  0.0), 2.8) * 0.58;

    float crispRimBand = exp(-rimProgress * 8.5);
    float softBevelSheen = pow(1.0 - rimProgress, 3.5) * 0.24;

    float specular = crispRimBand * (0.28 + 0.98 * (dirMain + dirSub)) + softBevelSheen * dirMain;
    col = clamp(col + localReflTint * specular * u_rim * 0.95, 0.0, 1.0);

    float outA = clamp(mask * u_alpha, 0.0, 1.0);
    vec4 finalOut = vec4(col * outA, outA);

    fragColor = finalOut;
#ifdef USE_MIRROR_OUT
    mirrorColor = finalOut;
#endif
}
)glsl";

} // namespace LiquidGlassShaders
