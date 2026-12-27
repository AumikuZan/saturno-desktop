#include "globals.hpp"
#include "LiquidGlassRenderer.hpp"
#include "LiquidGlassPassElement.hpp"

#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/pass/Pass.hpp>
#include <hyprland/src/render/pass/SurfacePassElement.hpp>
#include <hyprland/src/desktop/LayerSurface.hpp>
#include <hyprland/src/desktop/Window.hpp>

#include <algorithm>
#include <string_view>
#include <dlfcn.h>
#include <link.h>
#include <elf.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>

class CInputManager;

namespace {

void* resolveHyprlandSymbol(const std::string& symName) {
    if (void* dyn = dlsym(RTLD_DEFAULT, symName.c_str()))
        return dyn;

    uintptr_t mainBase = 0;
    dl_iterate_phdr([](struct dl_phdr_info* info, size_t, void* data) -> int {
        if (info->dlpi_name == nullptr || info->dlpi_name[0] == '\0' || std::string(info->dlpi_name).find("Hyprland") != std::string::npos) {
            *reinterpret_cast<uintptr_t*>(data) = info->dlpi_addr;
            return 1;
        }
        return 0;
    }, &mainBase);

    int fd = open("/proc/self/exe", O_RDONLY);
    if (fd < 0) return nullptr;

    off_t size = lseek(fd, 0, SEEK_END);
    if (size <= 0) {
        close(fd);
        return nullptr;
    }
    char* map = (char*)mmap(nullptr, size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (map == MAP_FAILED) return nullptr;

    Elf64_Ehdr* ehdr = (Elf64_Ehdr*)map;
    Elf64_Shdr* shdrs = (Elf64_Shdr*)(map + ehdr->e_shoff);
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
        Elf64_Sym* syms = (Elf64_Sym*)(map + symtab->sh_offset);
        const char* strings = map + strtab->sh_offset;
        size_t count = symtab->sh_size / sizeof(Elf64_Sym);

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


using fnAddPass              = void (*)(CRenderPass*, UP<IPassElement>&&);
using fnOneBlurRadius        = float (*)(CRenderPass*);
using fnMouseMoveUnified     = void (*)(CInputManager*, uint32_t, bool, bool, std::optional<Vector2D>);
using fnGetMonitorFromCursor = PHLMONITOR (*)(CCompositor*);

static std::optional<Vector2D> s_activeMouseMoveOverridePos;

void hkMouseMoveUnified(CInputManager* self, uint32_t time, bool refocus, bool mouse, std::optional<Vector2D> overridePos) {
    if (!g_pGlobalState || !g_pGlobalState->pMouseMoveUnifiedHook)
        return;
    const auto origFn = reinterpret_cast<fnMouseMoveUnified>(g_pGlobalState->pMouseMoveUnifiedHook->m_original);
    const auto prevOverride = s_activeMouseMoveOverridePos;
    s_activeMouseMoveOverridePos = overridePos;
    origFn(self, time, refocus, mouse, overridePos);
    s_activeMouseMoveOverridePos = prevOverride;
}

PHLMONITOR hkGetMonitorFromCursor(CCompositor* self) {
    if (!g_pGlobalState || !g_pGlobalState->pGetMonitorFromCursorHook)
        return nullptr;
    if (s_activeMouseMoveOverridePos.has_value() && self) {
        g_pGlobalState->statTouchOverrides++;
        if (auto mon = self->getMonitorFromVector(*s_activeMouseMoveOverridePos))
            return mon;
    }
    const auto origFn = reinterpret_cast<fnGetMonitorFromCursor>(g_pGlobalState->pGetMonitorFromCursorHook->m_original);
    return origFn(self);
}

void damageAllMonitors() {
    if (!g_pHyprRenderer)
        return;
    for (const auto& mon : g_pCompositor->m_monitors) {
        if (mon)
            g_pHyprRenderer->damageMonitor(mon);
    }
}

int getConfigInt(Hyprlang::CConfigValue* cv, int fallback) {
    if (!cv)
        return fallback;
    try {
        const auto val = std::any_cast<Hyprlang::INT>(cv->getValue());
        return static_cast<int>(val);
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

bool matchesConfiguredNamespace(std::string_view ns, std::string_view csvPatterns) {
    if (ns.empty())
        return false;
    if (ns.starts_with("barcorner") || ns.starts_with("corner"))
        return false;

    size_t pos = 0;
    while (pos <= csvPatterns.size()) {
        const size_t comma = csvPatterns.find(',', pos);
        std::string_view token = (comma == std::string_view::npos)
            ? csvPatterns.substr(pos)
            : csvPatterns.substr(pos, comma - pos);

        while (!token.empty() && token.front() == ' ')
            token.remove_prefix(1);
        while (!token.empty() && token.back() == ' ')
            token.remove_suffix(1);

        if (!token.empty()) {
            if (token == "*" || ns == token || ns.starts_with(token))
                return true;
        }

        if (comma == std::string_view::npos)
            break;
        pos = comma + 1;
    }
    return false;
}

bool shouldApplyWindowLiquidGlass(PHLWINDOW pWin, const CBox& winBox) {
    if (!pWin || !g_pCompositor)
        return false;

    int floatingCount = 0;
    if (pWin->m_isFloating) {
        for (const auto& wRef : g_pCompositor->m_windowFocusHistory) {
            const auto w = wRef.lock();
            if (w && w->m_isMapped && !w->isHidden() && w->workspaceID() == pWin->workspaceID() && w->m_isFloating)
                floatingCount++;
        }
    }

    for (const auto& wRef : g_pCompositor->m_windowFocusHistory) {
        const auto w = wRef.lock();
        if (w == pWin)
            break;
        if (!w || !w->m_isMapped || w->isHidden() || w->workspaceID() != pWin->workspaceID())
            continue;

        const CBox upperBox = w->getFullWindowBoundingBox();
        const bool overlaps = upperBox.x < winBox.x + winBox.w &&
                              upperBox.x + upperBox.w > winBox.x &&
                              upperBox.y < winBox.y + winBox.h &&
                              upperBox.y + upperBox.h > winBox.y;
        if (!overlaps)
            continue;

        // Completely occluded by a higher Z-order window
        if (upperBox.x <= winBox.x && upperBox.y <= winBox.y &&
            upperBox.x + upperBox.w >= winBox.x + winBox.w &&
            upperBox.y + upperBox.h >= winBox.y + winBox.h) {
            return false;
        }

        // When > 2 floating windows are open, skip full-window FBO refraction/blur
        // on overlapped background floating windows to preserve hardware occlusion culling
        if (floatingCount > 2 && pWin != g_pCompositor->m_lastWindow.lock())
            return false;
    }

    return true;
}

void hkAddPass(CRenderPass* self, UP<IPassElement>&& elem) {
    if (!g_pGlobalState || !g_pGlobalState->pAddPassHook)
        return;

    const auto origAdd = reinterpret_cast<fnAddPass>(g_pGlobalState->pAddPassHook->m_original);

    const bool enabled = getConfigInt(g_pGlobalState->cfgEnabled, 0) == 1;

    if (!enabled || !elem || !g_pHyprRenderer || self != &g_pHyprRenderer->m_renderPass) {
        origAdd(self, std::move(elem));
        return;
    }

    g_pGlobalState->inRenderExecution = false;

    std::optional<CBox> syncBlurBox;

    if (elem->passName() && std::string_view(elem->passName()) == "CSurfacePassElement") {
        auto* surf = static_cast<CSurfacePassElement*>(elem.get());
        auto* proxy = reinterpret_cast<CSurfacePassElement::SRenderData*>(reinterpret_cast<char*>(surf) + sizeof(IPassElement));
        g_pGlobalState->statSurfaces++;
        if (proxy->pLS) g_pGlobalState->lastNs = proxy->pLS->m_namespace;
        const float effAlpha = proxy->alpha * proxy->fadeAlpha;
        const bool layersOn  = getConfigInt(g_pGlobalState->cfgLayers, 1) == 1;
        const bool windowsOn = getConfigInt(g_pGlobalState->cfgWindows, 0) == 1;

        if (proxy->pLS && layersOn) {
            const std::string_view ns = proxy->pLS->m_namespace;
            const std::string csv = getConfigStr(g_pGlobalState->cfgNamespaces, "bar,appdock,dock,dockpreview,sideright,sideleft,indicator,osd,osk,session,overview,cheatsheet,gtk-layer-shell");

            if (effAlpha > 0.004f && proxy->texture && matchesConfiguredNamespace(ns, csv)) {
                SLiquidGlassSurfaceParams p;
                p.pMonitor     = proxy->pMonitor;
                p.uiTexture    = proxy->texture;
                if (auto bbox = surf->boundingBox(); bbox.has_value())
                    p.logicalBox = *bbox;
                else
                    p.logicalBox = CBox{proxy->pos.x, proxy->pos.y, proxy->w, proxy->h};
                p.alpha        = effAlpha;
                p.rounding     = proxy->dontRound ? 0 : proxy->rounding;
                p.roundPower   = proxy->roundingPower;
                p.useAlphaMask = true;
                // 0=Background/Bottom, 2=Top, 3=Overlay
                p.zLayer       = (proxy->pLS->m_layer <= 1) ? 0 : (proxy->pLS->m_layer == 2 ? 2 : 3);

                proxy->blur           = false;
                proxy->discardMode    = 0;
                proxy->discardOpacity = 0.0f;

                syncBlurBox = p.logicalBox;
                g_pGlobalState->statAdded++;
                origAdd(self, makeUnique<CLiquidGlassPassElement>(std::move(p)));
            }
        } else if (proxy->pWindow && proxy->mainSurface && !proxy->popup && windowsOn) {
            if (effAlpha > 0.004f) {
                CBox winLogicalBox;
                if (auto bbox = surf->boundingBox(); bbox.has_value())
                    winLogicalBox = *bbox;
                else
                    winLogicalBox = CBox{proxy->pos.x, proxy->pos.y, proxy->w, proxy->h};

                if (shouldApplyWindowLiquidGlass(proxy->pWindow, winLogicalBox)) {
                    SLiquidGlassSurfaceParams p;
                    p.pMonitor     = proxy->pMonitor;
                    p.uiTexture    = proxy->texture;
                    p.logicalBox   = winLogicalBox;
                    p.alpha        = effAlpha;
                    p.rounding     = proxy->dontRound ? 0 : proxy->rounding;
                    p.roundPower   = proxy->roundingPower;
                    p.useAlphaMask = false;
                    p.zLayer       = 1;

                    // Liquid Glass uses its own optical engine: disable Hyprland's native blur
                    // and let the underlying Liquid Glass pass show through opaque app surfaces.
                    proxy->blur = false;
                    if (proxy->texture && proxy->texture->m_opaque && proxy->alpha > 0.88f)
                        proxy->alpha = 0.88f;

                    syncBlurBox = winLogicalBox;
                    g_pGlobalState->statAdded++;
                    origAdd(self, makeUnique<CLiquidGlassPassElement>(std::move(p)));
                }
            }
        }
    }

    origAdd(self, std::move(elem));
    if (syncBlurBox.has_value())
        origAdd(self, makeUnique<CLiquidGlassBlurSyncElement>(*syncBlurBox));
}

float hkOneBlurRadius(CRenderPass* self) {
    if (!g_pGlobalState || !g_pGlobalState->pBlurRadiusHook)
        return 0.0f;

    const auto origFn = reinterpret_cast<fnOneBlurRadius>(g_pGlobalState->pBlurRadiusHook->m_original);
    const float baseR = origFn(self);

    if (getConfigInt(g_pGlobalState->cfgEnabled, 0) != 1)
        return baseR;

    const float frost = std::clamp(static_cast<float>(getConfigInt(g_pGlobalState->cfgFrost, 78)) / 100.0f, 0.0f, 1.0f);
    // Keep blur/damage expansion radius large enough to cover the padded Kawase & meniscus sampling ROI
    return std::max(baseR, frost > 0.02f ? 48.0f : 28.0f);
}

} // namespace

extern "C" void lgRedirectRender(CLiquidGlassRenderer* oldSelf, const SLiquidGlassSurfaceParams& params) {
    if (g_pGlobalState && g_pGlobalState->renderer) {
        if (oldSelf && oldSelf->isCustomDirty()) {
            g_pGlobalState->renderer->requestCustomReload();
            oldSelf->clearCustomDirty();
        }
        g_pGlobalState->renderer->render(params);
    }
}

namespace {

std::vector<uintptr_t> findDynamicSymbolsInLoadedSO(std::string_view soSubstr, std::string_view symName, uintptr_t excludeAddr) {
    struct SSearch {
        std::string_view       soSubstr;
        std::string_view       symName;
        uintptr_t              excludeAddr;
        std::vector<uintptr_t> found;
    } search{soSubstr, symName, excludeAddr, {}};

    dl_iterate_phdr([](struct dl_phdr_info* info, size_t, void* data) -> int {
        auto* s = static_cast<SSearch*>(data);
        if (!info->dlpi_name || std::string_view(info->dlpi_name).find(s->soSubstr) == std::string_view::npos)
            return 0;

        const Elf64_Dyn* dyn = nullptr;
        for (int i = 0; i < info->dlpi_phnum; ++i) {
            if (info->dlpi_phdr[i].p_type == PT_DYNAMIC) {
                dyn = reinterpret_cast<const Elf64_Dyn*>(info->dlpi_addr + info->dlpi_phdr[i].p_vaddr);
                break;
            }
        }
        if (!dyn)
            return 0;

        uintptr_t symtabAddr = 0;
        uintptr_t strtabAddr = 0;
        size_t    strsz      = 0;

        for (const Elf64_Dyn* d = dyn; d->d_tag != DT_NULL; ++d) {
            if (d->d_tag == DT_SYMTAB)
                symtabAddr = d->d_un.d_ptr;
            else if (d->d_tag == DT_STRTAB)
                strtabAddr = d->d_un.d_ptr;
            else if (d->d_tag == DT_STRSZ)
                strsz = d->d_un.d_val;
        }
        if (!symtabAddr || !strtabAddr || !strsz)
            return 0;

        if (symtabAddr < info->dlpi_addr)
            symtabAddr += info->dlpi_addr;
        if (strtabAddr < info->dlpi_addr)
            strtabAddr += info->dlpi_addr;

        const auto* symtab = reinterpret_cast<const Elf64_Sym*>(symtabAddr);
        const auto* strtab = reinterpret_cast<const char*>(strtabAddr);
        const size_t maxSyms = (strtabAddr > symtabAddr)
            ? std::min<size_t>(8192, (strtabAddr - symtabAddr) / sizeof(Elf64_Sym))
            : 2048;

        for (size_t i = 0; i < maxSyms; ++i) {
            if (symtab[i].st_name >= strsz || symtab[i].st_value == 0)
                continue;
            if (std::string_view(strtab + symtab[i].st_name) == s->symName) {
                const uintptr_t candidate = info->dlpi_addr + symtab[i].st_value;
                if (candidate != s->excludeAddr) {
                    s->found.push_back(candidate);
                    break;
                }
            }
        }
        return 0;
    }, &search);

    return search.found;
}

} // namespace

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    PHANDLE = handle;

    const std::string HASH        = __hyprland_api_get_hash();
    const std::string CLIENT_HASH = __hyprland_api_get_client_hash();
    if (HASH != CLIENT_HASH) {
        HyprlandAPI::addNotification(PHANDLE, "[liquidglass] ABI version mismatch between plugin and Hyprland.",
                                     CHyprColor{1.0f, 0.2f, 0.2f, 1.0f}, 5000.0f);
        throw std::runtime_error("[liquidglass] ABI hash mismatch");
    }

    g_pGlobalState           = std::make_unique<SGlobalState>();
    g_pGlobalState->renderer = std::make_unique<CLiquidGlassRenderer>();

    // Register 0.52.2 configuration values
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:enabled", Hyprlang::INT{0});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:layers", Hyprlang::INT{1});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:windows", Hyprlang::INT{0});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:material", Hyprlang::INT{0});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:frost", Hyprlang::INT{78});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:refraction", Hyprlang::INT{68});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:dispersion", Hyprlang::INT{40});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:bevel", Hyprlang::INT{22});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:rim", Hyprlang::INT{75});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:vibrancy", Hyprlang::INT{22});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:contrast", Hyprlang::INT{105});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:grain", Hyprlang::INT{62});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:tint_alpha", Hyprlang::INT{5});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:tint_color", Hyprlang::STRING{"171F33"});
    HyprlandAPI::addConfigValue(PHANDLE, "plugin:liquidglass:namespaces",
        Hyprlang::STRING{"bar,appdock,dock,dockpreview,sideright,sideleft,indicator,osd,osk,session,overview,cheatsheet,gtk-layer-shell,saturno,wofi,rofi"});

    g_pGlobalState->cfgEnabled    = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:enabled");
    g_pGlobalState->cfgLayers     = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:layers");
    g_pGlobalState->cfgWindows    = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:windows");
    g_pGlobalState->cfgMaterial   = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:material");
    g_pGlobalState->cfgFrost      = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:frost");
    g_pGlobalState->cfgRefraction = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:refraction");
    g_pGlobalState->cfgDispersion = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:dispersion");
    g_pGlobalState->cfgBevel      = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:bevel");
    g_pGlobalState->cfgRim        = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:rim");
    g_pGlobalState->cfgVibrancy   = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:vibrancy");
    g_pGlobalState->cfgContrast   = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:contrast");
    g_pGlobalState->cfgGrain      = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:grain");
    g_pGlobalState->cfgTintAlpha  = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:tint_alpha");
    g_pGlobalState->cfgTintColor  = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:tint_color");
    g_pGlobalState->cfgNamespaces = HyprlandAPI::getConfigValue(PHANDLE, "plugin:liquidglass:namespaces");

    // Hook CRenderPass::add and CRenderPass::oneBlurRadius
    void* addrAdd = resolveHyprlandSymbol("_ZN11CRenderPass3addEON9Hyprutils6Memory14CUniquePointerI12IPassElementEE");
    if (!addrAdd) {
        const auto matches = HyprlandAPI::findFunctionsByName(PHANDLE, "CRenderPass::add");
        for (const auto& m : matches) {
            if (m.demangled.find("CRenderPass::add") != std::string::npos) {
                addrAdd = m.address;
                break;
            }
        }
    }

    if (addrAdd) {
        g_pGlobalState->pAddPassHook = HyprlandAPI::createFunctionHook(PHANDLE, addrAdd, reinterpret_cast<void*>(&hkAddPass));
        bool hooked = g_pGlobalState->pAddPassHook && g_pGlobalState->pAddPassHook->hook();
        if (!hooked) {
            // If an older build of libliquidglass.so is resident in memory holding addrAdd,
            // redirect the latest active CLiquidGlassRenderer::render dynamically to our updated renderer.
            auto myRenderFn = &CLiquidGlassRenderer::render;
            uintptr_t myRenderAddr = *reinterpret_cast<uintptr_t*>(&myRenderFn);
            auto oldRenderAddrs = findDynamicSymbolsInLoadedSO(
                "libliquidglass",
                "_ZN20CLiquidGlassRenderer6renderERK25SLiquidGlassSurfaceParams",
                myRenderAddr
            );
            for (uintptr_t oldRenderAddr : oldRenderAddrs) {
                auto* h = HyprlandAPI::createFunctionHook(
                    PHANDLE,
                    reinterpret_cast<void*>(oldRenderAddr),
                    reinterpret_cast<void*>(&lgRedirectRender)
                );
                if (h && h->hook()) {
                    g_pGlobalState->pRenderRedirectHook = h;
                    break;
                }
            }
        }
    }

    void* addrBlur = resolveHyprlandSymbol("_ZN11CRenderPass13oneBlurRadiusEv");
    if (!addrBlur) {
        const auto matches = HyprlandAPI::findFunctionsByName(PHANDLE, "oneBlurRadius");
        for (const auto& m : matches) {
            if (m.demangled.find("oneBlurRadius") != std::string::npos) {
                addrBlur = m.address;
                break;
            }
        }
    }

    if (addrBlur) {
        g_pGlobalState->pBlurRadiusHook = HyprlandAPI::createFunctionHook(PHANDLE, addrBlur, reinterpret_cast<void*>(&hkOneBlurRadius));
        if (g_pGlobalState->pBlurRadiusHook)
            g_pGlobalState->pBlurRadiusHook->hook();
    }

    // Hook CInputManager::mouseMoveUnified and CCompositor::getMonitorFromCursor
    // to fix Hyprland 0.52.2 multi-monitor touch layer-surface hit-testing when cursor is on another monitor
    void* addrMouseMove = resolveHyprlandSymbol("_ZN13CInputManager16mouseMoveUnifiedEjbbSt8optionalIN9Hyprutils4Math8Vector2DEE");
    if (!addrMouseMove) {
        const auto matches = HyprlandAPI::findFunctionsByName(PHANDLE, "mouseMoveUnified");
        for (const auto& m : matches) {
            if (m.demangled.find("CInputManager::mouseMoveUnified") != std::string::npos) {
                addrMouseMove = m.address;
                break;
            }
        }
    }
    if (addrMouseMove) {
        g_pGlobalState->pMouseMoveUnifiedHook = HyprlandAPI::createFunctionHook(PHANDLE, addrMouseMove, reinterpret_cast<void*>(&hkMouseMoveUnified));
        if (g_pGlobalState->pMouseMoveUnifiedHook && g_pGlobalState->pMouseMoveUnifiedHook->hook())
            g_pGlobalState->touchFixHooks++;
    }

    void* addrGetMon = resolveHyprlandSymbol("_ZN11CCompositor20getMonitorFromCursorEv");
    if (!addrGetMon) {
        const auto matches = HyprlandAPI::findFunctionsByName(PHANDLE, "getMonitorFromCursor");
        for (const auto& m : matches) {
            if (m.demangled.find("CCompositor::getMonitorFromCursor") != std::string::npos) {
                addrGetMon = m.address;
                break;
            }
        }
    }
    if (addrGetMon) {
        g_pGlobalState->pGetMonitorFromCursorHook = HyprlandAPI::createFunctionHook(PHANDLE, addrGetMon, reinterpret_cast<void*>(&hkGetMonitorFromCursor));
        if (g_pGlobalState->pGetMonitorFromCursorHook && g_pGlobalState->pGetMonitorFromCursorHook->hook())
            g_pGlobalState->touchFixHooks++;
    }

    auto ctlHandler = [](eHyprCtlOutputFormat format, std::string args) -> std::string {
        if (args.find("reload") != std::string::npos) {
            if (g_pGlobalState && g_pGlobalState->renderer) {
                g_pGlobalState->renderer->requestCustomReload();
                g_pGlobalState->renderer->invalidateAllBackgrounds();
            }
            damageAllMonitors();
            return "ok: reloaded custom material shader";
        }
        if (args.find("damage") != std::string::npos) {
            if (g_pGlobalState && g_pGlobalState->renderer)
                g_pGlobalState->renderer->invalidateAllBackgrounds();
            damageAllMonitors();
            return "ok: damaged monitors for liquidglass";
        }
        if (format == FORMAT_JSON || args.find("json") != std::string::npos || args.find("-j") != std::string::npos) {
            const bool en = getConfigInt(g_pGlobalState->cfgEnabled, 0) == 1;
            std::string tintColorStr = "#171F33";
            if (g_pGlobalState->cfgTintColor) {
                try {
                    const auto* s = std::any_cast<Hyprlang::STRING>(g_pGlobalState->cfgTintColor->getValue());
                    if (s && *s)
                        tintColorStr = s;
                } catch (...) {}
            }
            return std::format(
                "{{\"enabled\":{},\"material\":{},\"frost\":{},\"refraction\":{},\"dispersion\":{},\"bevel\":{},\"rim\":{},\"vibrancy\":{},\"contrast\":{},\"grain\":{},\"tint_alpha\":{},\"tint_color\":\"{}\"}}\n",
                en ? "true" : "false",
                getConfigInt(g_pGlobalState->cfgMaterial, 0),
                getConfigInt(g_pGlobalState->cfgFrost, 78),
                getConfigInt(g_pGlobalState->cfgRefraction, 68),
                getConfigInt(g_pGlobalState->cfgDispersion, 40),
                getConfigInt(g_pGlobalState->cfgBevel, 22),
                getConfigInt(g_pGlobalState->cfgRim, 75),
                getConfigInt(g_pGlobalState->cfgVibrancy, 22),
                getConfigInt(g_pGlobalState->cfgContrast, 105),
                getConfigInt(g_pGlobalState->cfgGrain, 62),
                getConfigInt(g_pGlobalState->cfgTintAlpha, 5),
                tintColorStr
            );
        }
        return std::format(
            "liquidglass: enabled={}, material={}, frost={}, refraction={}, dispersion={}, bevel={}, rim={}, grain={} | surfaces={} added={} drawn={} done={} lastBail={} lastNs={} touchHooks={} touchOverrides={}\n",
            getConfigInt(g_pGlobalState->cfgEnabled, 0),
            getConfigInt(g_pGlobalState->cfgMaterial, 0),
            getConfigInt(g_pGlobalState->cfgFrost, 78),
            getConfigInt(g_pGlobalState->cfgRefraction, 68),
            getConfigInt(g_pGlobalState->cfgDispersion, 40),
            getConfigInt(g_pGlobalState->cfgBevel, 22),
            getConfigInt(g_pGlobalState->cfgRim, 75),
            getConfigInt(g_pGlobalState->cfgGrain, 62),
            g_pGlobalState->statSurfaces, g_pGlobalState->statAdded, g_pGlobalState->statDrawn,
            g_pGlobalState->statDone, g_pGlobalState->lastBail, g_pGlobalState->lastNs,
            g_pGlobalState->touchFixHooks, g_pGlobalState->statTouchOverrides
        );
    };

    g_pGlobalState->pCtlCmd1 = HyprlandAPI::registerHyprCtlCommand(PHANDLE, SHyprCtlCommand{.name = "liquidglass",  .exact = false, .fn = ctlHandler});
    g_pGlobalState->pCtlCmd2 = HyprlandAPI::registerHyprCtlCommand(PHANDLE, SHyprCtlCommand{.name = "liquidglass2", .exact = false, .fn = ctlHandler});

    HyprlandAPI::addNotification(PHANDLE, "[liquidglass] 2.0 Optical Mode active & ready.",
                                 CHyprColor{0.2f, 0.9f, 0.7f, 1.0f}, 4000.0f);

    return PLUGIN_DESCRIPTION_INFO{
        .name        = "hypr-liquidglass",
        .description = "Physical Snell meniscus refraction, dispersion & frosted optical glass mode",
        .author      = "tur",
        .version     = "2.0.0",
    };
}

APICALL EXPORT void PLUGIN_EXIT() {
    if (g_pHyprRenderer) {
        g_pHyprRenderer->m_renderPass.removeAllOfType("CLiquidGlassPassElement");
        g_pHyprRenderer->m_renderPass.removeAllOfType("CLiquidGlassBlurSyncElement");
    }
    s_activeMouseMoveOverridePos.reset();
    if (g_pGlobalState) {
        if (g_pGlobalState->pGetMonitorFromCursorHook) {
            HyprlandAPI::removeFunctionHook(PHANDLE, g_pGlobalState->pGetMonitorFromCursorHook);
            g_pGlobalState->pGetMonitorFromCursorHook = nullptr;
        }
        if (g_pGlobalState->pMouseMoveUnifiedHook) {
            HyprlandAPI::removeFunctionHook(PHANDLE, g_pGlobalState->pMouseMoveUnifiedHook);
            g_pGlobalState->pMouseMoveUnifiedHook = nullptr;
        }
        if (g_pGlobalState->pRenderRedirectHook) {
            HyprlandAPI::removeFunctionHook(PHANDLE, g_pGlobalState->pRenderRedirectHook);
            g_pGlobalState->pRenderRedirectHook = nullptr;
        }
        if (g_pGlobalState->pAddPassHook) {
            HyprlandAPI::removeFunctionHook(PHANDLE, g_pGlobalState->pAddPassHook);
            g_pGlobalState->pAddPassHook = nullptr;
        }
        if (g_pGlobalState->pBlurRadiusHook) {
            HyprlandAPI::removeFunctionHook(PHANDLE, g_pGlobalState->pBlurRadiusHook);
            g_pGlobalState->pBlurRadiusHook = nullptr;
        }
        if (g_pGlobalState->pCtlCmd1) {
            HyprlandAPI::unregisterHyprCtlCommand(PHANDLE, g_pGlobalState->pCtlCmd1);
            g_pGlobalState->pCtlCmd1.reset();
        }
        if (g_pGlobalState->pCtlCmd2) {
            HyprlandAPI::unregisterHyprCtlCommand(PHANDLE, g_pGlobalState->pCtlCmd2);
            g_pGlobalState->pCtlCmd2.reset();
        }
        if (g_pGlobalState->renderer) {
            if (g_pHyprRenderer)
                g_pHyprRenderer->makeEGLCurrent();
            g_pGlobalState->renderer->destroyAllGL();
            g_pGlobalState->renderer.reset();
        }
        g_pGlobalState.reset();
    }
}
