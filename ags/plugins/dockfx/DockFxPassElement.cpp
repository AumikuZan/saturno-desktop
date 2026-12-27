#include "DockFxPassElement.hpp"
#include "DockFxRenderer.hpp"

CDockFxPassElement::CDockFxPassElement(PHLMONITORREF pMonitor, const CBox& bbox)
    : m_monitor(std::move(pMonitor)), m_bbox(bbox) {}

void CDockFxPassElement::draw(const CRegion& /*damage*/) {
    if (!g_pGlobalState || !g_pGlobalState->renderer)
        return;
    const auto pMon = m_monitor.lock();
    if (!pMon)
        return;
    g_pGlobalState->renderer->renderMonitorAnims(pMon);
}
