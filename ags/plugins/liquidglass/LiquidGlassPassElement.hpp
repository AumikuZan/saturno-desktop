#pragma once

#include "globals.hpp"
#include <hyprland/src/render/pass/PassElement.hpp>
#include <hyprland/src/render/Texture.hpp>
#include <hyprutils/math/Box.hpp>
#include <hyprutils/memory/SharedPtr.hpp>
#include <hyprutils/math/Region.hpp>

using namespace Hyprutils::Memory;
using namespace Hyprutils::Math;

struct SLiquidGlassSurfaceParams {
    PHLMONITORREF pMonitor;
    SP<CTexture>  uiTexture;
    CBox          logicalBox;
    float         alpha        = 1.0f;
    int           rounding     = 0;
    float         roundPower   = 2.0f;
    bool          useAlphaMask = true;
    // 0=Background/Bottom (desktopwidgets), 1=Windows, 2=Top (bar0), 3=Overlay (Carrier/sideright)
    int           zLayer       = 2;
};

class CLiquidGlassPassElement : public IPassElement {
  public:
    explicit CLiquidGlassPassElement(SLiquidGlassSurfaceParams params);
    virtual ~CLiquidGlassPassElement() = default;

    virtual void                draw(const CRegion& damage) override;
    virtual bool                needsLiveBlur() override;
    virtual bool                needsPrecomputeBlur() override;
    virtual std::optional<CBox> boundingBox() override;
    virtual bool                disableSimplification() override { return true; }

    virtual const char*         passName() override {
        return "CLiquidGlassPassElement";
    }

  private:
    SLiquidGlassSurfaceParams m_params;
};

class CLiquidGlassBlurSyncElement : public IPassElement {
  public:
    explicit CLiquidGlassBlurSyncElement(const CBox& box) : m_logicalBox(box) {}
    virtual ~CLiquidGlassBlurSyncElement() = default;

    virtual void                draw(const CRegion& damage) override {}
    virtual bool                needsLiveBlur() override { return true; }
    virtual bool                needsPrecomputeBlur() override { return false; }
    virtual std::optional<CBox> boundingBox() override { return m_logicalBox; }

    virtual const char*         passName() override {
        return "CLiquidGlassBlurSyncElement";
    }

  private:
    CBox m_logicalBox;
};
