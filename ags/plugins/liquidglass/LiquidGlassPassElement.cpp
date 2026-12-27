#include "LiquidGlassPassElement.hpp"
#include "LiquidGlassRenderer.hpp"

CLiquidGlassPassElement::CLiquidGlassPassElement(SLiquidGlassSurfaceParams params)
    : m_params(std::move(params)) {}

void CLiquidGlassPassElement::draw(const CRegion& damage) {
    if (!g_pGlobalState || !g_pGlobalState->renderer)
        return;
    g_pGlobalState->renderer->render(m_params, damage);
}

bool CLiquidGlassPassElement::needsLiveBlur() {
    return false;
}

bool CLiquidGlassPassElement::needsPrecomputeBlur() {
    return false;
}

std::optional<CBox> CLiquidGlassPassElement::boundingBox() {
    return m_params.logicalBox;
}
