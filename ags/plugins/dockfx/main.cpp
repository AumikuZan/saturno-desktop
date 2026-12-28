#include "globals.hpp"
#include "DockAnimation.hpp"
#include "DockFxPassElement.hpp"
#include "DockFxRenderer.hpp"

#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/desktop/LayerSurface.hpp>
#include <hyprland/src/desktop/Window.hpp>
#include <hyprland/src/desktop/Workspace.hpp>
#include <hyprland/src/devices/IPointer.hpp>
#include <hyprland/src/managers/KeybindManager.hpp>
#include <hyprland/src/managers/input/InputManager.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/Renderer.hpp>

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <elf.h>
#include <fcntl.h>
#include <format>
#include <link.h>
#include <sstream>
#include <string_view>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-server-core.h>

namespace {

void* resolveHyprlandSymbol(const std::string& symName) {
    if (void* dyn = dlsym(RTLD_DEFAULT, symName.c_str()))
        return dyn;

    uintptr_t mainBase = 0;
    dl_iterate_phdr([](struct dl_phdr_info* info, size_t, void* data) -> int {
        if (info->dlpi_name == nullptr || info->dlpi_name[0] == '\0' ||
            std::string(info->dlpi_name).find("Hyprland") != std::string::npos) {
            *reinterpret_cast<uintptr_t*>(data) = info->dlpi_addr;
            return 1;
        }
        return 0;
    }, &mainBase);

    int fd = open("/proc/self/exe", O_RDONLY);
    if (fd < 0)
        return nullptr;

    off_t size = lseek(fd, 0, SEEK_END);
    if (size <= 0) {
        close(fd);
        return nullptr;
    }
    char* map  = static_cast<char*>(mmap(nullptr, size, PROT_READ, MAP_PRIVATE, fd, 0));
    close(fd);
    if (map == MAP_FAILED)
        return nullptr;

    auto*       ehdr   = reinterpret_cast<Elf64_Ehdr*>(map);
    auto*       shdrs  = reinterpret_cast<Elf64_Shdr*>(map + ehdr->e_shoff);
    Elf64_Shdr* symtab = nullptr;
    Elf64_Shdr* strtab = nullptr;

    for (int i = 0; i < ehdr->e_shnum; ++i) {
        if (shdrs[i].sh_type == SHT_SYMTAB) {
            symtab = &shdrs[i];
            strtab = &shdrs[shdrs[i].sh_link];
            break;
        }
    }

    void* result = nullptr;
    if (symtab && strtab) {
        auto*       syms    = reinterpret_cast<Elf64_Sym*>(map + symtab->sh_offset);
        const char* strings = map + strtab->sh_offset;
        size_t      count   = symtab->sh_size / sizeof(Elf64_Sym);

        for (size_t i = 0; i < count; ++i) {
            const char* name = strings + syms[i].st_name;
            if (symName == name) {
                result = reinterpret_cast<void*>(mainBase + syms[i].st_value);
                break;
            }
        }
    }

    munmap(map, size);
    return result;
}

std::string toLowerAscii(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    for (unsigned char c : s)
        out.push_back(static_cast<char>(std::tolower(c)));
    return out;
}

int getConfigInt(Hyprlang::CConfigValue* cv, int fallback) {
    if (!cv)
        return fallback;
    try {
        return static_cast<int>(std::any_cast<Hyprlang::INT>(cv->getValue()));
    } catch (...) {
        return fallback;
    }
}

std::string getConfigStr(Hyprlang::CConfigValue* cv, const std::string& fallback) {
    if (!cv)
        return fallback;
    try {
        const auto val = std::any_cast<Hyprlang::STRING>(cv->getValue());
        return val ? std::string(val) : fallback;
    } catch (...) {
        return fallback;
    }
}

EDockEdge parseEdge(std::string_view s) {
    const std::string low = toLowerAscii(s);
    if (low == "top")
        return EDGE_TOP;
    if (low == "left")
        return EDGE_LEFT;
    if (low == "right")
        return EDGE_RIGHT;
    return EDGE_BOTTOM;
}

const char* edgeName(EDockEdge e) {
    switch (e) {
        case EDGE_TOP: return "top";
        case EDGE_LEFT: return "left";
        case EDGE_RIGHT: return "right";
        default: return "bottom";
    }
}

std::string escapeJsonStr(std::string_view s) {
    std::string out;
    out.reserve(s.size() + 4);
    for (char c : s) {
        if (c == '"' || c == '\\') {
            out.push_back('\\');
            out.push_back(c);
        } else if (c == '\n') {
            out += "\\n";
        } else {
            out.push_back(c);
        }
    }
    return out;
}

bool isAnimationsGloballyEnabled() {
    if (!g_pGlobalState)
        return false;
    if (getConfigInt(g_pGlobalState->cfgEnabled, 1) != 1)
        return false;
    if (g_pGlobalState->cfgGlobalAnims && getConfigInt(g_pGlobalState->cfgGlobalAnims, 1) != 1)
        return false;
    return true;
}

std::string configuredMainStyleId() {
    if (!g_pGlobalState)
        return "genie";
    const auto* anim = CDockAnimationRegistry::instance().find(getConfigStr(g_pGlobalState->cfgStyle, "genie"));
    return anim ? std::string(anim->id()) : "genie";
}

std::string configuredOpenStyleId() {
    if (!g_pGlobalState)
        return "";
    const std::string raw = toLowerAscii(getConfigStr(g_pGlobalState->cfgOpenStyle, ""));
    if (raw.empty() || raw == "inherit" || raw == "default")
        return "";
    const auto* anim = CDockAnimationRegistry::instance().find(raw);
    return anim ? std::string(anim->id()) : "";
}

const IDockAnimation* resolveAnimationFor(EDockAnimKind kind) {
    if (kind == ANIM_OPEN) {
        const std::string openId = configuredOpenStyleId();
        if (!openId.empty())
            return CDockAnimationRegistry::instance().find(openId);
    }
    return CDockAnimationRegistry::instance().find(configuredMainStyleId());
}

float currentDurationSec(EDockAnimKind kind) {
    if (!g_pGlobalState)
        return 0.34f;
    const int ms = (kind == ANIM_OPEN)
        ? getConfigInt(g_pGlobalState->cfgOpenDurationMs, 380)
        : getConfigInt(g_pGlobalState->cfgDurationMs, 340);
    return std::clamp(static_cast<float>(ms) / 1000.0f, 0.08f, 1.50f);
}

PHLWINDOW findWindowSharedPtr(CWindow* raw) {
    if (!raw || !g_pCompositor)
        return nullptr;
    for (const auto& w : g_pCompositor->m_windows) {
        if (w.get() == raw)
            return w;
    }
    return nullptr;
}

bool findDockLayerBox(PHLMONITOR pMon, CBox& outLocalBox, EDockEdge& outEdge) {
    if (!pMon)
        return false;

    std::string preferredNs = "dock" + std::to_string(pMon->m_id);
    if (g_pGlobalState) {
        auto nsIt = g_pGlobalState->dockNamespaces.find(pMon->m_id);
        if (nsIt != g_pGlobalState->dockNamespaces.end() && !nsIt->second.empty())
            preferredNs = nsIt->second;
    }
    const std::string fallbackDockNs = "dock" + std::to_string(pMon->m_id);
    const std::string fallbackBarNs  = "bar" + std::to_string(pMon->m_id);
    PHLLS             bestLS;
    int               bestRank = 0;

    for (const auto& layerVec : pMon->m_layerSurfaceLayers) {
        for (const auto& lsRef : layerVec) {
            const auto ls = lsRef.lock();
            if (!ls || !ls->m_mapped)
                continue;
            const std::string& ns = ls->m_namespace;
            if (ns.find("preview") != std::string::npos || ns.find("saturno") != std::string::npos)
                continue;
            int rank = 0;
            if (ns == preferredNs)
                rank = 4;
            else if (ns == fallbackDockNs)
                rank = 3;
            else if (ns == fallbackBarNs)
                rank = 2;
            else if (ns.starts_with("dock") || ns.starts_with("appdock") || ns.starts_with("bar"))
                rank = 1;

            if (rank > bestRank) {
                bestRank = rank;
                bestLS   = ls;
            }
        }
        if (bestRank == 4)
            break;
    }

    if (!bestLS)
        return false;

    CBox g = bestLS->m_geometry;
    // Normalize to monitor-local coordinates if geometry includes monitor position
    if (pMon->m_position.x != 0.0 && g.x >= pMon->m_position.x - 1.0 &&
        g.x < pMon->m_position.x + pMon->m_size.x + 1.0) {
        g.x -= pMon->m_position.x;
    }
    if (pMon->m_position.y != 0.0 && g.y >= pMon->m_position.y - 1.0 &&
        g.y < pMon->m_position.y + pMon->m_size.y + 1.0) {
        g.y -= pMon->m_position.y;
    }

    outLocalBox = g;

    if (g_pGlobalState) {
        auto edgeIt = g_pGlobalState->dockEdges.find(pMon->m_id);
        if (edgeIt != g_pGlobalState->dockEdges.end()) {
            outEdge = edgeIt->second;
            return true;
        }
    }

    // Auto-detect edge from layer geometry proximity to monitor borders
    const double dLeft   = g.x;
    const double dRight  = pMon->m_size.x - (g.x + g.w);
    const double dTop    = g.y;
    const double dBottom = pMon->m_size.y - (g.y + g.h);
    const double m       = std::min({dLeft, dRight, dTop, dBottom});
    if (m == dLeft)
        outEdge = EDGE_LEFT;
    else if (m == dRight)
        outEdge = EDGE_RIGHT;
    else if (m == dTop)
        outEdge = EDGE_TOP;
    else
        outEdge = EDGE_BOTTOM;

    return true;
}

bool findLayerBoxByNamespace(PHLMONITOR pMon, const std::string& targetNs, CBox& outLocalBox) {
    if (!pMon || targetNs.empty())
        return false;
    for (const auto& layerVec : pMon->m_layerSurfaceLayers) {
        for (const auto& lsRef : layerVec) {
            const auto ls = lsRef.lock();
            if (!ls || !ls->m_mapped)
                continue;
            if (ls->m_namespace == targetNs) {
                CBox g = ls->m_geometry;
                if (pMon->m_position.x != 0.0 && g.x >= pMon->m_position.x - 1.0 &&
                    g.x < pMon->m_position.x + pMon->m_size.x + 1.0) {
                    g.x -= pMon->m_position.x;
                }
                if (pMon->m_position.y != 0.0 && g.y >= pMon->m_position.y - 1.0 &&
                    g.y < pMon->m_position.y + pMon->m_size.y + 1.0) {
                    g.y -= pMon->m_position.y;
                }
                outLocalBox = g;
                return true;
            }
        }
    }
    return false;
}

bool resolveIndependentStashBox(PHLMONITOR pMon, CBox& outLocalIconBox, EDockEdge& outEdge) {
    if (!pMon || !g_pGlobalState)
        return false;
    auto stIt = g_pGlobalState->stashIcons.find(pMon->m_id);
    if (stIt == g_pGlobalState->stashIcons.end())
        return false;
    CBox layerBox{};
    bool hasLayer = false;
    auto nsIt = g_pGlobalState->stashNamespaces.find(pMon->m_id);
    if (nsIt != g_pGlobalState->stashNamespaces.end() && !nsIt->second.empty()) {
        hasLayer = findLayerBoxByNamespace(pMon, nsIt->second, layerBox);
    }
    if (!hasLayer) {
        EDockEdge tmpEdge = EDGE_BOTTOM;
        hasLayer = findDockLayerBox(pMon, layerBox, tmpEdge);
    }
    if (!hasLayer)
        return false;
    outLocalIconBox = CBox{
        layerBox.x + stIt->second.x,
        layerBox.y + stIt->second.y,
        std::max(16.0, stIt->second.w),
        std::max(16.0, stIt->second.h),
    };
    outEdge = stIt->second.edge;
    return true;
}

void resolveIconBox(PHLWINDOW pWin, PHLMONITOR pMon, EDockAnimKind kind, CBox& outIconBox, EDockEdge& outEdge) {
    CBox      dockBox{};
    EDockEdge dockEdge = EDGE_BOTTOM;

    if (!pMon) {
        outIconBox = CBox{936, 1020, 48, 48};
        outEdge    = EDGE_BOTTOM;
        return;
    }

    // Para guardar/sacar del Carrier, priorizar siempre la caja del widget independiente Carrier
    if (kind == ANIM_STASH || kind == ANIM_UNSTASH) {
        if (resolveIndependentStashBox(pMon, outIconBox, outEdge))
            return;
    }

    const bool hasDock = findDockLayerBox(pMon, dockBox, dockEdge);
    if (!hasDock) {
        dockEdge = EDGE_BOTTOM;
        dockBox  = CBox{pMon->m_size.x * 0.5 - 24.0, pMon->m_size.y - 52.0, 48.0, 48.0};
    }

    outEdge = dockEdge;

    if (!g_pGlobalState) {
        outIconBox = CBox{dockBox.x + dockBox.w * 0.5 - 22.0, dockBox.y + dockBox.h * 0.5 - 22.0, 44.0, 44.0};
        return;
    }

    const auto now = Time::steadyNow();
    // Prune stale launch hints (> 5s)
    std::erase_if(g_pGlobalState->launchHints, [&](const SLaunchHint& h) {
        return std::chrono::duration<double>(now - h.ts).count() > 5.0;
    });

    const std::string cls  = pWin ? toLowerAscii(pWin->m_class) : "";
    const std::string icls = pWin ? toLowerAscii(pWin->m_initialClass) : "";

    auto matchAppKey = [&](std::string_view key) -> bool {
        if (key.empty() || key == "_stash")
            return false;
        if (cls == key || icls == key)
            return true;
        if (!cls.empty() && (cls.find(key) != std::string::npos || key.find(cls) != std::string::npos))
            return true;
        if (!icls.empty() && (icls.find(key) != std::string::npos || key.find(icls) != std::string::npos))
            return true;
        return false;
    };

    if (kind == ANIM_OPEN) {
        // Prefer recent dock launch hint
        auto bestHintIt = g_pGlobalState->launchHints.end();
        for (auto it = g_pGlobalState->launchHints.begin(); it != g_pGlobalState->launchHints.end(); ++it) {
            if (it->monId != pMon->m_id)
                continue;
            const double age = std::chrono::duration<double>(now - it->ts).count();
            if (age <= 4.0 && matchAppKey(it->appId)) {
                bestHintIt = it;
            }
        }
        if (bestHintIt == g_pGlobalState->launchHints.end()) {
            // Fallback to sole fresh launch hint (< 2.5s) on this monitor
            int freshCount = 0;
            for (auto it = g_pGlobalState->launchHints.begin(); it != g_pGlobalState->launchHints.end(); ++it) {
                if (it->monId == pMon->m_id && std::chrono::duration<double>(now - it->ts).count() <= 2.5) {
                    bestHintIt = it;
                    freshCount++;
                }
            }
            if (freshCount != 1)
                bestHintIt = g_pGlobalState->launchHints.end();
        }
        if (bestHintIt != g_pGlobalState->launchHints.end()) {
            outIconBox = CBox{
                dockBox.x + bestHintIt->rect.x,
                dockBox.y + bestHintIt->rect.y,
                std::max(16.0, bestHintIt->rect.w),
                std::max(16.0, bestHintIt->rect.h),
            };
            outEdge = bestHintIt->rect.edge;
            g_pGlobalState->launchHints.erase(bestHintIt);
            return;
        }
    }

    auto monIt = g_pGlobalState->dockIcons.find(pMon->m_id);
    if (monIt != g_pGlobalState->dockIcons.end()) {
        const auto& iconMap = monIt->second;

        if (kind == ANIM_STASH || kind == ANIM_UNSTASH) {
            auto stIt = iconMap.find("_stash");
            if (stIt != iconMap.end()) {
                outIconBox = CBox{
                    dockBox.x + stIt->second.x,
                    dockBox.y + stIt->second.y,
                    std::max(16.0, stIt->second.w),
                    std::max(16.0, stIt->second.h),
                };
                outEdge = stIt->second.edge;
                return;
            }
        } else {
            // 1. Exact match on class or initialClass
            for (const auto& candidate : {cls, icls}) {
                if (candidate.empty())
                    continue;
                auto it = iconMap.find(candidate);
                if (it != iconMap.end()) {
                    outIconBox = CBox{
                        dockBox.x + it->second.x,
                        dockBox.y + it->second.y,
                        std::max(16.0, it->second.w),
                        std::max(16.0, it->second.h),
                    };
                    outEdge = it->second.edge;
                    return;
                }
            }
            // 2. Substring match
            for (const auto& [k, entry] : iconMap) {
                if (matchAppKey(k)) {
                    outIconBox = CBox{
                        dockBox.x + entry.x,
                        dockBox.y + entry.y,
                        std::max(16.0, entry.w),
                        std::max(16.0, entry.h),
                    };
                    outEdge = entry.edge;
                    return;
                }
            }
        }
    }

    // Center fallback inside dock layer
    outIconBox = CBox{
        dockBox.x + std::max(0.0, (dockBox.w - 44.0) * 0.5),
        dockBox.y + std::max(0.0, (dockBox.h - 44.0) * 0.5),
        44.0,
        44.0,
    };
}

void armAnimTimer(int delayMs) {
    if (!g_pGlobalState || !g_pGlobalState->pAnimTimer)
        return;
    wl_event_source_timer_update(g_pGlobalState->pAnimTimer, delayMs);
}

void scheduleAnimFrame(PHLMONITOR pMon) {
    if (!pMon)
        return;
    // In Hyprland 0.52.2, RENDER_POST fires AFTER `m_renderingActive = false` and BEFORE
    // `commitPendingAndDoExplicitSync()`. Setting `m_pendingFrame = true` ensures Hyprland's
    // post-commit check (`if (*PVFR == 0 || pMonitor->m_pendingFrame)`) always schedules the
    // next vblank frame even when `misc:vfr = 1` and the desktop is otherwise 0 FPS idle.
    pMon->m_pendingFrame = true;
    if (g_pHyprRenderer)
        g_pHyprRenderer->damageMonitor(pMon);
    if (g_pGlobalState && (!g_pGlobalState->activeAnims.empty() || !g_pGlobalState->pendingInAnims.empty()))
        armAnimTimer(10);
}

int onAnimTimerTick(void*) {
    if (!g_pGlobalState || !g_pHyprRenderer || !g_pCompositor)
        return 0;

    if (g_pGlobalState->activeAnims.empty() && g_pGlobalState->pendingInAnims.empty()) {
        armAnimTimer(0);
        return 0;
    }

    const auto             now      = Time::steadyNow();
    bool                   eglReady = false;
    std::vector<MONITORID> monsToKick;

    auto queueMon = [&](MONITORID mId) {
        if (std::find(monsToKick.begin(), monsToKick.end(), mId) == monsToKick.end())
            monsToKick.push_back(mId);
    };

    // Watchdog: expire any stalled animation that missed RENDER_POST (e.g. DPMS/reload)
    for (auto it = g_pGlobalState->activeAnims.begin(); it != g_pGlobalState->activeAnims.end();) {
        const float elapsed = std::chrono::duration<float>(now - it->startTime).count();
        queueMon(it->monId);
        if (it->finished || elapsed >= it->durationSec + 0.15f) {
            if (!eglReady) {
                g_pHyprRenderer->makeEGLCurrent();
                eglReady = true;
            }
            if (!it->isOut) {
                if (const auto pWin = it->pWindow.lock(); pWin && pWin->m_isMapped && !pWin->m_fadingOut && !pWin->isHidden()) {
                    if (pWin->m_alpha)
                        pWin->m_alpha->setValueAndWarp(1.0f);
                }
            }
            if (g_pGlobalState->renderer)
                g_pGlobalState->renderer->destroyAnimGL(*it);
            it = g_pGlobalState->activeAnims.erase(it);
        } else {
            ++it;
        }
    }

    for (auto it = g_pGlobalState->pendingInAnims.begin(); it != g_pGlobalState->pendingInAnims.end();) {
        const double age = std::chrono::duration<double>(now - it->queuedAt).count();
        queueMon(it->monId);
        if (age > 1.0) {
            it = g_pGlobalState->pendingInAnims.erase(it);
        } else {
            ++it;
        }
    }

    for (MONITORID mId : monsToKick) {
        if (const auto m = g_pCompositor->getMonitorFromID(mId)) {
            m->m_pendingFrame = true;
            g_pHyprRenderer->damageMonitor(m);
            g_pCompositor->scheduleFrameForMonitor(m);
        }
    }

    if (!g_pGlobalState->activeAnims.empty() || !g_pGlobalState->pendingInAnims.empty()) {
        armAnimTimer(10);
    } else {
        armAnimTimer(0);
    }
    return 0;
}

void onConfigReloaded() {
    if (!g_pGlobalState)
        return;

    // Refresh config pointers safely across live `hyprctl reload`
    g_pGlobalState->cfgEnabled        = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:enabled");
    g_pGlobalState->cfgStyle          = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:style");
    g_pGlobalState->cfgOpenStyle      = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:open_style");
    g_pGlobalState->cfgDurationMs     = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:duration_ms");
    g_pGlobalState->cfgOpenDurationMs = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:open_duration_ms");
    g_pGlobalState->cfgOpenAnim       = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:open_anim");
    g_pGlobalState->cfgMinimizeAnim   = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:minimize_anim");
    g_pGlobalState->cfgRestoreAnim    = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:restore_anim");
    g_pGlobalState->cfgStashAnim      = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:stash_anim");
    g_pGlobalState->cfgSheen          = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:sheen");
    g_pGlobalState->cfgCurveStrength  = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:curve_strength");
    g_pGlobalState->cfgGlobalAnims    = HyprlandAPI::getConfigValue(PHANDLE, "animations:enabled");

    // Flush any mid-flight animations so live reload never leaves frozen/invisible windows
    if (!g_pGlobalState->activeAnims.empty() || !g_pGlobalState->pendingInAnims.empty()) {
        if (g_pHyprRenderer)
            g_pHyprRenderer->makeEGLCurrent();
        for (auto& anim : g_pGlobalState->activeAnims) {
            if (!anim.isOut) {
                if (const auto pWin = anim.pWindow.lock(); pWin && pWin->m_isMapped && !pWin->m_fadingOut && !pWin->isHidden()) {
                    if (pWin->m_alpha)
                        pWin->m_alpha->setValueAndWarp(1.0f);
                }
            }
            if (g_pGlobalState->renderer)
                g_pGlobalState->renderer->destroyAnimGL(anim);
        }
        g_pGlobalState->activeAnims.clear();
        g_pGlobalState->pendingInAnims.clear();
        armAnimTimer(0);
    }

    if (g_pHyprRenderer && g_pCompositor) {
        for (const auto& mon : g_pCompositor->m_monitors) {
            if (mon) {
                mon->m_pendingFrame = true;
                g_pHyprRenderer->damageMonitor(mon);
            }
        }
    }
}

void removeWindowState(PHLWINDOW pWin) {
    if (!g_pGlobalState || !pWin)
        return;

    std::erase_if(g_pGlobalState->pendingInAnims, [&](const SPendingInAnim& p) {
        return p.pWindow.lock() == pWin;
    });

    if (g_pGlobalState->renderer && g_pHyprRenderer) {
        bool removedAny = false;
        for (auto it = g_pGlobalState->activeAnims.begin(); it != g_pGlobalState->activeAnims.end();) {
            if (it->pWindow.lock() == pWin) {
                if (!removedAny) {
                    g_pHyprRenderer->makeEGLCurrent();
                    removedAny = true;
                }
                g_pGlobalState->renderer->destroyAnimGL(*it);
                it = g_pGlobalState->activeAnims.erase(it);
            } else {
                ++it;
            }
        }
    }
}

using fnMoveToWorkspace = void (*)(CWindow*, PHLWORKSPACE);
using fnRenderWindow    = void (*)(CHyprRenderer*, PHLWINDOW, PHLMONITOR, const Time::steady_tp&, bool, eRenderPassMode, bool, bool);

void hkMoveToWorkspace(CWindow* self, PHLWORKSPACE targetWs) {
    if (!g_pGlobalState || !g_pGlobalState->pMoveToWorkspaceHook)
        return;

    const auto origFn = reinterpret_cast<fnMoveToWorkspace>(g_pGlobalState->pMoveToWorkspaceHook->m_original);
    PHLWINDOW  pWin   = findWindowSharedPtr(self);

    if (!pWin || !targetWs || !isAnimationsGloballyEnabled() || pWin->m_windowData.noAnim.valueOrDefault()) {
        origFn(self, targetWs);
        return;
    }

    const PHLWORKSPACE oldWs        = pWin->m_workspace;
    const bool         isOldSpecial = oldWs && oldWs->m_isSpecialWorkspace;
    const bool         isNewSpecial = targetWs->m_isSpecialWorkspace;

    // OUT: active workspace -> special:minimized / special:stash
    if (!isOldSpecial && isNewSpecial) {
        const std::string& tName     = targetWs->m_name;
        const bool         isMin     = (tName == "special:minimized" || tName.starts_with("special:minimized"));
        const bool         isStash   = (tName == "special:stash" || tName.starts_with("special:stash"));
        const bool         minAllowed   = isMin && getConfigInt(g_pGlobalState->cfgMinimizeAnim, 1) == 1;
        const bool         stashAllowed = isStash && getConfigInt(g_pGlobalState->cfgStashAnim, 1) == 1;

        if ((minAllowed || stashAllowed) && pWin->m_isMapped && !pWin->isHidden()) {
            const auto pMon = pWin->m_monitor.lock();
            if (pMon && g_pGlobalState->renderer) {
                removeWindowState(pWin);

                CBox          iconBox{};
                EDockEdge     edge = EDGE_BOTTOM;
                EDockAnimKind kind = isStash ? ANIM_STASH : ANIM_MINIMIZE;
                resolveIconBox(pWin, pMon, kind, iconBox, edge);

                CBox   winLocalBox{};
                GLuint fbo = 0, tex = 0;
                int    capW = 0, capH = 0;

                if (g_pGlobalState->renderer->captureWindowTexture(pWin, pMon, winLocalBox, fbo, tex, capW, capH)) {
                    SDockAnim anim;
                    anim.pWindow      = pWin;
                    anim.monId        = pMon->m_id;
                    anim.kind         = kind;
                    anim.animImpl     = resolveAnimationFor(kind);
                    anim.edge         = edge;
                    anim.winBox       = winLocalBox;
                    anim.iconBox      = iconBox;
                    anim.fbo          = fbo;
                    anim.tex          = tex;
                    anim.texW         = capW;
                    anim.texH         = capH;
                    anim.startTime    = Time::steadyNow();
                    anim.durationSec  = currentDurationSec(kind);
                    anim.isOut        = true;
                    anim.trackLiveBox = false;
                    g_pGlobalState->activeAnims.push_back(std::move(anim));

                    if (isStash)
                        g_pGlobalState->statStash++;
                    else
                        g_pGlobalState->statMinimize++;

                    origFn(self, targetWs);
                    scheduleAnimFrame(pMon);
                    return;
                }
            }
        }
        origFn(self, targetWs);
        return;
    }

    // IN: special:minimized / special:stash -> normal workspace
    if (isOldSpecial && !isNewSpecial) {
        const std::string& oName        = oldWs->m_name;
        const bool         isMin        = (oName == "special:minimized" || oName.starts_with("special:minimized"));
        const bool         isStash      = (oName == "special:stash" || oName.starts_with("special:stash"));
        const bool         restAllowed  = isMin && getConfigInt(g_pGlobalState->cfgRestoreAnim, 1) == 1;
        const bool         stashAllowed = isStash && getConfigInt(g_pGlobalState->cfgStashAnim, 1) == 1;

        origFn(self, targetWs);

        if (restAllowed || stashAllowed) {
            if (pWin->m_realPosition)
                pWin->m_realPosition->warp(false);
            if (pWin->m_realSize)
                pWin->m_realSize->warp(false);
            if (pWin->m_alpha && !pWin->m_fadingOut)
                pWin->m_alpha->warp(false);

            auto pMon = targetWs->m_monitor.lock();
            if (!pMon)
                pMon = pWin->m_monitor.lock();

            if (pMon) {
                removeWindowState(pWin);

                CBox          iconBox{};
                EDockEdge     edge = EDGE_BOTTOM;
                EDockAnimKind kind = isStash ? ANIM_UNSTASH : ANIM_RESTORE;
                resolveIconBox(pWin, pMon, kind, iconBox, edge);

                SPendingInAnim pending;
                pending.pWindow        = pWin;
                pending.monId          = pMon->m_id;
                pending.kind           = kind;
                pending.iconBox        = iconBox;
                pending.edge           = edge;
                pending.queuedAt       = Time::steadyNow();
                pending.hasIconBox     = true;
                pending.failedCaptures = 0;
                g_pGlobalState->pendingInAnims.push_back(std::move(pending));

                scheduleAnimFrame(pMon);
            }
        }
        return;
    }

    origFn(self, targetWs);
}

void hkRenderWindow(CHyprRenderer* self, PHLWINDOW pWindow, PHLMONITOR pMonitor,
                    const Time::steady_tp& time, bool decorate, eRenderPassMode mode,
                    bool ignorePosition, bool standalone) {
    if (!g_pGlobalState || !g_pGlobalState->pRenderWindowHook)
        return;

    const auto origFn = reinterpret_cast<fnRenderWindow>(g_pGlobalState->pRenderWindowHook->m_original);

    if (g_pGlobalState->inSnapshot ||
        (g_pGlobalState->activeAnims.empty() && g_pGlobalState->pendingInAnims.empty()) ||
        !pWindow || pWindow->m_fadingOut) {
        origFn(self, pWindow, pMonitor, time, decorate, mode, ignorePosition, standalone);
        return;
    }

    for (const auto& pending : g_pGlobalState->pendingInAnims) {
        if ((!pMonitor || pending.monId == pMonitor->m_id) && pending.pWindow.lock() == pWindow)
            return;
    }

    for (const auto& anim : g_pGlobalState->activeAnims) {
        if (!anim.isOut && !anim.finished && (!pMonitor || anim.monId == pMonitor->m_id) && anim.pWindow.lock() == pWindow)
            return;
    }

    origFn(self, pWindow, pMonitor, time, decorate, mode, ignorePosition, standalone);
}

void onOpenWindow(const std::any& data) {
    if (!isAnimationsGloballyEnabled() || getConfigInt(g_pGlobalState->cfgOpenAnim, 1) != 1)
        return;

    const auto* pWinPtr = std::any_cast<PHLWINDOW>(&data);
    if (!pWinPtr || !*pWinPtr)
        return;
    const PHLWINDOW pWin = *pWinPtr;

    if (pWin->m_windowData.noAnim.valueOrDefault())
        return;
    if (pWin->m_fadingOut)
        return;
    if (pWin->isFullscreen())
        return;
    if (!pWin->m_workspace || pWin->m_workspace->m_isSpecialWorkspace || !pWin->m_workspace->isVisible())
        return;
    if (pWin->m_isX11 && pWin->isX11OverrideRedirect())
        return;

    const Vector2D initSz = pWin->m_realSize ? pWin->m_realSize->goal() : pWin->m_size;
    if (pWin->m_isFloating && initSz.x > 0.0 && initSz.y > 0.0 && (initSz.x < 64.0 || initSz.y < 64.0))
        return;

    auto pMon = pWin->m_monitor.lock();
    if (!pMon && g_pCompositor)
        pMon = g_pCompositor->m_lastMonitor.lock();
    if (!pMon)
        return;

    // Avoid duplicating if already pending/active
    removeWindowState(pWin);

    SPendingInAnim pending;
    pending.pWindow        = pWin;
    pending.monId          = pMon->m_id;
    pending.kind           = ANIM_OPEN;
    pending.queuedAt       = Time::steadyNow();
    pending.hasIconBox     = false;
    pending.failedCaptures = 0;
    g_pGlobalState->pendingInAnims.push_back(std::move(pending));

    scheduleAnimFrame(pMon);
}

void onCloseWindow(const std::any& data) {
    if (!g_pGlobalState)
        return;
    const auto* pWinPtr = std::any_cast<PHLWINDOW>(&data);
    if (!pWinPtr || !*pWinPtr)
        return;
    const PHLWINDOW pWin = *pWinPtr;

    std::erase_if(g_pGlobalState->pendingInAnims, [&](const SPendingInAnim& p) {
        return p.pWindow.lock() == pWin;
    });
    for (auto& anim : g_pGlobalState->activeAnims) {
        if (anim.pWindow.lock() == pWin) {
            anim.trackLiveBox = false;
            if (!anim.isOut) {
                anim.finished = true;
                anim.pWindow.reset();
                if (g_pHyprRenderer && g_pCompositor) {
                    if (const auto m = g_pCompositor->getMonitorFromID(anim.monId))
                        g_pHyprRenderer->damageMonitor(m);
                }
            }
        }
    }
}

void writeCarrierHoverState(const char* stateStr) {
    const char* rt = getenv("XDG_RUNTIME_DIR");
    if (!rt || !rt[0])
        return;
    const std::string path = std::string(rt) + "/carrier-drag-hover";
    const int         fd   = open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_NONBLOCK, 0644);
    if (fd >= 0) {
        (void)write(fd, stateStr, strlen(stateStr));
        close(fd);
    }
}

bool isMouseOverStash(Vector2D& outMouse) {
    if (!g_pInputManager || !g_pCompositor)
        return false;
    outMouse        = g_pInputManager->getMouseCoordsInternal();
    const auto mMon = g_pCompositor->getMonitorFromVector(outMouse);
    if (!mMon)
        return false;
    CBox      stashLocal{};
    EDockEdge stashEdge = EDGE_BOTTOM;
    if (!resolveIndependentStashBox(mMon, stashLocal, stashEdge))
        return false;
    const double     gx  = mMon->m_position.x + stashLocal.x;
    const double     gy  = mMon->m_position.y + stashLocal.y;
    constexpr double PAD = 42.0;
    return outMouse.x >= gx - PAD && outMouse.x <= gx + stashLocal.w + PAD &&
           outMouse.y >= gy - PAD && outMouse.y <= gy + stashLocal.h + PAD;
}

void updateDragHoverState() {
    if (!g_pGlobalState || !g_pInputManager)
        return;
    const bool isMoving = (g_pInputManager->m_dragMode == MBIND_MOVE);
    Vector2D   mouse{};
    const bool over = isMoving && isMouseOverStash(mouse);
    if (over != g_pGlobalState->dragOverStash) {
        g_pGlobalState->dragOverStash = over;
        writeCarrierHoverState(over ? "1\n" : "0\n");
    }
}

void checkAndStashDraggedWindow(bool fromRelease) {
    if (!g_pGlobalState || !g_pInputManager || !g_pCompositor || !g_pKeybindManager)
        return;

    const bool isMoving = (g_pInputManager->m_dragMode == MBIND_MOVE);
    if (isMoving) {
        auto dragged = g_pInputManager->m_currentlyDraggedWindow.lock();
        if (!dragged)
            dragged = g_pCompositor->m_lastWindow.lock();
        if (dragged) {
            g_pGlobalState->lastDraggedWin  = dragged;
            g_pGlobalState->wasDraggingMove = true;
        }
        updateDragHoverState();
    }

    if (!g_pGlobalState->wasDraggingMove)
        return;

    if (!fromRelease && isMoving)
        return;

    g_pGlobalState->wasDraggingMove = false;
    auto droppedWin = g_pGlobalState->lastDraggedWin.lock();
    g_pGlobalState->lastDraggedWin.reset();
    if (!droppedWin)
        droppedWin = g_pCompositor->m_lastWindow.lock();
    if (!droppedWin || !droppedWin->m_isMapped || droppedWin->m_fadingOut) {
        if (g_pGlobalState->dragOverStash) {
            g_pGlobalState->dragOverStash = false;
            writeCarrierHoverState("0\n");
        }
        return;
    }
    if (droppedWin->m_workspace &&
        (droppedWin->m_workspace->m_name == "special:stash" || droppedWin->m_workspace->m_name.starts_with("special:stash"))) {
        if (g_pGlobalState->dragOverStash) {
            g_pGlobalState->dragOverStash = false;
            writeCarrierHoverState("0\n");
        }
        return;
    }

    Vector2D mouse{};
    if (isMouseOverStash(mouse)) {
        g_pGlobalState->dragOverStash = false;
        writeCarrierHoverState("2\n");
        if (g_pInputManager->m_dragMode == MBIND_MOVE) {
            auto mouseDisp = g_pKeybindManager->m_dispatchers.find("mouse");
            if (mouseDisp != g_pKeybindManager->m_dispatchers.end())
                mouseDisp->second("0movewindow");
        }
        auto moveDisp = g_pKeybindManager->m_dispatchers.find("movetoworkspacesilent");
        if (moveDisp != g_pKeybindManager->m_dispatchers.end()) {
            const std::string arg = std::format("special:stash,address:0x{:x}",
                                                reinterpret_cast<uintptr_t>(droppedWin.get()));
            moveDisp->second(arg);
        }
    } else if (g_pGlobalState->dragOverStash) {
        g_pGlobalState->dragOverStash = false;
        writeCarrierHoverState("0\n");
    }
}

void processPreRender(PHLMONITOR pMon) {
    if (!g_pGlobalState || !pMon || !g_pHyprRenderer || !g_pGlobalState->renderer)
        return;

    checkAndStashDraggedWindow(false);

    const auto    now                     = Time::steadyNow();
    int           capturedThisFrame       = 0;
    constexpr int MAX_CAPTURES_PER_FRAME  = 8;

    // 1. Capture queued IN animations before beginRender
    for (auto it = g_pGlobalState->pendingInAnims.begin(); it != g_pGlobalState->pendingInAnims.end();) {
        if (it->monId != pMon->m_id) {
            ++it;
            continue;
        }

        const PHLWINDOW pWin = it->pWindow.lock();
        const double    age  = std::chrono::duration<double>(now - it->queuedAt).count();
        if (!pWin || pWin->m_fadingOut || age > 1.0) {
            it = g_pGlobalState->pendingInAnims.erase(it);
            g_pHyprRenderer->damageMonitor(pMon);
            continue;
        }

        if (it->kind == ANIM_OPEN && (!pWin->m_workspace || !pWin->m_workspace->isVisible() || pWin->isFullscreen())) {
            it = g_pGlobalState->pendingInAnims.erase(it);
            g_pHyprRenderer->damageMonitor(pMon);
            continue;
        }

        if (!pWin->m_isMapped || pWin->isHidden() || !pWin->m_wlSurface || !pWin->m_wlSurface->exists()) {
            ++it;
            continue;
        }

        const auto surfRes = pWin->m_wlSurface->resource();
        if (!surfRes || surfRes->m_current.bufferSize.x < 4 || surfRes->m_current.bufferSize.y < 4) {
            if (surfRes)
                surfRes->frame(now);
            ++it;
            continue;
        }

        if (it->kind == ANIM_OPEN || it->kind == ANIM_RESTORE || it->kind == ANIM_UNSTASH) {
            it->readyFrames++;
            const Vector2D goalSz = pWin->m_realSize ? pWin->m_realSize->goal() : pWin->m_size;
            bool           sizedToGoal = false;
            if (it->kind == ANIM_OPEN) {
                // Tiled windows in crowded layouts may have a buffer larger than their tile slot (min surface size);
                // only require >= 85% of goal (or >= 16px) so small tiles never stall or cancel.
                sizedToGoal =
                    (goalSz.x < 16.0 || surfRes->m_current.size.x >= goalSz.x * 0.85) &&
                    (goalSz.y < 16.0 || surfRes->m_current.size.y >= goalSz.y * 0.85);
            } else {
                // Restore/unstash may shrink a previously full-width or maximized window (e.g. 1896 -> 941);
                // wait briefly for the client to commit the resized buffer instead of capturing stale geometry.
                const double tolX = std::max(16.0, goalSz.x * 0.10);
                const double tolY = std::max(16.0, goalSz.y * 0.10);
                sizedToGoal =
                    (goalSz.x < 16.0 || std::abs(surfRes->m_current.size.x - goalSz.x) <= tolX) &&
                    (goalSz.y < 16.0 || std::abs(surfRes->m_current.size.y - goalSz.y) <= tolY);
            }
            const bool   isLarge = (goalSz.x >= 1200.0 || goalSz.y >= 800.0);
            const double maxWait = (it->kind == ANIM_OPEN) ? 0.14 : (isLarge ? 0.28 : 0.14);
            const int    minReady = (it->kind == ANIM_OPEN) ? 2 : 1;
            const bool   settled = (age >= maxWait) || (it->readyFrames >= minReady && sizedToGoal);
            if (!settled) {
                surfRes->frame(now);
                ++it;
                continue;
            }
            if ((it->kind == ANIM_RESTORE || it->kind == ANIM_UNSTASH) && !sizedToGoal) {
                // Client did not commit a matching buffer in time; skip animation instead of
                // capturing a stale/mismatched window texture (cropped or skewed on maximized windows).
                it = g_pGlobalState->pendingInAnims.erase(it);
                scheduleAnimFrame(pMon);
                continue;
            }
        }

        if (capturedThisFrame >= MAX_CAPTURES_PER_FRAME) {
            surfRes->frame(now);
            ++it;
            continue;
        }

        // Force-warp native Hyprland open/workspace anims & opacity to goal before snapshot
        if (pWin->m_realPosition)
            pWin->m_realPosition->warp(false);
        if (pWin->m_realSize)
            pWin->m_realSize->warp(false);
        if (pWin->m_alpha && pWin->m_isMapped && !pWin->m_fadingOut)
            pWin->m_alpha->setValueAndWarp(1.0f);
        if (pWin->m_activeInactiveAlpha)
            pWin->m_activeInactiveAlpha->warp(false);
        if (pWin->m_movingToWorkspaceAlpha)
            pWin->m_movingToWorkspaceAlpha->warp(false);
        if (pWin->m_movingFromWorkspaceAlpha)
            pWin->m_movingFromWorkspaceAlpha->warp(false);

        pWin->updateWindowDecos();

        const CBox curBox = CDockFxRenderer::windowVisualBox(pWin);
        if (curBox.w < 16.0 || curBox.h < 16.0) {
            ++it;
            continue;
        }

        // Resolve iconBox once (consuming launchHints once) when ready to capture
        CBox      resolvedIcon = it->iconBox;
        EDockEdge resolvedEdge = it->edge;
        if (!it->hasIconBox) {
            resolveIconBox(pWin, pMon, it->kind, resolvedIcon, resolvedEdge);
            it->iconBox    = resolvedIcon;
            it->edge       = resolvedEdge;
            it->hasIconBox = true;
        }

        CBox   winLocalBox{};
        GLuint fbo = 0, tex = 0;
        int    capW = 0, capH = 0;

        if (g_pGlobalState->renderer->captureWindowTexture(pWin, pMon, winLocalBox, fbo, tex, capW, capH)) {
            size_t monActiveCount = 0;
            for (const auto& active : g_pGlobalState->activeAnims) {
                if (active.monId == pMon->m_id)
                    monActiveCount++;
            }
            while (monActiveCount >= 16) {
                auto oldestIt = std::find_if(g_pGlobalState->activeAnims.begin(), g_pGlobalState->activeAnims.end(),
                                             [&](const SDockAnim& a) { return a.monId == pMon->m_id; });
                if (oldestIt == g_pGlobalState->activeAnims.end())
                    break;
                g_pHyprRenderer->makeEGLCurrent();
                g_pGlobalState->renderer->destroyAnimGL(*oldestIt);
                g_pGlobalState->activeAnims.erase(oldestIt);
                monActiveCount--;
            }

            SDockAnim anim;
            anim.pWindow      = pWin;
            anim.monId        = pMon->m_id;
            anim.kind         = it->kind;
            anim.animImpl     = resolveAnimationFor(it->kind);
            anim.edge         = resolvedEdge;
            anim.winBox       = winLocalBox;
            anim.capturedBox  = winLocalBox;
            anim.iconBox      = resolvedIcon;
            anim.workspaceId  = pWin->m_workspace ? pWin->m_workspace->m_id : -1;
            anim.fbo          = fbo;
            anim.tex          = tex;
            anim.texW         = capW;
            anim.texH         = capH;
            anim.startTime    = now;
            anim.durationSec  = currentDurationSec(it->kind);
            anim.isOut        = false;
            anim.trackLiveBox = true;
            anim.finished     = false;
            g_pGlobalState->activeAnims.push_back(std::move(anim));

            capturedThisFrame++;
            surfRes->frame(now);

            if (it->kind == ANIM_OPEN)
                g_pGlobalState->statOpen++;
            else if (it->kind == ANIM_UNSTASH)
                g_pGlobalState->statUnstash++;
            else
                g_pGlobalState->statRestore++;

            it = g_pGlobalState->pendingInAnims.erase(it);
        } else {
            it->failedCaptures++;
            if (it->failedCaptures >= 3) {
                it = g_pGlobalState->pendingInAnims.erase(it);
                g_pHyprRenderer->damageMonitor(pMon);
            } else {
                ++it;
            }
        }
    }
}

void onPreRender(const std::any& data) {
    if (!g_pGlobalState || (g_pGlobalState->activeAnims.empty() && g_pGlobalState->pendingInAnims.empty()))
        return;

    if (const auto* pMonPtr = std::any_cast<PHLMONITOR>(&data); pMonPtr && *pMonPtr) {
        processPreRender(*pMonPtr);
        return;
    }

    if (g_pCompositor) {
        for (const auto& m : g_pCompositor->m_monitors) {
            if (m)
                processPreRender(m);
        }
    }
}

void onRender(const std::any& data) {
    if (!g_pGlobalState || (g_pGlobalState->activeAnims.empty() && g_pGlobalState->pendingInAnims.empty()))
        return;

    const auto* stagePtr = std::any_cast<eRenderStage>(&data);
    if (!stagePtr)
        return;

    const eRenderStage stage = *stagePtr;
    if (stage != RENDER_POST_WINDOWS && stage != RENDER_POST)
        return;

    if (!g_pHyprOpenGL || !g_pHyprRenderer)
        return;

    const auto pMon = g_pHyprOpenGL->m_renderData.pMonitor.lock();

    if (stage == RENDER_POST_WINDOWS) {
        if (!pMon)
            return;

        bool hasMonAnim = false;
        double minX = pMon->m_size.x, minY = pMon->m_size.y;
        double maxX = 0.0, maxY = 0.0;

        for (const auto& anim : g_pGlobalState->activeAnims) {
            if (anim.monId != pMon->m_id)
                continue;
            hasMonAnim = true;
            minX = std::min({minX, anim.winBox.x, anim.iconBox.x});
            minY = std::min({minY, anim.winBox.y, anim.iconBox.y});
            maxX = std::max({maxX, anim.winBox.x + anim.winBox.w, anim.iconBox.x + anim.iconBox.w});
            maxY = std::max({maxY, anim.winBox.y + anim.winBox.h, anim.iconBox.y + anim.iconBox.h});
        }

        if (hasMonAnim) {
            const double maxSpan = std::max(maxX - minX, maxY - minY);
            const double pad     = std::clamp(maxSpan * 0.18, 48.0, 260.0);
            minX = std::max(0.0, minX - pad);
            minY = std::max(0.0, minY - pad);
            maxX = std::min(pMon->m_size.x, maxX + pad);
            maxY = std::min(pMon->m_size.y, maxY + pad);
            CBox unionBox{minX, minY, std::max(16.0, maxX - minX), std::max(16.0, maxY - minY)};
            pMon->m_pendingFrame = true;
            g_pHyprRenderer->m_renderPass.add(makeUnique<CDockFxPassElement>(pMon, unionBox));
        }
    } else if (stage == RENDER_POST) {
        const auto now = Time::steadyNow();
        bool eglReady = false;
        std::vector<MONITORID> monsToDamage;

        auto queueDamageMon = [&](MONITORID mId) {
            if (std::find(monsToDamage.begin(), monsToDamage.end(), mId) == monsToDamage.end())
                monsToDamage.push_back(mId);
        };

        for (auto it = g_pGlobalState->activeAnims.begin(); it != g_pGlobalState->activeAnims.end();) {
            if (pMon && it->monId != pMon->m_id) {
                ++it;
                continue;
            }
            const float elapsed = std::chrono::duration<float>(now - it->startTime).count();
            const auto  pWin    = it->pWindow.lock();
            bool        invalidInWin = false;
            if (!it->isOut) {
                if (!pWin || !pWin->m_isMapped || pWin->m_fadingOut || pWin->isHidden() || pWin->isFullscreen() ||
                    !pWin->m_workspace || !pWin->m_workspace->isVisible() ||
                    (it->workspaceId != -1 && pWin->m_workspace->m_id != it->workspaceId)) {
                    invalidInWin = true;
                }
            }
            if (it->finished || invalidInWin || elapsed >= it->durationSec) {
                if (!eglReady) {
                    g_pHyprRenderer->makeEGLCurrent();
                    eglReady = true;
                }
                if (!it->isOut && pWin && pWin->m_isMapped && !pWin->m_fadingOut && !pWin->isHidden()) {
                    if (pWin->m_alpha)
                        pWin->m_alpha->setValueAndWarp(1.0f);
                }
                queueDamageMon(it->monId);
                if (g_pGlobalState->renderer)
                    g_pGlobalState->renderer->destroyAnimGL(*it);
                it = g_pGlobalState->activeAnims.erase(it);
            } else {
                queueDamageMon(it->monId);
                ++it;
            }
        }

        for (const auto& p : g_pGlobalState->pendingInAnims) {
            if (!pMon || p.monId == pMon->m_id)
                queueDamageMon(p.monId);
        }

        for (MONITORID mId : monsToDamage) {
            if (pMon && pMon->m_id == mId) {
                scheduleAnimFrame(pMon);
            } else if (g_pCompositor) {
                if (const auto m = g_pCompositor->getMonitorFromID(mId))
                    scheduleAnimFrame(m);
            }
        }
        if (g_pGlobalState->activeAnims.empty() && g_pGlobalState->pendingInAnims.empty()) {
            armAnimTimer(0);
        }
    }
}

std::string handleHyprCtl(eHyprCtlOutputFormat format, std::string args) {
    if (!g_pGlobalState)
        return "err: dockfx not initialized";

    std::istringstream iss(args);
    std::string        cmd;
    iss >> cmd;
    if (cmd == "dockfx")
        iss >> cmd;

    // `dockfx icons <monId> <edge> <key=x,y,w,h;...>`
    if (cmd == "icons") {
        MONITORID   monId = 0;
        std::string edgeStr;
        std::string payload;
        if (!(iss >> monId >> edgeStr))
            return "err: usage: dockfx icons <monId> <edge> <entries>";
        std::getline(iss >> std::ws, payload);

        const EDockEdge edge = parseEdge(edgeStr);
        std::unordered_map<std::string, SDockIconEntry> newMap;

        std::stringstream ss(payload);
        std::string       item;
        while (std::getline(ss, item, ';')) {
            if (item.empty())
                continue;
            const size_t eq = item.find('=');
            if (eq == std::string::npos || eq == 0)
                continue;
            std::string key  = toLowerAscii(item.substr(0, eq));
            std::string vals = item.substr(eq + 1);
            if (key == "_ns") {
                if (!vals.empty())
                    g_pGlobalState->dockNamespaces[monId] = vals;
                continue;
            }
            double      x = 0, y = 0, w = 40, h = 40;
            char        c1 = 0, c2 = 0, c3 = 0;
            std::istringstream vs(vals);
            if ((vs >> x >> c1 >> y >> c2 >> w >> c3 >> h) && c1 == ',' && c2 == ',' && c3 == ',') {
                newMap[key] = SDockIconEntry{x, y, w, h, edge};
            }
        }

        g_pGlobalState->dockIcons[monId] = std::move(newMap);
        g_pGlobalState->dockEdges[monId] = edge;
        return std::format("ok: mon={} edge={} icons={}", monId, edgeName(edge), g_pGlobalState->dockIcons[monId].size());
    }

    // `dockfx stash <monId> <edge> <namespace> <x> <y> <w> <h>`
    if (cmd == "stash") {
        MONITORID   monId = 0;
        std::string edgeStr, hostNs;
        double      x = 0, y = 0, w = 44, h = 44;
        if (!(iss >> monId >> edgeStr >> hostNs >> x >> y >> w >> h))
            return "err: usage: dockfx stash <monId> <edge> <namespace> <x> <y> <w> <h>";
        const EDockEdge edge = parseEdge(edgeStr);
        g_pGlobalState->stashIcons[monId]      = SDockIconEntry{x, y, w, h, edge};
        g_pGlobalState->stashNamespaces[monId] = hostNs;
        return std::format("ok: stash mon={} edge={} ns={}", monId, edgeName(edge), hostNs);
    }

    // `dockfx launch <monId> <edge> <appId> <x> <y> <w> <h> [namespace]`
    if (cmd == "launch") {
        MONITORID   monId = 0;
        std::string edgeStr, appId, hostNs;
        double      x = 0, y = 0, w = 40, h = 40;
        if (!(iss >> monId >> edgeStr >> appId >> x >> y >> w >> h))
            return "err: usage: dockfx launch <monId> <edge> <appId> <x> <y> <w> <h> [ns]";
        if (iss >> hostNs && !hostNs.empty())
            g_pGlobalState->dockNamespaces[monId] = hostNs;

        const auto now = Time::steadyNow();
        std::erase_if(g_pGlobalState->launchHints, [&](const SLaunchHint& hint) {
            return std::chrono::duration<double>(now - hint.ts).count() > 5.0;
        });

        SLaunchHint hint;
        hint.monId = monId;
        hint.appId = toLowerAscii(appId);
        hint.rect  = SDockIconEntry{x, y, w, h, parseEdge(edgeStr)};
        hint.ts    = now;
        g_pGlobalState->launchHints.push_back(std::move(hint));
        return "ok: launch hint queued";
    }

    const bool wantJson = (format == FORMAT_JSON || args.find("json") != std::string::npos || args.find("-j") != std::string::npos);

    // `dockfx list`
    if (cmd == "list") {
        const auto& anims = CDockAnimationRegistry::instance().list();
        if (wantJson) {
            std::string arr = "[";
            for (size_t i = 0; i < anims.size(); ++i) {
                if (!anims[i])
                    continue;
                if (i > 0)
                    arr += ",";
                arr += std::format(
                    "{{\"id\":\"{}\",\"label\":\"{}\",\"description\":\"{}\",\"shader_mode\":{}}}",
                    escapeJsonStr(anims[i]->id()),
                    escapeJsonStr(anims[i]->label()),
                    escapeJsonStr(anims[i]->description()),
                    anims[i]->shaderMode()
                );
            }
            arr += "]\n";
            return arr;
        }
        std::string out;
        for (const auto& a : anims) {
            if (!a)
                continue;
            out += std::format("{:<10} | {:<28} | {}\n", a->id(), a->label(), a->description());
        }
        return out;
    }

    size_t totalIcons = 0;
    for (const auto& [mId, mp] : g_pGlobalState->dockIcons)
        totalIcons += mp.size();

    const bool        enabled       = getConfigInt(g_pGlobalState->cfgEnabled, 1) == 1;
    const std::string mainStyle     = configuredMainStyleId();
    const std::string openStyle     = configuredOpenStyleId();
    const int         durMs         = getConfigInt(g_pGlobalState->cfgDurationMs, 340);
    const int         openDurMs     = getConfigInt(g_pGlobalState->cfgOpenDurationMs, 380);
    const bool        openAnim      = getConfigInt(g_pGlobalState->cfgOpenAnim, 1) == 1;
    const bool        minAnim       = getConfigInt(g_pGlobalState->cfgMinimizeAnim, 1) == 1;
    const bool        restAnim      = getConfigInt(g_pGlobalState->cfgRestoreAnim, 1) == 1;
    const bool        stashAnim     = getConfigInt(g_pGlobalState->cfgStashAnim, 1) == 1;
    const int         sheen         = getConfigInt(g_pGlobalState->cfgSheen, 35);
    const int         curveStrength = getConfigInt(g_pGlobalState->cfgCurveStrength, 85);

    if (wantJson) {
        const auto& anims = CDockAnimationRegistry::instance().list();
        std::string stylesArr = "[";
        for (size_t i = 0; i < anims.size(); ++i) {
            if (!anims[i])
                continue;
            if (i > 0)
                stylesArr += ",";
            stylesArr += std::format(
                "{{\"id\":\"{}\",\"label\":\"{}\",\"description\":\"{}\"}}",
                escapeJsonStr(anims[i]->id()),
                escapeJsonStr(anims[i]->label()),
                escapeJsonStr(anims[i]->description())
            );
        }
        stylesArr += "]";

        return std::format(
            "{{\"enabled\":{},\"style\":\"{}\",\"open_style\":\"{}\",\"available_styles\":{},\"duration_ms\":{},\"open_duration_ms\":{},\"open_anim\":{},\"minimize_anim\":{},\"restore_anim\":{},\"stash_anim\":{},\"sheen\":{},\"curve_strength\":{},\"active\":{},\"pending\":{},\"icons\":{},\"stat_open\":{},\"stat_minimize\":{},\"stat_restore\":{},\"stat_stash\":{},\"stat_unstash\":{},\"stat_frames\":{},\"snap_fail\":{}}}\n",
            enabled ? "true" : "false",
            escapeJsonStr(mainStyle),
            escapeJsonStr(openStyle),
            stylesArr,
            durMs,
            openDurMs,
            openAnim ? "true" : "false",
            minAnim ? "true" : "false",
            restAnim ? "true" : "false",
            stashAnim ? "true" : "false",
            sheen,
            curveStrength,
            g_pGlobalState->activeAnims.size(),
            g_pGlobalState->pendingInAnims.size(),
            totalIcons,
            g_pGlobalState->statOpen,
            g_pGlobalState->statMinimize,
            g_pGlobalState->statRestore,
            g_pGlobalState->statStash,
            g_pGlobalState->statUnstash,
            g_pGlobalState->statFrames,
            g_pGlobalState->statSnapFail
        );
    }

    const EDockEdge mon0Edge = g_pGlobalState->dockEdges.contains(0) ? g_pGlobalState->dockEdges[0] : EDGE_BOTTOM;
    return std::format(
        "dockfx: enabled={} style={} open_style={} duration={}ms open_duration={}ms sheen={} curve={} edge0={} | active={} pending={} icons={} | open={} min={} rest={} stash={} unstash={} frames={} snap_fail={}\n",
        enabled ? 1 : 0,
        mainStyle,
        openStyle.empty() ? "inherit" : openStyle,
        durMs,
        openDurMs,
        sheen,
        curveStrength,
        edgeName(mon0Edge),
        g_pGlobalState->activeAnims.size(),
        g_pGlobalState->pendingInAnims.size(),
        totalIcons,
        g_pGlobalState->statOpen,
        g_pGlobalState->statMinimize,
        g_pGlobalState->statRestore,
        g_pGlobalState->statStash,
        g_pGlobalState->statUnstash,
        g_pGlobalState->statFrames,
        g_pGlobalState->statSnapFail
    );
}

} // namespace

SGlobalState::SGlobalState()  = default;
SGlobalState::~SGlobalState() = default;

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    PHANDLE = handle;

    const std::string HASH        = __hyprland_api_get_hash();
    const std::string CLIENT_HASH = __hyprland_api_get_client_hash();
    if (HASH != CLIENT_HASH) {
        HyprlandAPI::addNotification(PHANDLE, "[dockfx] ABI version mismatch between plugin and Hyprland.",
                                     CHyprColor{1.0f, 0.2f, 0.2f, 1.0f}, 5000.0f);
        throw std::runtime_error("[dockfx] ABI hash mismatch");
    }

    g_pGlobalState           = std::make_unique<SGlobalState>();
    g_pGlobalState->renderer = std::make_unique<CDockFxRenderer>();
    CDockAnimationRegistry::instance().registerBuiltins();

    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:enabled", Hyprlang::INT{1});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:style", Hyprlang::STRING{"genie"});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:open_style", Hyprlang::STRING{""});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:duration_ms", Hyprlang::INT{340});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:open_duration_ms", Hyprlang::INT{380});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:open_anim", Hyprlang::INT{1});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:minimize_anim", Hyprlang::INT{1});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:restore_anim", Hyprlang::INT{1});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:stash_anim", Hyprlang::INT{1});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:sheen", Hyprlang::INT{35});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:dockfx:curve_strength", Hyprlang::INT{85});

    g_pGlobalState->cfgEnabled        = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:enabled");
    g_pGlobalState->cfgStyle          = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:style");
    g_pGlobalState->cfgOpenStyle      = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:open_style");
    g_pGlobalState->cfgDurationMs     = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:duration_ms");
    g_pGlobalState->cfgOpenDurationMs = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:open_duration_ms");
    g_pGlobalState->cfgOpenAnim       = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:open_anim");
    g_pGlobalState->cfgMinimizeAnim   = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:minimize_anim");
    g_pGlobalState->cfgRestoreAnim    = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:restore_anim");
    g_pGlobalState->cfgStashAnim      = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:stash_anim");
    g_pGlobalState->cfgSheen          = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:sheen");
    g_pGlobalState->cfgCurveStrength  = HyprlandAPI::getConfigValue(PHANDLE, "plugin:dockfx:curve_strength");
    g_pGlobalState->cfgGlobalAnims    = HyprlandAPI::getConfigValue(PHANDLE, "animations:enabled");

    // Hook CWindow::moveToWorkspace
    void* addrMove = resolveHyprlandSymbol("_ZN7CWindow15moveToWorkspaceEN9Hyprutils6Memory14CSharedPointerI10CWorkspaceEE");
    if (!addrMove) {
        const auto matches = HyprlandAPI::findFunctionsByName(PHANDLE, "CWindow::moveToWorkspace");
        for (const auto& m : matches) {
            if (m.demangled.find("CWindow::moveToWorkspace") != std::string::npos) {
                addrMove = m.address;
                break;
            }
        }
    }
    if (!addrMove) {
        throw std::runtime_error("[dockfx] Failed to resolve CWindow::moveToWorkspace");
    }
    g_pGlobalState->pMoveToWorkspaceHook = HyprlandAPI::createFunctionHook(PHANDLE, addrMove, reinterpret_cast<void*>(&hkMoveToWorkspace));
    if (!g_pGlobalState->pMoveToWorkspaceHook || !g_pGlobalState->pMoveToWorkspaceHook->hook()) {
        throw std::runtime_error("[dockfx] Failed to hook CWindow::moveToWorkspace");
    }

    // Hook CHyprRenderer::renderWindow
    void* addrRenderWin = resolveHyprlandSymbol("_ZN13CHyprRenderer12renderWindowEN9Hyprutils6Memory14CSharedPointerI7CWindowEENS2_I8CMonitorEERKNSt6chrono10time_pointINS7_3_V212steady_clockENS7_8durationIlSt5ratioILl1ELl1000000000EEEEEEb15eRenderPassModebb");
    if (!addrRenderWin) {
        const auto matches = HyprlandAPI::findFunctionsByName(PHANDLE, "CHyprRenderer::renderWindow");
        for (const auto& m : matches) {
            if (m.demangled.find("CHyprRenderer::renderWindow") != std::string::npos) {
                addrRenderWin = m.address;
                break;
            }
        }
    }
    if (!addrRenderWin) {
        throw std::runtime_error("[dockfx] Failed to resolve CHyprRenderer::renderWindow");
    }
    g_pGlobalState->pRenderWindowHook = HyprlandAPI::createFunctionHook(PHANDLE, addrRenderWin, reinterpret_cast<void*>(&hkRenderWindow));
    if (!g_pGlobalState->pRenderWindowHook || !g_pGlobalState->pRenderWindowHook->hook()) {
        throw std::runtime_error("[dockfx] Failed to hook CHyprRenderer::renderWindow");
    }

    // Dynamic event callbacks
    g_pGlobalState->cbOpenWindow = HyprlandAPI::registerCallbackDynamic(PHANDLE, "openWindow",
        [](void*, SCallbackInfo&, std::any data) { onOpenWindow(data); });
    g_pGlobalState->cbCloseWindow = HyprlandAPI::registerCallbackDynamic(PHANDLE, "closeWindow",
        [](void*, SCallbackInfo&, std::any data) { onCloseWindow(data); });
    g_pGlobalState->cbPreRender = HyprlandAPI::registerCallbackDynamic(PHANDLE, "preRender",
        [](void*, SCallbackInfo&, std::any data) { onPreRender(data); });
    g_pGlobalState->cbRender = HyprlandAPI::registerCallbackDynamic(PHANDLE, "render",
        [](void*, SCallbackInfo&, std::any data) { onRender(data); });
    g_pGlobalState->cbMouseMove = HyprlandAPI::registerCallbackDynamic(PHANDLE, "mouseMove",
        [](void*, SCallbackInfo&, std::any) {
            if (g_pInputManager && g_pInputManager->m_dragMode == MBIND_MOVE) {
                auto dragged = g_pInputManager->m_currentlyDraggedWindow.lock();
                if (!dragged && g_pCompositor)
                    dragged = g_pCompositor->m_lastWindow.lock();
                if (dragged && g_pGlobalState) {
                    g_pGlobalState->lastDraggedWin  = dragged;
                    g_pGlobalState->wasDraggingMove = true;
                }
                updateDragHoverState();
            } else if (g_pGlobalState && g_pGlobalState->dragOverStash) {
                g_pGlobalState->dragOverStash = false;
                writeCarrierHoverState("0\n");
            }
        });
    g_pGlobalState->cbMouseButton = HyprlandAPI::registerCallbackDynamic(PHANDLE, "mouseButton",
        [](void*, SCallbackInfo&, std::any param) {
            try {
                const auto ev = std::any_cast<IPointer::SButtonEvent>(param);
                if (ev.state == WL_POINTER_BUTTON_STATE_RELEASED) {
                    checkAndStashDraggedWindow(true);
                }
            } catch (...) {}
        });

    g_pGlobalState->cbConfigReloaded = HyprlandAPI::registerCallbackDynamic(PHANDLE, "configReloaded",
        [](void*, SCallbackInfo&, std::any) { onConfigReloaded(); });

    if (g_pCompositor && g_pCompositor->m_wlEventLoop) {
        g_pGlobalState->pAnimTimer = wl_event_loop_add_timer(g_pCompositor->m_wlEventLoop, onAnimTimerTick, nullptr);
    }

    g_pGlobalState->pCtlCmd = HyprlandAPI::registerHyprCtlCommand(PHANDLE, SHyprCtlCommand{
        .name  = "dockfx",
        .exact = false,
        .fn    = handleHyprCtl,
    });

    return PLUGIN_DESCRIPTION_INFO{
        .name        = "hypr-dockfx",
        .description = "GPU-accelerated dock open, minimize, restore & stash animations",
        .author      = "tur",
        .version     = "1.0.0",
    };
}

APICALL EXPORT void PLUGIN_EXIT() {
    if (g_pHyprRenderer)
        g_pHyprRenderer->m_renderPass.removeAllOfType("CDockFxPassElement");

    if (g_pGlobalState) {
        g_pGlobalState->cbOpenWindow.reset();
        g_pGlobalState->cbCloseWindow.reset();
        g_pGlobalState->cbPreRender.reset();
        g_pGlobalState->cbRender.reset();
        g_pGlobalState->cbMouseMove.reset();
        g_pGlobalState->cbMouseButton.reset();
        g_pGlobalState->cbConfigReloaded.reset();
        if (g_pGlobalState->pAnimTimer) {
            wl_event_source_remove(g_pGlobalState->pAnimTimer);
            g_pGlobalState->pAnimTimer = nullptr;
        }

        if (g_pGlobalState->pRenderWindowHook) {
            HyprlandAPI::removeFunctionHook(PHANDLE, g_pGlobalState->pRenderWindowHook);
            g_pGlobalState->pRenderWindowHook = nullptr;
        }
        if (g_pGlobalState->pMoveToWorkspaceHook) {
            HyprlandAPI::removeFunctionHook(PHANDLE, g_pGlobalState->pMoveToWorkspaceHook);
            g_pGlobalState->pMoveToWorkspaceHook = nullptr;
        }
        if (g_pGlobalState->pCtlCmd) {
            HyprlandAPI::unregisterHyprCtlCommand(PHANDLE, g_pGlobalState->pCtlCmd);
            g_pGlobalState->pCtlCmd.reset();
        }

        if (g_pHyprRenderer)
            g_pHyprRenderer->makeEGLCurrent();

        if (g_pGlobalState->renderer) {
            for (auto& anim : g_pGlobalState->activeAnims)
                g_pGlobalState->renderer->destroyAnimGL(anim);
            g_pGlobalState->activeAnims.clear();
            g_pGlobalState->pendingInAnims.clear();
            g_pGlobalState->renderer->destroyAllGL();
            g_pGlobalState->renderer.reset();
        }
        g_pGlobalState.reset();
    }
    CDockAnimationRegistry::instance().clear();

    if (g_pHyprRenderer && g_pCompositor) {
        for (const auto& mon : g_pCompositor->m_monitors) {
            if (mon)
                g_pHyprRenderer->damageMonitor(mon);
        }
    }
}
