#pragma once

#include "globals.hpp"
#include <hyprland/src/render/pass/PassElement.hpp>
#include <hyprutils/math/Box.hpp>
#include <hyprutils/math/Region.hpp>

class CDockFxPassElement : public IPassElement {
  public:
    CDockFxPassElement(PHLMONITORREF pMonitor, const CBox& bbox);
    virtual ~CDockFxPassElement() = default;

    virtual void                draw(const CRegion& damage) override;
    virtual bool                needsLiveBlur() override { return false; }
    virtual bool                needsPrecomputeBlur() override { return false; }
    virtual std::optional<CBox> boundingBox() override { return m_bbox; }
    virtual bool                disableSimplification() override { return true; }

    virtual const char* passName() override {
        return "CDockFxPassElement";
    }

  private:
    PHLMONITORREF m_monitor;
    CBox          m_bbox;
};
