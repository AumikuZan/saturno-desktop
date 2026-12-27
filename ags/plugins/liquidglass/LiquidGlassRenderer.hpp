#pragma once

#include "globals.hpp"
#include "LiquidGlassPassElement.hpp"
#include <GLES3/gl3.h>
#include <unordered_map>

class CLiquidGlassRenderer {
  public:
    struct SFBOAttachment {
        GLuint fbo = 0;
        GLuint tex = 0;
        int    w   = 0;
        int    h   = 0;

        void destroy();
        bool ensure(int width, int height, GLint internalFmt, GLenum format, GLenum type);
    };

    struct SBlurRegionCache {
        int   x     = 0;
        int   y     = 0;
        int   r     = 0;
        int   b     = 0;
        float frost = -1.0f;
    };

    struct SLayerBGCache {
        SFBOAttachment                bgCopy;
        bool                          bgValid       = false;
        bool                          bgDamagedOnce = false;
        uint64_t                      lastSyncSeq   = 0;
        std::vector<SBlurRegionCache> blurCache;
    };

    struct SMonitorGLResources {
        // Isolated background cache per z-layer so Layer::Bottom widgets never
        // poison Top/Overlay surfaces (bar0, Carrier, sideright) within the same frame.
        SLayerBGCache  layers[4];
        SFBOAttachment blur[4];
        SFBOAttachment fieldTemp;
        SFBOAttachment fieldOut;
        int            fbW           = 0;
        int            fbH           = 0;
        bool           fp16Supported = true;
        int            lastBlurLayer = -1;

        void destroy();
        bool ensureForSize(int w, int h);
    };

    struct SProgramCommon {
        GLuint prog       = 0;
        GLint  uDstRect   = -1;
        GLint  uDstFbSize = -1;
        GLint  uSrcUVRect = -1;
    };

    struct SKawaseProg : SProgramCommon {
        GLint uTex       = -1;
        GLint uHalfPixel = -1;
        GLint uClampUV   = -1;
    };

    struct SFieldHProg : SProgramCommon {
        GLint uUiTex        = -1;
        GLint uTexelStepX   = -1;
        GLint uRadiusHalfPx = -1;
    };

    struct SFieldVProg : SProgramCommon {
        GLint uTempFieldTex = -1;
        GLint uTempUVScale  = -1;
        GLint uTexelStepY   = -1;
        GLint uRadiusHalfPx = -1;
    };

    struct SCompositeProg : SProgramCommon {
        GLint uBgSharp      = -1;
        GLint uBlur0        = -1;
        GLint uBlur1        = -1;
        GLint uUiTex        = -1;
        GLint uFieldTex     = -1;
        GLint uFbSize       = -1;
        GLint uFieldUVScale = -1;
        GLint uClampUV      = -1;
        GLint uBoxRect      = -1;
        GLint uShapeMode    = -1;
        GLint uRadius       = -1;
        GLint uRoundPower   = -1;
        GLint uBevelPx      = -1;
        GLint uRefraction   = -1;
        GLint uDispersion   = -1;
        GLint uFrost        = -1;
        GLint uRim          = -1;
        GLint uVibrancy     = -1;
        GLint uContrast     = -1;
        GLint uTintAlpha    = -1;
        GLint uTintColor    = -1;
        GLint uMaterial     = -1;
        GLint uGrain        = -1;
        GLint uAlpha        = -1;
    };

    CLiquidGlassRenderer() = default;
    ~CLiquidGlassRenderer();

    void render(const SLiquidGlassSurfaceParams& params, const CRegion& passDamage = {});
    void invalidateAllBackgrounds();
    void destroyMonitorResources(MONITORID monId);
    void destroyAllGL();
    void requestCustomReload() { m_customDirty = true; }
    bool isCustomDirty() const { return m_customDirty; }
    void clearCustomDirty() { m_customDirty = false; }

  private:
    std::unordered_map<MONITORID, SMonitorGLResources> m_monResources;

    GLuint m_vao = 0;
    GLuint m_vbo = 0;

    SKawaseProg    m_progDown;
    SKawaseProg    m_progUp;
    SFieldHProg    m_progFieldH;
    SFieldVProg    m_progFieldV;
    SCompositeProg m_progComposite;
    SCompositeProg m_progCompositeMirror;
    SCompositeProg m_progCustom;
    SCompositeProg m_progCustomMirror;

    bool m_glInitialized = false;
    bool m_customDirty   = true;

    bool   ensureShaders();
    void   tryCompileCustomShader();
    GLuint compileProgram(const char* vertSrc, const char* fragSrc);
    void   initCompositeLocations(SCompositeProg& p);
    void   drawQuad(const SProgramCommon& p,
                    float dstX, float dstY, float dstW, float dstH,
                    float fbW, float fbH,
                    float uvX = 0.0f, float uvY = 0.0f, float uvW = 1.0f, float uvH = 1.0f);
};
