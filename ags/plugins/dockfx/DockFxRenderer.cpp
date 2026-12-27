#include "DockFxRenderer.hpp"
#include "Shaders.hpp"
#include "globals.hpp"

#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/helpers/math/Math.hpp>
#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <vector>

namespace {

int readCfgInt(Hyprlang::CConfigValue* cv, int fallback) {
    if (!cv)
        return fallback;
    try {
        return static_cast<int>(std::any_cast<Hyprlang::INT>(cv->getValue()));
    } catch (...) {
        return fallback;
    }
}

struct SGLStateGuard {
    GLint     prevProgram     = 0;
    GLint     prevVAO         = 0;
    GLint     prevArrayBuf    = 0;
    GLint     prevElemBuf     = 0;
    GLint     prevReadFB      = 0;
    GLint     prevDrawFB      = 0;
    GLint     prevActiveTex   = GL_TEXTURE0;
    GLint     prevTex2D0      = 0;
    GLint     prevViewport[4] = {0, 0, 0, 0};
    GLint     prevScissor[4]  = {0, 0, 0, 0};
    GLboolean wasScissor      = GL_FALSE;
    GLboolean wasBlend        = GL_FALSE;
    GLboolean wasCullFace     = GL_FALSE;
    GLint     prevBlendSrcRGB = GL_ONE;
    GLint     prevBlendDstRGB = GL_ONE_MINUS_SRC_ALPHA;
    GLint     prevBlendSrcA   = GL_ONE;
    GLint     prevBlendDstA   = GL_ONE_MINUS_SRC_ALPHA;

    SGLStateGuard() {
        glGetIntegerv(GL_CURRENT_PROGRAM, &prevProgram);
        glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &prevVAO);
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &prevArrayBuf);
        glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &prevElemBuf);
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &prevReadFB);
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &prevDrawFB);
        glGetIntegerv(GL_ACTIVE_TEXTURE, &prevActiveTex);

        glActiveTexture(GL_TEXTURE0);
        glGetIntegerv(GL_TEXTURE_BINDING_2D, &prevTex2D0);

        glGetIntegerv(GL_VIEWPORT, prevViewport);
        glGetIntegerv(GL_SCISSOR_BOX, prevScissor);
        wasScissor  = glIsEnabled(GL_SCISSOR_TEST);
        wasBlend    = glIsEnabled(GL_BLEND);
        wasCullFace = glIsEnabled(GL_CULL_FACE);

        glGetIntegerv(GL_BLEND_SRC_RGB, &prevBlendSrcRGB);
        glGetIntegerv(GL_BLEND_DST_RGB, &prevBlendDstRGB);
        glGetIntegerv(GL_BLEND_SRC_ALPHA, &prevBlendSrcA);
        glGetIntegerv(GL_BLEND_DST_ALPHA, &prevBlendDstA);
    }

    ~SGLStateGuard() {
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, prevTex2D0);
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

        if (wasCullFace)
            glEnable(GL_CULL_FACE);
        else
            glDisable(GL_CULL_FACE);

        glBindVertexArray(prevVAO);
        glBindBuffer(GL_ARRAY_BUFFER, prevArrayBuf);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, prevElemBuf);
        glUseProgram(prevProgram);
    }
};

struct SSnapshotScopeGuard {
    bool& flag;
    bool  prev;
    explicit SSnapshotScopeGuard(bool& f) : flag(f), prev(f) { flag = true; }
    ~SSnapshotScopeGuard() { flag = prev; }
};

GLuint compileStage(GLenum type, const char* src) {
    GLuint s = glCreateShader(type);
    if (!s)
        return 0;
    glShaderSource(s, 1, &src, nullptr);
    glCompileShader(s);
    GLint ok = GL_FALSE;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        glDeleteShader(s);
        return 0;
    }
    return s;
}

} // namespace

void CDockFxRenderer::SProgram::destroy() {
    if (prog != 0) {
        glDeleteProgram(prog);
        prog = 0;
    }
}

CDockFxRenderer::~CDockFxRenderer() {
    destroyAllGL();
}

GLuint CDockFxRenderer::compileProgram(const char* vertSrc, const char* fragSrc) {
    GLuint vs = compileStage(GL_VERTEX_SHADER, vertSrc);
    if (!vs)
        return 0;
    GLuint fs = compileStage(GL_FRAGMENT_SHADER, fragSrc);
    if (!fs) {
        glDeleteShader(vs);
        return 0;
    }
    GLuint prog = glCreateProgram();
    if (!prog) {
        glDeleteShader(vs);
        glDeleteShader(fs);
        return 0;
    }
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glLinkProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);

    GLint ok = GL_FALSE;
    glGetProgramiv(prog, GL_LINK_STATUS, &ok);
    if (!ok) {
        glDeleteProgram(prog);
        return 0;
    }
    return prog;
}

void CDockFxRenderer::initUniforms(SProgram& p) {
    if (!p.prog)
        return;
    p.uWinRect       = glGetUniformLocation(p.prog, "u_winRect");
    p.uIconRect      = glGetUniformLocation(p.prog, "u_iconRect");
    p.uFbSize        = glGetUniformLocation(p.prog, "u_fbSize");
    p.uProgress      = glGetUniformLocation(p.prog, "u_progress");
    p.uRawT          = glGetUniformLocation(p.prog, "u_rawT");
    p.uStyle         = glGetUniformLocation(p.prog, "u_style");
    p.uEdge          = glGetUniformLocation(p.prog, "u_edge");
    p.uIsOut         = glGetUniformLocation(p.prog, "u_isOut");
    p.uCurveStrength = glGetUniformLocation(p.prog, "u_curveStrength");
    p.uAnimParams    = glGetUniformLocation(p.prog, "u_animParams");
    p.uTex           = glGetUniformLocation(p.prog, "u_tex");
    p.uSheen         = glGetUniformLocation(p.prog, "u_sheen");
}

const CDockFxRenderer::SProgram& CDockFxRenderer::programForAnim(const IDockAnimation* anim, bool isMirror) {
    if (!anim || (!anim->customVertexGLSL() && !anim->customFragmentGLSL()))
        return isMirror ? m_progMirror : m_prog;

    const std::string key(anim->id());
    auto              it = m_customPrograms.find(key);
    if (it == m_customPrograms.end()) {
        const char* vSrc = anim->customVertexGLSL() ? anim->customVertexGLSL() : DockFxShaders::DOCKFX_VERT_SRC;
        const char* fSrc = anim->customFragmentGLSL() ? anim->customFragmentGLSL() : DockFxShaders::DOCKFX_FRAG_SRC;

        std::pair<SProgram, SProgram> pair;
        pair.first.prog = compileProgram(vSrc, fSrc);
        if (pair.first.prog)
            initUniforms(pair.first);
        if (!anim->customFragmentGLSL()) {
            pair.second.prog = compileProgram(vSrc, DockFxShaders::DOCKFX_FRAG_MIRROR_SRC);
            if (pair.second.prog)
                initUniforms(pair.second);
        }
        it = m_customPrograms.emplace(key, std::move(pair)).first;
    }

    const SProgram& chosen = (isMirror && it->second.second.prog != 0) ? it->second.second : it->second.first;
    if (chosen.prog != 0)
        return chosen;
    return isMirror ? m_progMirror : m_prog;
}

bool CDockFxRenderer::ensureGL() {
    if (m_glReady)
        return true;

    m_prog.prog       = compileProgram(DockFxShaders::DOCKFX_VERT_SRC, DockFxShaders::DOCKFX_FRAG_SRC);
    m_progMirror.prog = compileProgram(DockFxShaders::DOCKFX_VERT_SRC, DockFxShaders::DOCKFX_FRAG_MIRROR_SRC);
    if (!m_prog.prog || !m_progMirror.prog) {
        m_prog.destroy();
        m_progMirror.destroy();
        return false;
    }

    initUniforms(m_prog);
    initUniforms(m_progMirror);

    constexpr int N = MESH_SEGMENTS;
    std::vector<float> verts;
    verts.reserve(static_cast<size_t>((N + 1) * (N + 1) * 2));
    for (int y = 0; y <= N; ++y) {
        const float fy = static_cast<float>(y) / static_cast<float>(N);
        for (int x = 0; x <= N; ++x) {
            const float fx = static_cast<float>(x) / static_cast<float>(N);
            verts.push_back(fx);
            verts.push_back(fy);
        }
    }

    std::vector<uint16_t> indices;
    indices.reserve(static_cast<size_t>(N * N * 6));
    for (int y = 0; y < N; ++y) {
        for (int x = 0; x < N; ++x) {
            const uint16_t i0 = static_cast<uint16_t>(y * (N + 1) + x);
            const uint16_t i1 = static_cast<uint16_t>(i0 + 1);
            const uint16_t i2 = static_cast<uint16_t>(i0 + (N + 1));
            const uint16_t i3 = static_cast<uint16_t>(i2 + 1);
            indices.push_back(i0);
            indices.push_back(i2);
            indices.push_back(i1);
            indices.push_back(i1);
            indices.push_back(i2);
            indices.push_back(i3);
        }
    }
    m_indexCount = static_cast<GLsizei>(indices.size());

    glGenVertexArrays(1, &m_vao);
    glGenBuffers(1, &m_vbo);
    glGenBuffers(1, &m_ebo);

    glBindVertexArray(m_vao);
    glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
    glBufferData(GL_ARRAY_BUFFER, static_cast<GLsizeiptr>(verts.size() * sizeof(float)), verts.data(), GL_STATIC_DRAW);

    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, m_ebo);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, static_cast<GLsizeiptr>(indices.size() * sizeof(uint16_t)), indices.data(), GL_STATIC_DRAW);

    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 2 * sizeof(float), nullptr);

    m_glReady = true;
    return true;
}

CBox CDockFxRenderer::windowVisualBox(PHLWINDOW pWin) {
    if (!pWin)
        return {};

    // Use the live main surface box + reserved extents (hyprbars/border) instead of
    // getFullWindowBoundingBox(): in Hyprland 0.52.2, getFullWindowExtents() can retain
    // stale oversized decoration/shadow extents after warping a wide/stashed/maximized
    // window into a narrower tiled slot while renderWindow() is suppressed.
    const CBox        surf = pWin->getWindowMainSurfaceBox();
    const SBoxExtents res  = pWin->getFullWindowReservedArea();
    const double      b    = static_cast<double>(std::max(0, pWin->getRealBorderSize()));
    const double      padL = std::max(res.topLeft.x, b);
    const double      padT = std::max(res.topLeft.y, b);
    const double      padR = std::max(res.bottomRight.x, b);
    const double      padB = std::max(res.bottomRight.y, b);

    return CBox{
        surf.x - padL,
        surf.y - padT,
        surf.w + padL + padR,
        surf.h + padT + padB,
    };
}

bool CDockFxRenderer::captureWindowTexture(PHLWINDOW pWin, PHLMONITOR pMon, CBox& outLocalBox,
                                           GLuint& outFbo, GLuint& outTex, int& outW, int& outH) {
    outFbo = 0;
    outTex = 0;
    outW   = 0;
    outH   = 0;

    if (!pWin || !pMon || !g_pHyprRenderer || !g_pHyprOpenGL || !g_pGlobalState)
        return false;
    if (!pWin->m_isMapped || pWin->m_fadingOut || pWin->isHidden() || !pWin->m_workspace || !pWin->m_workspace->isVisible())
        return false;
    if (g_pHyprOpenGL->m_windowFramebuffers.contains(pWin))
        return false;

    CBox localBox = windowVisualBox(pWin);
    localBox.translate({-pMon->m_position.x, -pMon->m_position.y});

    const double x0L = std::max(0.0, localBox.x);
    const double y0L = std::max(0.0, localBox.y);
    const double x1L = std::min(pMon->m_size.x, localBox.x + localBox.w);
    const double y1L = std::min(pMon->m_size.y, localBox.y + localBox.h);
    if (x1L - x0L < 8.0 || y1L - y0L < 8.0)
        return false;

    localBox = CBox{x0L, y0L, x1L - x0L, y1L - y0L};

    g_pHyprRenderer->makeEGLCurrent();

    {
        SSnapshotScopeGuard snapGuard(g_pGlobalState->inSnapshot);
        g_pHyprRenderer->makeSnapshot(pWin);
    }

    auto it = g_pHyprOpenGL->m_windowFramebuffers.find(pWin);
    if (it == g_pHyprOpenGL->m_windowFramebuffers.end() || !it->second.isAllocated()) {
        g_pGlobalState->statSnapFail++;
        return false;
    }

    auto&     snapFB = it->second;
    const int snapW  = static_cast<int>(snapFB.m_size.x);
    const int snapH  = static_cast<int>(snapFB.m_size.y);
    if (snapW <= 4 || snapH <= 4) {
        g_pHyprOpenGL->m_windowFramebuffers.erase(it);
        g_pGlobalState->statSnapFail++;
        return false;
    }

    CBox pxBox = localBox;
    pxBox.scale(pMon->m_scale);
    pxBox.round();
    pxBox.transform(wlTransformToHyprutils(invertTransform(pMon->m_transform)),
                    pMon->m_transformedSize.x, pMon->m_transformedSize.y);

    const int sx0 = std::clamp(static_cast<int>(std::floor(pxBox.x)), 0, snapW);
    const int sy0 = std::clamp(static_cast<int>(std::floor(pxBox.y)), 0, snapH);
    const int sx1 = std::clamp(static_cast<int>(std::ceil(pxBox.x + pxBox.w)), 0, snapW);
    const int sy1 = std::clamp(static_cast<int>(std::ceil(pxBox.y + pxBox.h)), 0, snapH);
    const int srcW = sx1 - sx0;
    const int srcH = sy1 - sy0;

    if (srcW < 4 || srcH < 4) {
        g_pHyprOpenGL->m_windowFramebuffers.erase(it);
        g_pGlobalState->statSnapFail++;
        return false;
    }

    int capW = srcW;
    int capH = srcH;
    constexpr int MAX_DIM = 1920;
    if (capW > MAX_DIM || capH > MAX_DIM) {
        const double ratio = std::min(static_cast<double>(MAX_DIM) / capW,
                                      static_cast<double>(MAX_DIM) / capH);
        capW = std::max(4, static_cast<int>(std::round(capW * ratio)));
        capH = std::max(4, static_cast<int>(std::round(capH * ratio)));
    }

    SGLStateGuard glGuard;

    GLuint tex = 0;
    GLuint fbo = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, capW, capH, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);

    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);

    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
        glDeleteFramebuffers(1, &fbo);
        glDeleteTextures(1, &tex);
        g_pHyprOpenGL->m_windowFramebuffers.erase(it);
        g_pGlobalState->statSnapFail++;
        return false;
    }

    glDisable(GL_SCISSOR_TEST);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, snapFB.getFBID());
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, fbo);
    glBlitFramebuffer(sx0, sy0, sx1, sy1, 0, 0, capW, capH, GL_COLOR_BUFFER_BIT, GL_LINEAR);

    g_pHyprOpenGL->m_windowFramebuffers.erase(it);

    outLocalBox = localBox;
    outFbo      = fbo;
    outTex      = tex;
    outW        = capW;
    outH        = capH;
    return true;
}

void CDockFxRenderer::renderMonitorAnims(PHLMONITOR pMonitor) {
    if (!pMonitor || !g_pGlobalState || !g_pHyprOpenGL)
        return;

    auto* currentFB = g_pHyprOpenGL->m_renderData.currentFB;
    if (!currentFB || !currentFB->isAllocated())
        return;

    const int fbW = static_cast<int>(currentFB->m_size.x);
    const int fbH = static_cast<int>(currentFB->m_size.y);
    if (fbW <= 4 || fbH <= 4)
        return;

    bool hasAny = false;
    for (const auto& anim : g_pGlobalState->activeAnims) {
        if (anim.monId == pMonitor->m_id && anim.tex != 0) {
            hasAny = true;
            break;
        }
    }
    if (!hasAny)
        return;

    SGLStateGuard glGuard;
    if (!ensureGL())
        return;

    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, glGuard.prevDrawFB);
    glViewport(0, 0, fbW, fbH);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_CULL_FACE);
    glEnable(GL_BLEND);
    glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);

    GLint drawBuf1 = GL_NONE;
    glGetIntegerv(GL_DRAW_BUFFER1, &drawBuf1);
    const bool isMirror = (drawBuf1 != GL_NONE);

    glBindVertexArray(m_vao);
    glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, m_ebo);

    const float sheen         = std::clamp(static_cast<float>(readCfgInt(g_pGlobalState->cfgSheen, 35)) / 100.0f, 0.0f, 1.0f);
    const float curveStrength = std::clamp(static_cast<float>(readCfgInt(g_pGlobalState->cfgCurveStrength, 85)) / 100.0f, 0.0f, 1.0f);
    const auto  invTransform  = wlTransformToHyprutils(invertTransform(pMonitor->m_transform));
    const auto  now           = Time::steadyNow();

    auto toFboBox = [&](CBox box) -> CBox {
        box.scale(pMonitor->m_scale);
        box.round();
        g_pHyprOpenGL->m_renderData.renderModif.applyToBox(box);
        box.transform(invTransform, pMonitor->m_transformedSize.x, pMonitor->m_transformedSize.y);
        return box;
    };

    for (auto& anim : g_pGlobalState->activeAnims) {
        if (anim.monId != pMonitor->m_id || anim.tex == 0)
            continue;

        const float elapsed = std::chrono::duration<float>(now - anim.startTime).count();
        const float rawT    = std::clamp(elapsed / std::max(0.05f, anim.durationSec), 0.0f, 1.0f);
        if (rawT >= 1.0f)
            anim.finished = true;

        const IDockAnimation* impl = anim.animImpl ? anim.animImpl : CDockAnimationRegistry::instance().find("genie");
        if (!impl)
            continue;

        CBox winLogical = anim.winBox;
        if (!anim.isOut) {
            const auto pWin = anim.pWindow.lock();
            if (!pWin || !pWin->m_isMapped || pWin->m_fadingOut || pWin->isHidden() || pWin->isFullscreen() ||
                !pWin->m_workspace || !pWin->m_workspace->isVisible() ||
                (anim.workspaceId != -1 && pWin->m_workspace->m_id != anim.workspaceId)) {
                anim.finished = true;
                continue;
            }
            if (anim.trackLiveBox) {
                CBox live = windowVisualBox(pWin);
                live.translate({-pMonitor->m_position.x, -pMonitor->m_position.y});
                const double lx0 = std::max(0.0, live.x);
                const double ly0 = std::max(0.0, live.y);
                const double lx1 = std::min(pMonitor->m_size.x, live.x + live.w);
                const double ly1 = std::min(pMonitor->m_size.y, live.y + live.h);
                if (lx1 - lx0 >= 8.0 && ly1 - ly0 >= 8.0) {
                    winLogical  = CBox{lx0, ly0, lx1 - lx0, ly1 - ly0};
                    anim.winBox = winLogical;
                }
            }
        }

        const CBox winPx  = toFboBox(winLogical);
        const CBox iconPx = toFboBox(anim.iconBox);

        SDockAnimEvalParams evalIn{
            .winPx         = winPx,
            .iconPx        = iconPx,
            .fbW           = fbW,
            .fbH           = fbH,
            .rawT          = rawT,
            .edge          = anim.edge,
            .isOut         = anim.isOut,
            .curveStrength = curveStrength,
            .sheen         = sheen,
        };
        SDockAnimShaderUniforms uniforms;
        impl->fillUniforms(evalIn, uniforms);

        const SProgram& prog = programForAnim(impl, isMirror);
        glUseProgram(prog.prog);

        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, anim.tex);
        glUniform1i(prog.uTex, 0);

        glUniform4f(prog.uWinRect,
                    static_cast<float>(winPx.x), static_cast<float>(winPx.y),
                    static_cast<float>(winPx.w), static_cast<float>(winPx.h));
        glUniform4f(prog.uIconRect,
                    static_cast<float>(iconPx.x), static_cast<float>(iconPx.y),
                    static_cast<float>(iconPx.w), static_cast<float>(iconPx.h));
        glUniform2f(prog.uFbSize, static_cast<float>(fbW), static_cast<float>(fbH));
        glUniform1f(prog.uProgress, uniforms.progress);
        if (prog.uRawT >= 0)
            glUniform1f(prog.uRawT, uniforms.rawT);
        glUniform1i(prog.uStyle, uniforms.shaderMode);
        glUniform1i(prog.uEdge, static_cast<int>(anim.edge));
        glUniform1f(prog.uIsOut, anim.isOut ? 1.0f : 0.0f);
        glUniform1f(prog.uCurveStrength, uniforms.curveStrength);
        if (prog.uAnimParams >= 0)
            glUniform4f(prog.uAnimParams, uniforms.param0, uniforms.param1, uniforms.param2, uniforms.param3);
        glUniform1f(prog.uSheen, uniforms.sheen);

        glDrawElements(GL_TRIANGLES, m_indexCount, GL_UNSIGNED_SHORT, nullptr);
        g_pGlobalState->statFrames++;
    }
}

void CDockFxRenderer::destroyAnimGL(SDockAnim& anim) {
    if (anim.fbo != 0) {
        glDeleteFramebuffers(1, &anim.fbo);
        anim.fbo = 0;
    }
    if (anim.tex != 0) {
        glDeleteTextures(1, &anim.tex);
        anim.tex = 0;
    }
    anim.texW = 0;
    anim.texH = 0;
}

void CDockFxRenderer::destroyAllGL() {
    if (m_vao != 0) {
        glDeleteVertexArrays(1, &m_vao);
        m_vao = 0;
    }
    if (m_vbo != 0) {
        glDeleteBuffers(1, &m_vbo);
        m_vbo = 0;
    }
    if (m_ebo != 0) {
        glDeleteBuffers(1, &m_ebo);
        m_ebo = 0;
    }
    m_prog.destroy();
    m_progMirror.destroy();
    for (auto& [_, pair] : m_customPrograms) {
        pair.first.destroy();
        pair.second.destroy();
    }
    m_customPrograms.clear();
    m_indexCount = 0;
    m_glReady    = false;
}
