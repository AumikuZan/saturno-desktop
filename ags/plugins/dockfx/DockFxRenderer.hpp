#pragma once

#include "globals.hpp"
#include "DockAnimation.hpp"
#include <GLES3/gl32.h>
#include <hyprland/src/desktop/Window.hpp>
#include <hyprland/src/helpers/Monitor.hpp>
#include <string>
#include <unordered_map>
#include <utility>

class CDockFxRenderer {
  public:
    struct SProgram {
        GLuint prog           = 0;
        GLint  uWinRect       = -1;
        GLint  uIconRect      = -1;
        GLint  uFbSize        = -1;
        GLint  uProgress      = -1;
        GLint  uRawT          = -1;
        GLint  uStyle         = -1;
        GLint  uEdge          = -1;
        GLint  uIsOut         = -1;
        GLint  uCurveStrength = -1;
        GLint  uAnimParams    = -1;
        GLint  uTex           = -1;
        GLint  uSheen         = -1;

        void destroy();
    };

    CDockFxRenderer() = default;
    ~CDockFxRenderer();

    bool captureWindowTexture(PHLWINDOW pWin, PHLMONITOR pMon, CBox& outLocalBox,
                              GLuint& outFbo, GLuint& outTex, int& outW, int& outH);

    static CBox windowVisualBox(PHLWINDOW pWin);
    void renderMonitorAnims(PHLMONITOR pMonitor);
    void destroyAnimGL(SDockAnim& anim);
    void destroyAllGL();

  private:
    static constexpr int MESH_SEGMENTS = 28;

    SProgram                                                    m_prog;
    SProgram                                                    m_progMirror;
    std::unordered_map<std::string, std::pair<SProgram, SProgram>> m_customPrograms;
    GLuint                                                      m_vao        = 0;
    GLuint                                                      m_vbo        = 0;
    GLuint                                                      m_ebo        = 0;
    GLsizei                                                     m_indexCount = 0;
    bool                                                        m_glReady    = false;

    bool            ensureGL();
    const SProgram& programForAnim(const IDockAnimation* anim, bool isMirror);
    GLuint          compileProgram(const char* vertSrc, const char* fragSrc);
    void            initUniforms(SProgram& p);
};
