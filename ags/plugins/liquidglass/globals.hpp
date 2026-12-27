#pragma once

#include <memory>
#include <string>
#include <vector>
#include <unordered_map>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/render/OpenGL.hpp>

inline HANDLE PHANDLE = nullptr;

class CLiquidGlassRenderer;

struct SGlobalState {
    std::unique_ptr<CLiquidGlassRenderer> renderer;
    CFunctionHook*                        pAddPassHook        = nullptr;
    CFunctionHook*                        pBlurRadiusHook     = nullptr;
    CFunctionHook*                        pRenderRedirectHook = nullptr;
    CFunctionHook*                        pMouseMoveUnifiedHook     = nullptr;
    CFunctionHook*                        pGetMonitorFromCursorHook = nullptr;
    SP<SHyprCtlCommand>                   pCtlCmd1;
    SP<SHyprCtlCommand>                   pCtlCmd2;
    uint64_t                              frameSeq            = 0;
    bool                                  inRenderExecution   = false;

    // Config options (0.52.2 CConfigValue pointers)
    Hyprlang::CConfigValue* cfgEnabled    = nullptr;
    Hyprlang::CConfigValue* cfgLayers     = nullptr;
    Hyprlang::CConfigValue* cfgWindows    = nullptr;
    Hyprlang::CConfigValue* cfgFrost      = nullptr;
    Hyprlang::CConfigValue* cfgRefraction = nullptr;
    Hyprlang::CConfigValue* cfgDispersion = nullptr;
    Hyprlang::CConfigValue* cfgBevel      = nullptr;
    Hyprlang::CConfigValue* cfgRim        = nullptr;
    Hyprlang::CConfigValue* cfgVibrancy   = nullptr;
    Hyprlang::CConfigValue* cfgContrast   = nullptr;
    Hyprlang::CConfigValue* cfgTintAlpha  = nullptr;
    Hyprlang::CConfigValue* cfgTintColor  = nullptr;
    Hyprlang::CConfigValue* cfgMaterial   = nullptr;
    Hyprlang::CConfigValue* cfgGrain      = nullptr;
    Hyprlang::CConfigValue* cfgNamespaces = nullptr;

    // Diagnostics
    uint64_t statSurfaces = 0;
    uint64_t statAdded    = 0;
    uint64_t statDrawn    = 0;
    uint64_t statDone     = 0;
    uint64_t statTouchOverrides = 0;
    int      touchFixHooks      = 0;
    int      lastBail     = 0;
    std::string lastNs;
};

inline std::unique_ptr<SGlobalState> g_pGlobalState;
