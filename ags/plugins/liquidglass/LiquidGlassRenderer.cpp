#include "LiquidGlassRenderer.hpp"
#include "Shaders.hpp"
#include "globals.hpp"

#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/helpers/math/Math.hpp>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

namespace {

// RAII Guard that preserves every OpenGL state cached or relied upon by Hyprland's renderer
struct SGLStateGuard {
    GLint     prevProgram      = 0;
    GLint     prevVAO          = 0;
    GLint     prevArrayBuf     = 0;
    GLint     prevReadFB       = 0;
    GLint     prevDrawFB       = 0;
    GLint     prevActiveTex    = GL_TEXTURE0;
    GLint     prevTex2D[5]     = {0, 0, 0, 0, 0};
    GLint     prevViewport[4]  = {0, 0, 0, 0};
    GLint     prevScissor[4]   = {0, 0, 0, 0};
    GLboolean wasScissor       = GL_FALSE;
    GLboolean wasBlend         = GL_FALSE;
    GLint     prevBlendSrcRGB  = GL_ONE;
    GLint     prevBlendDstRGB  = GL_ONE_MINUS_SRC_ALPHA;
    GLint     prevBlendSrcA    = GL_ONE;
    GLint     prevBlendDstA    = GL_ONE_MINUS_SRC_ALPHA;

    SGLStateGuard() {
        glGetIntegerv(GL_CURRENT_PROGRAM, &prevProgram);
        glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &prevVAO);
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &prevArrayBuf);
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &prevReadFB);
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &prevDrawFB);
        glGetIntegerv(GL_ACTIVE_TEXTURE, &prevActiveTex);

        for (int i = 0; i < 5; ++i) {
            glActiveTexture(GL_TEXTURE0 + i);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &prevTex2D[i]);
        }

        glGetIntegerv(GL_VIEWPORT, prevViewport);
        glGetIntegerv(GL_SCISSOR_BOX, prevScissor);
        wasScissor = glIsEnabled(GL_SCISSOR_TEST);
        wasBlend   = glIsEnabled(GL_BLEND);

        glGetIntegerv(GL_BLEND_SRC_RGB, &prevBlendSrcRGB);
        glGetIntegerv(GL_BLEND_DST_RGB, &prevBlendDstRGB);
        glGetIntegerv(GL_BLEND_SRC_ALPHA, &prevBlendSrcA);
        glGetIntegerv(GL_BLEND_DST_ALPHA, &prevBlendDstA);
    }

    ~SGLStateGuard() {
        for (int i = 0; i < 5; ++i) {
            glActiveTexture(GL_TEXTURE0 + i);
            glBindTexture(GL_TEXTURE_2D, prevTex2D[i]);
        }
        glActiveTexture(prevActiveTex);

        glBindFramebuffer(GL_READ_FRAMEBUFFER, prevReadFB);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, prevDrawFB);

        glViewport(prevViewport[0], prevViewport[1], prevViewport[2], prevViewport[3]);

        if (wasScissor)
            glEnable(GL_SCISSOR_TEST);
        else
            glDisable(GL_SCISSOR_TEST);
        glScissor(prevScissor[0], prevScissor[1], prevScissor[2], prevScissor[3]);

        if (wasBlend)
            glEnable(GL_BLEND);
        else
            glDisable(GL_BLEND);
        glBlendFuncSeparate(prevBlendSrcRGB, prevBlendDstRGB, prevBlendSrcA, prevBlendDstA);

        glBindVertexArray(prevVAO);
        glBindBuffer(GL_ARRAY_BUFFER, prevArrayBuf);
        glUseProgram(prevProgram);
    }
};

} // namespace

void CLiquidGlassRenderer::SFBOAttachment::destroy() {
    if (fbo != 0) {
        glDeleteFramebuffers(1, &fbo);
        fbo = 0;
    }
    if (tex != 0) {
        glDeleteTextures(1, &tex);
        tex = 0;
    }
    w = 0;
    h = 0;
}

bool CLiquidGlassRenderer::SFBOAttachment::ensure(int width, int height, GLint internalFmt, GLenum format, GLenum type) {
    width  = std::max(1, width);
    height = std::max(1, height);

    if (fbo != 0 && tex != 0 && w == width && h == height)
        return true;

    destroy();

    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, internalFmt, width, height, 0, format, type, nullptr);

    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);

    const GLenum status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    if (status != GL_FRAMEBUFFER_COMPLETE) {
        destroy();
        return false;
    }

    w = width;
    h = height;
    return true;
}

void CLiquidGlassRenderer::SMonitorGLResources::destroy() {
    for (auto& lc : layers) {
        lc.bgCopy.destroy();
        lc.bgValid       = false;
        lc.bgDamagedOnce = false;
        lc.lastSyncSeq   = 0;
        lc.blurCache.clear();
    }
    for (auto& b : blur)
        b.destroy();
    fieldTemp.destroy();
    fieldOut.destroy();
    fbW           = 0;
    fbH           = 0;
    lastBlurLayer = -1;
}

bool CLiquidGlassRenderer::SMonitorGLResources::ensureForSize(int w, int h) {
    if (w <= 0 || h <= 0)
        return false;

    if (fbW == w && fbH == h && blur[0].fbo != 0)
        return true;

    for (auto& lc : layers) {
        lc.bgCopy.destroy();
        lc.bgValid       = false;
        lc.bgDamagedOnce = false;
        lc.lastSyncSeq   = 0;
        lc.blurCache.clear();
    }
    lastBlurLayer = -1;

    if (!blur[0].ensure(w / 2, h / 2, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE))
        return false;
    if (!blur[1].ensure(w / 4, h / 4, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE))
        return false;
    if (!blur[2].ensure(w / 8, h / 8, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE))
        return false;
    if (!blur[3].ensure(w / 16, h / 16, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE))
        return false;

    if (fp16Supported) {
        if (!fieldTemp.ensure(w / 2, h / 2, GL_RGBA16F, GL_RGBA, GL_HALF_FLOAT) ||
            !fieldOut.ensure(w / 2, h / 2, GL_RGBA16F, GL_RGBA, GL_HALF_FLOAT)) {
            fp16Supported = false;
        }
    }
    if (!fp16Supported) {
        if (!fieldTemp.ensure(w / 2, h / 2, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE) ||
            !fieldOut.ensure(w / 2, h / 2, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE))
            return false;
    }

    fbW = w;
    fbH = h;
    return true;
}

CLiquidGlassRenderer::~CLiquidGlassRenderer() {
    destroyAllGL();
}

void CLiquidGlassRenderer::invalidateAllBackgrounds() {
    for (auto& [_, res] : m_monResources) {
        for (auto& lc : res.layers) {
            lc.bgValid       = false;
            lc.bgDamagedOnce = false;
            lc.lastSyncSeq   = 0;
            lc.blurCache.clear();
        }
        res.lastBlurLayer = -1;
    }
}

void CLiquidGlassRenderer::destroyMonitorResources(MONITORID monId) {
    auto it = m_monResources.find(monId);
    if (it != m_monResources.end()) {
        // egl context
        it->second.destroy();
        m_monResources.erase(it);
    }
}

void CLiquidGlassRenderer::destroyAllGL() {
    if (!m_glInitialized && m_monResources.empty())
        return;

    // egl context

    for (auto& [_, res] : m_monResources)
        res.destroy();
    m_monResources.clear();

    auto delProg = [](GLuint& p) {
        if (p != 0) {
            glDeleteProgram(p);
            p = 0;
        }
    };
    delProg(m_progDown.prog);
    delProg(m_progUp.prog);
    delProg(m_progFieldH.prog);
    delProg(m_progFieldV.prog);
    delProg(m_progComposite.prog);
    delProg(m_progCompositeMirror.prog);
    delProg(m_progCustom.prog);
    delProg(m_progCustomMirror.prog);

    if (m_vbo != 0) {
        glDeleteBuffers(1, &m_vbo);
        m_vbo = 0;
    }
    if (m_vao != 0) {
        glDeleteVertexArrays(1, &m_vao);
        m_vao = 0;
    }
    m_glInitialized = false;
}

GLuint CLiquidGlassRenderer::compileProgram(const char* vertSrc, const char* fragSrc) {
    auto compileStage = [](GLenum stage, const char* src) -> GLuint {
        GLuint sh = glCreateShader(stage);
        glShaderSource(sh, 1, &src, nullptr);
        glCompileShader(sh);
        GLint ok = GL_FALSE;
        glGetShaderiv(sh, GL_COMPILE_STATUS, &ok);
        if (!ok) {
            glDeleteShader(sh);
            return 0;
        }
        return sh;
    };

    const GLuint vs = compileStage(GL_VERTEX_SHADER, vertSrc);
    const GLuint fs = compileStage(GL_FRAGMENT_SHADER, fragSrc);
    if (!vs || !fs) {
        if (vs) glDeleteShader(vs);
        if (fs) glDeleteShader(fs);
        return 0;
    }

    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glLinkProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);

    GLint linked = GL_FALSE;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked) {
        glDeleteProgram(prog);
        return 0;
    }
    return prog;
}

void CLiquidGlassRenderer::initCompositeLocations(SCompositeProg& p) {
    p.uDstRect      = glGetUniformLocation(p.prog, "u_dstRect");
    p.uDstFbSize    = glGetUniformLocation(p.prog, "u_dstFbSize");
    p.uSrcUVRect    = glGetUniformLocation(p.prog, "u_srcUVRect");
    p.uBgSharp      = glGetUniformLocation(p.prog, "u_bgSharp");
    p.uBlur0        = glGetUniformLocation(p.prog, "u_blur0");
    p.uBlur1        = glGetUniformLocation(p.prog, "u_blur1");
    p.uUiTex        = glGetUniformLocation(p.prog, "u_uiTex");
    p.uFieldTex     = glGetUniformLocation(p.prog, "u_fieldTex");
    p.uFbSize       = glGetUniformLocation(p.prog, "u_fbSize");
    p.uFieldUVScale = glGetUniformLocation(p.prog, "u_fieldUVScale");
    p.uClampUV      = glGetUniformLocation(p.prog, "u_clampUV");
    p.uBoxRect      = glGetUniformLocation(p.prog, "u_boxRect");
    p.uShapeMode    = glGetUniformLocation(p.prog, "u_shapeMode");
    p.uRadius       = glGetUniformLocation(p.prog, "u_radius");
    p.uRoundPower   = glGetUniformLocation(p.prog, "u_roundPower");
    p.uBevelPx      = glGetUniformLocation(p.prog, "u_bevelPx");
    p.uRefraction   = glGetUniformLocation(p.prog, "u_refraction");
    p.uDispersion   = glGetUniformLocation(p.prog, "u_dispersion");
    p.uFrost        = glGetUniformLocation(p.prog, "u_frost");
    p.uRim          = glGetUniformLocation(p.prog, "u_rim");
    p.uVibrancy     = glGetUniformLocation(p.prog, "u_vibrancy");
    p.uContrast     = glGetUniformLocation(p.prog, "u_contrast");
    p.uTintAlpha    = glGetUniformLocation(p.prog, "u_tintAlpha");
    p.uTintColor    = glGetUniformLocation(p.prog, "u_tintColor");
    p.uMaterial     = glGetUniformLocation(p.prog, "u_material");
    p.uGrain        = glGetUniformLocation(p.prog, "u_grain");
    p.uAlpha        = glGetUniformLocation(p.prog, "u_alpha");
}

void CLiquidGlassRenderer::tryCompileCustomShader() {
    m_customDirty = false;
    const char* home = std::getenv("HOME");
    if (!home)
        return;

    const std::string path = std::string(home) + "/.config/ags/materials/custom.frag";
    std::ifstream ifs(path);
    if (!ifs.is_open())
        return;

    std::stringstream ss;
    ss << ifs.rdbuf();
    std::string body = ss.str();
    if (body.empty())
        return;

    if (const auto pos = body.find("#version"); pos != std::string::npos) {
        const auto eol = body.find('\n', pos);
        if (eol != std::string::npos)
            body.erase(0, eol + 1);
    }

    const std::string fragStd    = std::string("#version 300 es\n") + body;
    const std::string fragMirror = std::string("#version 300 es\n#define USE_MIRROR_OUT 1\n") + body;

    GLuint newStd    = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, fragStd.c_str());
    GLuint newMirror = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, fragMirror.c_str());
    if (newStd && newMirror) {
        if (m_progCustom.prog) glDeleteProgram(m_progCustom.prog);
        if (m_progCustomMirror.prog) glDeleteProgram(m_progCustomMirror.prog);
        m_progCustom.prog       = newStd;
        m_progCustomMirror.prog = newMirror;
        initCompositeLocations(m_progCustom);
        initCompositeLocations(m_progCustomMirror);
    } else {
        if (newStd) glDeleteProgram(newStd);
        if (newMirror) glDeleteProgram(newMirror);
    }
}

bool CLiquidGlassRenderer::ensureShaders() {
    if (m_glInitialized)
        return true;

    auto initCommon = [](SProgramCommon& p) {
        p.uDstRect   = glGetUniformLocation(p.prog, "u_dstRect");
        p.uDstFbSize = glGetUniformLocation(p.prog, "u_dstFbSize");
        p.uSrcUVRect = glGetUniformLocation(p.prog, "u_srcUVRect");
    };

    m_progDown.prog = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, LiquidGlassShaders::KAWASE_DOWN_FRAG_SRC);
    m_progUp.prog   = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, LiquidGlassShaders::KAWASE_UP_FRAG_SRC);
    m_progFieldH.prog = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, LiquidGlassShaders::FIELD_H_FRAG_SRC);
    m_progFieldV.prog = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, LiquidGlassShaders::FIELD_V_FRAG_SRC);

    const std::string fragStd    = std::string("#version 300 es\n") + LiquidGlassShaders::LIQUID_GLASS_FRAG_BODY;
    const std::string fragMirror = std::string("#version 300 es\n#define USE_MIRROR_OUT 1\n") + LiquidGlassShaders::LIQUID_GLASS_FRAG_BODY;

    m_progComposite.prog       = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, fragStd.c_str());
    m_progCompositeMirror.prog = compileProgram(LiquidGlassShaders::QUAD_VERT_SRC, fragMirror.c_str());

    if (!m_progDown.prog || !m_progUp.prog || !m_progFieldH.prog || !m_progFieldV.prog ||
        !m_progComposite.prog || !m_progCompositeMirror.prog) {
        destroyAllGL();
        return false;
    }

    initCommon(m_progDown);
    m_progDown.uTex       = glGetUniformLocation(m_progDown.prog, "u_tex");
    m_progDown.uHalfPixel = glGetUniformLocation(m_progDown.prog, "u_halfPixel");
    m_progDown.uClampUV   = glGetUniformLocation(m_progDown.prog, "u_clampUV");

    initCommon(m_progUp);
    m_progUp.uTex       = glGetUniformLocation(m_progUp.prog, "u_tex");
    m_progUp.uHalfPixel = glGetUniformLocation(m_progUp.prog, "u_halfPixel");
    m_progUp.uClampUV   = glGetUniformLocation(m_progUp.prog, "u_clampUV");

    initCommon(m_progFieldH);
    m_progFieldH.uUiTex        = glGetUniformLocation(m_progFieldH.prog, "u_uiTex");
    m_progFieldH.uTexelStepX   = glGetUniformLocation(m_progFieldH.prog, "u_texelStepX");
    m_progFieldH.uRadiusHalfPx = glGetUniformLocation(m_progFieldH.prog, "u_radiusHalfPx");

    initCommon(m_progFieldV);
    m_progFieldV.uTempFieldTex = glGetUniformLocation(m_progFieldV.prog, "u_tempFieldTex");
    m_progFieldV.uTempUVScale  = glGetUniformLocation(m_progFieldV.prog, "u_tempUVScale");
    m_progFieldV.uTexelStepY   = glGetUniformLocation(m_progFieldV.prog, "u_texelStepY");
    m_progFieldV.uRadiusHalfPx = glGetUniformLocation(m_progFieldV.prog, "u_radiusHalfPx");

    initCompositeLocations(m_progComposite);
    initCompositeLocations(m_progCompositeMirror);

    constexpr float quadVerts[8] = {
        0.0f, 0.0f,
        0.0f, 1.0f,
        1.0f, 0.0f,
        1.0f, 1.0f,
    };

    glGenVertexArrays(1, &m_vao);
    glGenBuffers(1, &m_vbo);
    glBindVertexArray(m_vao);
    glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof(quadVerts), quadVerts, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 2 * sizeof(float), nullptr);

    m_glInitialized = true;
    return true;
}

void CLiquidGlassRenderer::drawQuad(const SProgramCommon& p,
                                    float dstX, float dstY, float dstW, float dstH,
                                    float fbW, float fbH,
                                    float uvX, float uvY, float uvW, float uvH) {
    glUniform4f(p.uDstRect, dstX, dstY, dstW, dstH);
    glUniform2f(p.uDstFbSize, fbW, fbH);
    glUniform4f(p.uSrcUVRect, uvX, uvY, uvW, uvH);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

void CLiquidGlassRenderer::render(const SLiquidGlassSurfaceParams& params, const CRegion& passDamage) {
    if (g_pGlobalState) g_pGlobalState->statDrawn++;
    if (!g_pGlobalState || !g_pHyprRenderer)
        return;

    const auto pMonitor = params.pMonitor.lock();
    if (!pMonitor)
        { g_pGlobalState->lastBail = 2; return; }

    auto currentFB = g_pHyprOpenGL->m_renderData.currentFB;
    if (!currentFB || !currentFB->isAllocated())
        { g_pGlobalState->lastBail = 3; return; }

    auto* currentGLFB = currentFB;

    const int fbW = static_cast<int>(currentFB->m_size.x);
    const int fbH = static_cast<int>(currentFB->m_size.y);
    if (fbW <= 4 || fbH <= 4)
        { g_pGlobalState->lastBail = 4; return; }

    // Transform logical monitor-local box into exact physical FBO pixel coordinates
    CBox box = params.logicalBox;
    box.scale(pMonitor->m_scale);
    box.round();
    g_pHyprOpenGL->m_renderData.renderModif.applyToBox(box);
    box.transform(wlTransformToHyprutils(invertTransform(pMonitor->m_transform)),
                  pMonitor->m_transformedSize.x, pMonitor->m_transformedSize.y);

    if (box.w <= 2.0 || box.h <= 2.0 || params.alpha <= 0.004f)
        { g_pGlobalState->lastBail = 5; return; }

    // Intersect with monitor FBO bounds
    const double visX0 = std::max(0.0, box.x);
    const double visY0 = std::max(0.0, box.y);
    const double visX1 = std::min(static_cast<double>(fbW), box.x + box.w);
    const double visY1 = std::min(static_cast<double>(fbH), box.y + box.h);
    if (visX1 - visX0 <= 1.0 || visY1 - visY0 <= 1.0)
        { g_pGlobalState->lastBail = 6; return; }

    // Read live config values safely
    auto safeCfgInt = [](Hyprlang::CConfigValue* cv, int fallback) -> int {
        if (!cv) return fallback;
        try {
            return static_cast<int>(std::any_cast<Hyprlang::INT>(cv->getValue()));
        } catch (...) {
            return fallback;
        }
    };

    const float scale      = std::max(0.5f, pMonitor->m_scale);
    const float frost      = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgFrost, 78)) / 100.0f, 0.0f, 1.0f);
    const float refraction = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgRefraction, 68)) / 100.0f, 0.0f, 1.0f);
    const float dispersion = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgDispersion, 40)) / 100.0f, 0.0f, 1.0f);
    const float rawBevelPx = std::max(4.0f, static_cast<float>(safeCfgInt(g_pGlobalState->cfgBevel, 22)) * scale);
    const float maxHalfDim = static_cast<float>(std::min(box.w, box.h)) * 0.46f;
    const float bevelPx    = std::max(3.0f, std::min(rawBevelPx, maxHalfDim));
    const float rim        = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgRim, 75)) / 100.0f, 0.0f, 1.0f);
    const float vibrancy   = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgVibrancy, 22)) / 100.0f, 0.0f, 1.0f);
    const float contrast   = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgContrast, 105)) / 100.0f, 0.50f, 1.80f);
    const float tintAlpha  = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgTintAlpha, 5)) / 100.0f, 0.0f, 0.50f);
    float tintR = 0.09f, tintG = 0.12f, tintB = 0.20f;
    if (g_pGlobalState->cfgTintColor) {
        try {
            const auto* raw = std::any_cast<Hyprlang::STRING>(g_pGlobalState->cfgTintColor->getValue());
            if (raw && *raw) {
                std::string hs(raw);
                if (!hs.empty() && hs[0] == '#')
                    hs.erase(0, 1);
                else if (hs.size() >= 2 && hs[0] == '0' && (hs[1] == 'x' || hs[1] == 'X'))
                    hs.erase(0, 2);
                if (hs.size() == 6) {
                    const unsigned int rgb = static_cast<unsigned int>(std::stoul(hs, nullptr, 16));
                    tintR = static_cast<float>((rgb >> 16) & 0xFF) / 255.0f;
                    tintG = static_cast<float>((rgb >> 8) & 0xFF) / 255.0f;
                    tintB = static_cast<float>(rgb & 0xFF) / 255.0f;
                }
            }
        } catch (...) {}
    }
    const int   material   = std::clamp(safeCfgInt(g_pGlobalState->cfgMaterial, 0), 0, 2);
    const float grain      = std::clamp(static_cast<float>(safeCfgInt(g_pGlobalState->cfgGrain, 62)) / 100.0f, 0.0f, 1.0f);

    const CRegion& bgDamage     = g_pHyprOpenGL->m_renderData.damage;
    const CRegion& activeDamage = !passDamage.empty() ? passDamage : bgDamage;
    const auto     invTransform = wlTransformToHyprutils(invertTransform(pMonitor->m_transform));

    // Save all GL state and restore automatically on scope exit
    SGLStateGuard glGuard;

    if (!ensureShaders())
        { g_pGlobalState->lastBail = 7; return; }

    if (m_customDirty)
        tryCompileCustomShader();

    auto& monRes = m_monResources[pMonitor->m_id];
    if (!monRes.ensureForSize(fbW, fbH))
        { g_pGlobalState->lastBail = 8; return; }

    if (!g_pGlobalState->inRenderExecution) {
        g_pGlobalState->inRenderExecution = true;
        g_pGlobalState->frameSeq++;
    }

    const int zIdx = std::clamp(params.zLayer, 0, 3);
    auto& layerRes = monRes.layers[zIdx];
    if (!layerRes.bgCopy.ensure(fbW, fbH, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE))
        { g_pGlobalState->lastBail = 8; return; }

    // Update this layer's persistent clean background snapshot strictly within current frame's bgDamage.
    // Separate slots per z-layer prevent Layer::Bottom widgets from caching wallpaper-only data for Top/Overlay!
    if (!layerRes.bgValid) {
        layerRes.blurCache.clear();
        glBindFramebuffer(GL_READ_FRAMEBUFFER, currentGLFB->getFBID());
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, layerRes.bgCopy.fbo);
        glDisable(GL_SCISSOR_TEST);
        glBlitFramebuffer(0, 0, fbW, fbH, 0, 0, fbW, fbH, GL_COLOR_BUFFER_BIT, GL_NEAREST);

        bool coversFullFB = bgDamage.empty();
        if (!coversFullFB) {
            pixman_box32_t ext = *pixman_region32_extents(const_cast<pixman_region32_t*>(bgDamage.pixman()));
            CBox eb{static_cast<double>(ext.x1), static_cast<double>(ext.y1),
                    static_cast<double>(ext.x2 - ext.x1), static_cast<double>(ext.y2 - ext.y1)};
            eb.transform(invTransform, pMonitor->m_transformedSize.x, pMonitor->m_transformedSize.y);
            coversFullFB = (eb.x <= 1.0 && eb.y <= 1.0 && eb.x + eb.w >= fbW - 1.0 && eb.y + eb.h >= fbH - 1.0 && bgDamage.getRects().size() == 1);
        }

        if (coversFullFB || layerRes.bgDamagedOnce) {
            layerRes.bgValid = true;
        } else {
            layerRes.bgDamagedOnce = true;
            g_pHyprRenderer->damageMonitor(pMonitor);
        }
        layerRes.lastSyncSeq = g_pGlobalState->frameSeq;
    } else if (layerRes.lastSyncSeq != g_pGlobalState->frameSeq) {
        layerRes.lastSyncSeq = g_pGlobalState->frameSeq;
        glBindFramebuffer(GL_READ_FRAMEBUFFER, currentGLFB->getFBID());
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, layerRes.bgCopy.fbo);
        glDisable(GL_SCISSOR_TEST);
        if (bgDamage.empty()) {
            layerRes.blurCache.clear();
            glBlitFramebuffer(0, 0, fbW, fbH, 0, 0, fbW, fbH, GL_COLOR_BUFFER_BIT, GL_NEAREST);
        } else {
            bgDamage.forEachRect([&](const pixman_box32_t& b) {
                CBox db{static_cast<double>(b.x1), static_cast<double>(b.y1),
                        static_cast<double>(b.x2 - b.x1), static_cast<double>(b.y2 - b.y1)};
                db.transform(invTransform, pMonitor->m_transformedSize.x, pMonitor->m_transformedSize.y);
                const int bx0 = std::max(0, static_cast<int>(std::floor(db.x)));
                const int by0 = std::max(0, static_cast<int>(std::floor(db.y)));
                const int bx1 = std::min(fbW, static_cast<int>(std::ceil(db.x + db.w)));
                const int by1 = std::min(fbH, static_cast<int>(std::ceil(db.y + db.h)));
                if (bx1 > bx0 && by1 > by0) {
                    glBlitFramebuffer(bx0, by0, bx1, by1, bx0, by0, bx1, by1, GL_COLOR_BUFFER_BIT, GL_NEAREST);
                    std::erase_if(layerRes.blurCache, [&](const SBlurRegionCache& c) {
                        return bx0 < c.r && bx1 > c.x && by0 < c.b && by1 > c.y;
                    });
                }
            });
        }
    }

    // Early-out if this widget's visible bounding box does not intersect activeDamage at all
    bool hasDamageIntersection = activeDamage.empty();
    if (!activeDamage.empty()) {
        activeDamage.forEachRect([&](const pixman_box32_t& b) {
            if (hasDamageIntersection) return;
            CBox db{static_cast<double>(b.x1), static_cast<double>(b.y1),
                    static_cast<double>(b.x2 - b.x1), static_cast<double>(b.y2 - b.y1)};
            db.transform(invTransform, pMonitor->m_transformedSize.x, pMonitor->m_transformedSize.y);
            if (db.x < visX1 && db.x + db.w > visX0 && db.y < visY1 && db.y + db.h > visY0)
                hasDamageIntersection = true;
        });
        if (!hasDamageIntersection)
            { g_pGlobalState->lastBail = 0; return; }
    }

    glBindVertexArray(m_vao);
    glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_BLEND);

    // 1. Padded widget ROI bounds for Dual-Kawase pyramid and UV clamping (reading clean monRes.bgCopy)
    const int maxPad = static_cast<int>(std::ceil(92.0f * scale));
    const int pad    = std::min(maxPad, static_cast<int>(std::ceil(bevelPx * (0.45f + 0.85f * refraction) + (16.0f + 48.0f * frost) * scale)));
    const int copyX  = std::max(0, static_cast<int>(std::floor(visX0)) - pad);
    const int copyY  = std::max(0, static_cast<int>(std::floor(visY0)) - pad);
    const int copyR  = std::min(fbW, static_cast<int>(std::ceil(visX1)) + pad);
    const int copyB  = std::min(fbH, static_cast<int>(std::ceil(visY1)) + pad);
    const int copyW  = copyR - copyX;
    const int copyH  = copyB - copyY;
    if (copyW <= 1 || copyH <= 1)
        { g_pGlobalState->lastBail = 9; return; }

    const float uMin = (static_cast<float>(copyX) + 2.0f) / static_cast<float>(fbW);
    const float vMin = (static_cast<float>(copyY) + 2.0f) / static_cast<float>(fbH);
    const float uMax = (static_cast<float>(copyR) - 2.0f) / static_cast<float>(fbW);
    const float vMax = (static_cast<float>(copyB) - 2.0f) / static_cast<float>(fbH);

    // 2. Gap-Free Dual-Kawase Pyramid (1 -> 1/2 -> 1/4 -> 1/8 -> 1/16) with per-ROI damage caching
    if (frost > 0.002f) {
        if (monRes.lastBlurLayer != zIdx) {
            layerRes.blurCache.clear();
            monRes.lastBlurLayer = zIdx;
        }
        bool blurCached = false;
        for (const auto& c : layerRes.blurCache) {
            if (c.x <= copyX && c.y <= copyY && c.r >= copyR && c.b >= copyB &&
                std::fabs(c.frost - frost) < 0.001f) {
                blurCached = true;
                break;
            }
        }
        if (!blurCached) {
            const float blurSpread = 0.55f + 0.50f * frost;
            auto runBlurStep = [&](const SKawaseProg& prog, GLuint srcTex, int srcW, int srcH,
                                   const SFBOAttachment& dst, float scaleFactor) {
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER, dst.fbo);
                glViewport(0, 0, dst.w, dst.h);
                glUseProgram(prog.prog);

                glActiveTexture(GL_TEXTURE0);
                glBindTexture(GL_TEXTURE_2D, srcTex);
                glUniform1i(prog.uTex, 0);
                glUniform2f(prog.uHalfPixel, blurSpread / static_cast<float>(srcW), blurSpread / static_cast<float>(srcH));
                glUniform4f(prog.uClampUV, uMin, vMin, uMax, vMax);

                const float dx = std::max(0.0f, std::floor(static_cast<float>(copyX) * scaleFactor) - 4.0f);
                const float dy = std::max(0.0f, std::floor(static_cast<float>(copyY) * scaleFactor) - 4.0f);
                const float dr = std::min(static_cast<float>(dst.w), std::ceil(static_cast<float>(copyR) * scaleFactor) + 4.0f);
                const float db = std::min(static_cast<float>(dst.h), std::ceil(static_cast<float>(copyB) * scaleFactor) + 4.0f);
                const float dw = std::max(1.0f, dr - dx);
                const float dh = std::max(1.0f, db - dy);

                const float uvX = dx / static_cast<float>(dst.w);
                const float uvY = dy / static_cast<float>(dst.h);
                const float uvW = dw / static_cast<float>(dst.w);
                const float uvH = dh / static_cast<float>(dst.h);

                drawQuad(prog, dx, dy, dw, dh, static_cast<float>(dst.w), static_cast<float>(dst.h),
                         uvX, uvY, uvW, uvH);
            };

            // Medium blur pyramid -> stored in blur[0] (1/2)
            runBlurStep(m_progDown, layerRes.bgCopy.tex, fbW, fbH, monRes.blur[0], 0.5f);
            runBlurStep(m_progDown, monRes.blur[0].tex, monRes.blur[0].w, monRes.blur[0].h, monRes.blur[1], 0.25f);
            runBlurStep(m_progUp, monRes.blur[1].tex, monRes.blur[1].w, monRes.blur[1].h, monRes.blur[0], 0.5f);

            // Deep blur pyramid (1/4 -> 1/8 -> 1/16 -> 1/8 -> 1/4) -> stored in blur[1] (1/4)
            if (frost > 0.10f) {
                runBlurStep(m_progDown, monRes.blur[1].tex, monRes.blur[1].w, monRes.blur[1].h, monRes.blur[2], 0.125f);
                runBlurStep(m_progDown, monRes.blur[2].tex, monRes.blur[2].w, monRes.blur[2].h, monRes.blur[3], 0.0625f);
                runBlurStep(m_progUp, monRes.blur[3].tex, monRes.blur[3].w, monRes.blur[3].h, monRes.blur[2], 0.125f);
                runBlurStep(m_progUp, monRes.blur[2].tex, monRes.blur[2].w, monRes.blur[2].h, monRes.blur[1], 0.25f);
            }

            if (layerRes.blurCache.size() >= 16)
                layerRes.blurCache.erase(layerRes.blurCache.begin());
            layerRes.blurCache.push_back({copyX, copyY, copyR, copyB, frost});
        }
    }

    // 3. Determine shape mode: GTK3 RGBA silhouette field vs analytic rounded box
    const bool canUseAlphaMask = params.useAlphaMask &&
                                 params.uiTexture &&
                                 params.uiTexture->m_texID != 0 &&
                                 params.uiTexture->m_type == TEXTURE_RGBA &&
                                 !params.uiTexture->m_opaque;

    float fieldUVScaleX = 1.0f;
    float fieldUVScaleY = 1.0f;

    const bool flip180 = (pMonitor->m_transform == WL_OUTPUT_TRANSFORM_180);

    if (canUseAlphaMask) {
        const int subW = std::clamp(static_cast<int>(std::ceil(box.w * 0.5)), 2, monRes.fieldTemp.w);
        const int subH = std::clamp(static_cast<int>(std::ceil(box.h * 0.5)), 2, monRes.fieldTemp.h);
        const float radiusHalfPx = std::clamp(bevelPx * 0.5f, 2.5f, 10.5f);

        fieldUVScaleX = static_cast<float>(subW) / static_cast<float>(monRes.fieldOut.w);
        fieldUVScaleY = static_cast<float>(subH) / static_cast<float>(monRes.fieldOut.h);

        // Pass 3a: Horizontal Gaussian + d/dx into fieldTemp
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, monRes.fieldTemp.fbo);
        glViewport(0, 0, monRes.fieldTemp.w, monRes.fieldTemp.h);
        glUseProgram(m_progFieldH.prog);

        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, params.uiTexture->m_texID);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glUniform1i(m_progFieldH.uUiTex, 0);
        glUniform1f(m_progFieldH.uTexelStepX, (flip180 ? -1.0f : 1.0f) / static_cast<float>(subW));
        glUniform1f(m_progFieldH.uRadiusHalfPx, radiusHalfPx);

        drawQuad(m_progFieldH, 0.0f, 0.0f, static_cast<float>(subW), static_cast<float>(subH),
                 static_cast<float>(monRes.fieldTemp.w), static_cast<float>(monRes.fieldTemp.h),
                 0.0f, 0.0f, 1.0f, 1.0f);

        // Pass 3b: Vertical Gaussian + d/dy into fieldOut
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, monRes.fieldOut.fbo);
        glViewport(0, 0, monRes.fieldOut.w, monRes.fieldOut.h);
        glUseProgram(m_progFieldV.prog);

        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, monRes.fieldTemp.tex);
        glUniform1i(m_progFieldV.uTempFieldTex, 0);
        glUniform2f(m_progFieldV.uTempUVScale,
                    static_cast<float>(subW) / static_cast<float>(monRes.fieldTemp.w),
                    static_cast<float>(subH) / static_cast<float>(monRes.fieldTemp.h));
        glUniform1f(m_progFieldV.uTexelStepY, (flip180 ? -1.0f : 1.0f) / static_cast<float>(subH));
        glUniform1f(m_progFieldV.uRadiusHalfPx, radiusHalfPx);

        drawQuad(m_progFieldV, 0.0f, 0.0f, static_cast<float>(subW), static_cast<float>(subH),
                 static_cast<float>(monRes.fieldOut.w), static_cast<float>(monRes.fieldOut.h),
                 0.0f, 0.0f, 1.0f, 1.0f);
    }

    // 4. Final Optical Material Composite back into currentFB
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, glGuard.prevDrawFB);
    glViewport(0, 0, fbW, fbH);

    GLint drawBuf1 = GL_NONE;
    glGetIntegerv(GL_DRAW_BUFFER1, &drawBuf1);
    const bool useCustom = (material == 2) && (m_progCustom.prog != 0) && (m_progCustomMirror.prog != 0);
    const SCompositeProg& comp = useCustom
        ? ((drawBuf1 != GL_NONE) ? m_progCustomMirror : m_progCustom)
        : ((drawBuf1 != GL_NONE) ? m_progCompositeMirror : m_progComposite);

    glUseProgram(comp.prog);
    glEnable(GL_BLEND);
    glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);

    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, layerRes.bgCopy.tex);
    glUniform1i(comp.uBgSharp, 0);

    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, frost > 0.002f ? monRes.blur[0].tex : layerRes.bgCopy.tex);
    glUniform1i(comp.uBlur0, 1);

    glActiveTexture(GL_TEXTURE2);
    glBindTexture(GL_TEXTURE_2D, frost > 0.10f ? monRes.blur[1].tex : (frost > 0.002f ? monRes.blur[0].tex : layerRes.bgCopy.tex));
    glUniform1i(comp.uBlur1, 2);

    glActiveTexture(GL_TEXTURE3);
    glBindTexture(GL_TEXTURE_2D, canUseAlphaMask ? params.uiTexture->m_texID : layerRes.bgCopy.tex);
    glUniform1i(comp.uUiTex, 3);

    glActiveTexture(GL_TEXTURE4);
    glBindTexture(GL_TEXTURE_2D, canUseAlphaMask ? monRes.fieldOut.tex : layerRes.bgCopy.tex);
    glUniform1i(comp.uFieldTex, 4);

    glUniform2f(comp.uFbSize, static_cast<float>(fbW), static_cast<float>(fbH));
    glUniform2f(comp.uFieldUVScale, fieldUVScaleX, fieldUVScaleY);
    glUniform4f(comp.uClampUV, uMin, vMin, uMax, vMax);
    glUniform4f(comp.uBoxRect,
                static_cast<float>(box.x), static_cast<float>(box.y),
                static_cast<float>(box.w), static_cast<float>(box.h));
    glUniform1i(comp.uShapeMode, canUseAlphaMask ? 0 : 1);
    glUniform1f(comp.uRadius, static_cast<float>(params.rounding) * scale);
    glUniform1f(comp.uRoundPower, params.roundPower);
    glUniform1f(comp.uBevelPx, bevelPx);
    glUniform1f(comp.uRefraction, refraction);
    glUniform1f(comp.uDispersion, dispersion);
    glUniform1f(comp.uFrost, frost);
    glUniform1f(comp.uRim, rim);
    glUniform1f(comp.uVibrancy, vibrancy);
    if (comp.uContrast >= 0) glUniform1f(comp.uContrast, contrast);
    glUniform1f(comp.uTintAlpha, tintAlpha);
    if (comp.uTintColor >= 0) glUniform3f(comp.uTintColor, tintR, tintG, tintB);
    if (comp.uMaterial >= 0) glUniform1i(comp.uMaterial, material);
    if (comp.uGrain >= 0)    glUniform1f(comp.uGrain, grain);
    glUniform1f(comp.uAlpha, params.alpha);

    const float compUvX = flip180 ? 1.0f : 0.0f;
    const float compUvY = flip180 ? 1.0f : 0.0f;
    const float compUvW = flip180 ? -1.0f : 1.0f;
    const float compUvH = flip180 ? -1.0f : 1.0f;

    // Clip strictly to activeDamage region so undamaged regions are untouched and match CSurfacePassElement
    if (!activeDamage.empty()) {
        glEnable(GL_SCISSOR_TEST);
        activeDamage.forEachRect([&](const pixman_box32_t& b) {
            CBox db{static_cast<double>(b.x1), static_cast<double>(b.y1),
                    static_cast<double>(b.x2 - b.x1), static_cast<double>(b.y2 - b.y1)};
            db.transform(invTransform, pMonitor->m_transformedSize.x, pMonitor->m_transformedSize.y);
            const int sx = std::max(0, static_cast<int>(std::floor(db.x)));
            const int sy = std::max(0, static_cast<int>(std::floor(db.y)));
            const int sw = std::min(fbW, static_cast<int>(std::ceil(db.x + db.w))) - sx;
            const int sh = std::min(fbH, static_cast<int>(std::ceil(db.y + db.h))) - sy;
            if (sw <= 0 || sh <= 0)
                return;
            if (db.x >= visX1 || db.x + db.w <= visX0 || db.y >= visY1 || db.y + db.h <= visY0)
                return;
            glScissor(sx, sy, sw, sh);
            drawQuad(comp,
                     static_cast<float>(box.x), static_cast<float>(box.y),
                     static_cast<float>(box.w), static_cast<float>(box.h),
                     static_cast<float>(fbW), static_cast<float>(fbH),
                     compUvX, compUvY, compUvW, compUvH);
        });
    } else {
        drawQuad(comp,
                 static_cast<float>(box.x), static_cast<float>(box.y),
                 static_cast<float>(box.w), static_cast<float>(box.h),
                 static_cast<float>(fbW), static_cast<float>(fbH),
                 compUvX, compUvY, compUvW, compUvH);
    }
    g_pGlobalState->statDone++;
    g_pGlobalState->lastBail = 0;
}
