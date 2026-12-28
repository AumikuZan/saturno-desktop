#pragma once

#include <GLES3/gl32.h>
#include <hyprland/src/helpers/time/Time.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprutils/math/Box.hpp>

#include <cstdint>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

inline HANDLE PHANDLE = nullptr;

class CDockFxRenderer;
class IDockAnimation;
struct wl_event_source;

enum EDockEdge : int {
    EDGE_BOTTOM = 0,
    EDGE_TOP    = 1,
    EDGE_LEFT   = 2,
    EDGE_RIGHT  = 3,
};

enum EDockAnimKind : int {
    ANIM_MINIMIZE = 0,
    ANIM_RESTORE  = 1,
    ANIM_OPEN     = 2,
    ANIM_STASH    = 3,
    ANIM_UNSTASH  = 4,
};

struct SDockIconEntry {
    double    x    = 0.0;
    double    y    = 0.0;
    double    w    = 40.0;
    double    h    = 40.0;
    EDockEdge edge = EDGE_BOTTOM;
};

struct SLaunchHint {
    MONITORID       monId = -1;
    std::string     appId;
    SDockIconEntry  rect;
    Time::steady_tp ts;
};

struct SDockAnim {
    PHLWINDOWREF          pWindow;
    MONITORID             monId        = -1;
    EDockAnimKind         kind         = ANIM_MINIMIZE;
    const IDockAnimation* animImpl     = nullptr;
    EDockEdge             edge         = EDGE_BOTTOM;
    CBox            winBox       = {};
    CBox            capturedBox  = {};
    CBox            iconBox      = {};
    int64_t         workspaceId  = -1;
    GLuint          fbo          = 0;
    GLuint          tex          = 0;
    int             texW         = 0;
    int             texH         = 0;
    Time::steady_tp startTime;
    float           durationSec  = 0.34f;
    bool            isOut        = true;
    bool            trackLiveBox = false;
    bool            finished     = false;
};

struct SPendingInAnim {
    PHLWINDOWREF    pWindow;
    MONITORID       monId = -1;
    EDockAnimKind   kind  = ANIM_OPEN;
    CBox            iconBox;
    EDockEdge       edge = EDGE_BOTTOM;
    Time::steady_tp queuedAt;
    int             readyFrames    = 0;
    bool            hasIconBox     = false;
    int             failedCaptures = 0;
};

struct SGlobalState {
    SGlobalState();
    ~SGlobalState();

    std::unique_ptr<CDockFxRenderer> renderer;

    // Config options
    Hyprlang::CConfigValue* cfgEnabled        = nullptr;
    Hyprlang::CConfigValue* cfgStyle          = nullptr;
    Hyprlang::CConfigValue* cfgOpenStyle      = nullptr;
    Hyprlang::CConfigValue* cfgDurationMs     = nullptr;
    Hyprlang::CConfigValue* cfgOpenDurationMs = nullptr;
    Hyprlang::CConfigValue* cfgOpenAnim      = nullptr;
    Hyprlang::CConfigValue* cfgMinimizeAnim  = nullptr;
    Hyprlang::CConfigValue* cfgRestoreAnim   = nullptr;
    Hyprlang::CConfigValue* cfgStashAnim     = nullptr;
    Hyprlang::CConfigValue* cfgSheen         = nullptr;
    Hyprlang::CConfigValue* cfgCurveStrength = nullptr;
    Hyprlang::CConfigValue* cfgGlobalAnims   = nullptr;

    // Animation & Dock state
    std::vector<SDockAnim>                                          activeAnims;
    std::vector<SPendingInAnim>                                     pendingInAnims;
    std::unordered_map<MONITORID, std::unordered_map<std::string, SDockIconEntry>> dockIcons;
    std::unordered_map<MONITORID, EDockEdge>                        dockEdges;
    std::unordered_map<MONITORID, std::string>                      dockNamespaces;
    std::unordered_map<MONITORID, SDockIconEntry>                   stashIcons;
    std::unordered_map<MONITORID, std::string>                      stashNamespaces;
    PHLWINDOWREF                                                    lastDraggedWin;
    bool                                                            wasDraggingMove = false;
    bool                                                            dragOverStash   = false;
    std::vector<SLaunchHint>                                        launchHints;
    bool                                                            inSnapshot = false;

    // Hooks & callbacks
    CFunctionHook*       pMoveToWorkspaceHook = nullptr;
    CFunctionHook*       pRenderWindowHook    = nullptr;
    SP<HOOK_CALLBACK_FN> cbOpenWindow;
    SP<HOOK_CALLBACK_FN> cbCloseWindow;
    SP<HOOK_CALLBACK_FN> cbPreRender;
    SP<HOOK_CALLBACK_FN> cbRender;
    SP<HOOK_CALLBACK_FN> cbMouseMove;
    SP<HOOK_CALLBACK_FN> cbMouseButton;
    SP<HOOK_CALLBACK_FN> cbConfigReloaded;
    wl_event_source*     pAnimTimer = nullptr;
    SP<SHyprCtlCommand>  pCtlCmd;

    // Diagnostics
    uint64_t statOpen     = 0;
    uint64_t statMinimize = 0;
    uint64_t statRestore  = 0;
    uint64_t statStash    = 0;
    uint64_t statUnstash  = 0;
    uint64_t statFrames   = 0;
    uint64_t statSnapFail = 0;
};

inline std::unique_ptr<SGlobalState> g_pGlobalState;
