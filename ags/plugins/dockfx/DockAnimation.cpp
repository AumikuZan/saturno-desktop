#include "DockAnimation.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>

namespace {

std::string toLowerCopy(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    for (unsigned char c : s)
        out.push_back(static_cast<char>(std::tolower(c)));
    return out;
}

float easeInOutCubic(float t) {
    t = std::clamp(t, 0.0f, 1.0f);
    return t < 0.5f ? 4.0f * t * t * t : 1.0f - std::pow(-2.0f * t + 2.0f, 3.0f) * 0.5f;
}

float easeOutCubic(float t) {
    const float inv = 1.0f - std::clamp(t, 0.0f, 1.0f);
    return 1.0f - inv * inv * inv;
}

float easeOutBack(float t) {
    t = std::clamp(t, 0.0f, 1.0f);
    constexpr float c1 = 1.15f;
    constexpr float c3 = c1 + 1.0f;
    const float     u  = t - 1.0f;
    return 1.0f + c3 * u * u * u + c1 * u * u;
}

float smoothIN(float rawT) {
    // rawT: 0 (open start, at icon) -> 1 (open end, full window); returns p: 1 -> 0
    const float pInv = 1.0f - std::clamp(rawT, 0.0f, 1.0f);
    return 0.65f * easeInOutCubic(pInv) + 0.35f * (1.0f - easeOutCubic(1.0f - pInv));
}

class CGenieAnimation final : public IDockAnimation {
  public:
    std::string_view id() const override { return "genie"; }
    std::string_view label() const override { return "Genie (Lámpara mágica)"; }
    std::string_view description() const override { return "Embudo curvado suave hacia el icono del dock"; }
    int              shaderMode() const override { return 0; }

    float evalProgress(float rawT, bool isOut) const override {
        return isOut ? easeInOutCubic(rawT) : smoothIN(rawT);
    }
};

class CScaleAnimation final : public IDockAnimation {
  public:
    std::string_view id() const override { return "scale"; }
    std::string_view label() const override { return "Scale (Zoom elástico)"; }
    std::string_view description() const override { return "Escalado proporcional con rebote suave al abrir"; }
    int              shaderMode() const override { return 1; }

    float evalProgress(float rawT, bool isOut) const override {
        return isOut ? easeInOutCubic(rawT) : smoothIN(rawT);
    }
};

class CSuctionAnimation final : public IDockAnimation {
  public:
    std::string_view id() const override { return "suction"; }
    std::string_view label() const override { return "Suction (Succión)"; }
    std::string_view description() const override { return "Arrastre asimétrico desde la esquina más cercana"; }
    int              shaderMode() const override { return 2; }

    float evalProgress(float rawT, bool isOut) const override {
        return isOut ? easeInOutCubic(rawT) : smoothIN(rawT);
    }
};

class CFoldAnimation final : public IDockAnimation {
  public:
    std::string_view id() const override { return "fold"; }
    std::string_view label() const override { return "Fold (Pliegue 3D)"; }
    std::string_view description() const override { return "Inclinación en perspectiva 3D con arco parabólico"; }
    int              shaderMode() const override { return 3; }

    float evalProgress(float rawT, bool isOut) const override {
        return isOut ? easeInOutCubic(rawT) : smoothIN(rawT);
    }
};

class CElasticAnimation final : public IDockAnimation {
  public:
    std::string_view id() const override { return "elastic"; }
    std::string_view label() const override { return "Elástico (Cinta fluida)"; }
    std::string_view description() const override { return "Estiramiento y compresión elástica hacia el dock"; }
    int              shaderMode() const override { return 4; }

    float evalProgress(float rawT, bool isOut) const override {
        if (isOut)
            return easeInOutCubic(rawT);
        const float b = easeOutBack(rawT);
        return std::clamp(1.0f - b, -0.04f, 1.0f);
    }

    void fillUniforms(const SDockAnimEvalParams& in, SDockAnimShaderUniforms& out) const override {
        IDockAnimation::fillUniforms(in, out);
        out.param0 = 0.22f; // elastic stretch intensity along dock axis
    }
};

class CBeamAnimation final : public IDockAnimation {
  public:
    std::string_view id() const override { return "beam"; }
    std::string_view label() const override { return "Haz de luz (Beam / TV)"; }
    std::string_view description() const override { return "Compresión luminosa tipo haz hacia el icono"; }
    int              shaderMode() const override { return 5; }

    float evalProgress(float rawT, bool isOut) const override {
        return isOut ? easeInOutCubic(rawT) : smoothIN(rawT);
    }

    void fillUniforms(const SDockAnimEvalParams& in, SDockAnimShaderUniforms& out) const override {
        IDockAnimation::fillUniforms(in, out);
        out.param0 = 0.55f; // pinch phase
        out.param1 = 0.45f; // luminous glow boost
    }
};

} // namespace

void IDockAnimation::fillUniforms(const SDockAnimEvalParams& in, SDockAnimShaderUniforms& out) const {
    out.progress      = evalProgress(in.rawT, in.isOut);
    out.rawT          = std::clamp(in.rawT, 0.0f, 1.0f);
    out.shaderMode    = shaderMode();
    out.param0        = 0.0f;
    out.param1        = 0.0f;
    out.param2        = 0.0f;
    out.param3        = 0.0f;
    out.sheen         = in.sheen;
    out.curveStrength = in.curveStrength;
}

CDockAnimationRegistry& CDockAnimationRegistry::instance() {
    static CDockAnimationRegistry s_reg;
    return s_reg;
}

void CDockAnimationRegistry::registerAnimation(std::unique_ptr<IDockAnimation> anim) {
    if (!anim)
        return;
    const std::string key = toLowerCopy(anim->id());
    for (auto& existing : m_anims) {
        if (existing && toLowerCopy(existing->id()) == key) {
            existing = std::move(anim);
            return;
        }
    }
    m_anims.push_back(std::move(anim));
}

void CDockAnimationRegistry::registerBuiltins() {
    if (m_builtinsRegistered)
        return;
    m_builtinsRegistered = true;
    registerAnimation(std::make_unique<CGenieAnimation>());
    registerAnimation(std::make_unique<CScaleAnimation>());
    registerAnimation(std::make_unique<CSuctionAnimation>());
    registerAnimation(std::make_unique<CFoldAnimation>());
    registerAnimation(std::make_unique<CElasticAnimation>());
    registerAnimation(std::make_unique<CBeamAnimation>());
}

const IDockAnimation* CDockAnimationRegistry::find(std::string_view id) const {
    if (m_anims.empty())
        return nullptr;
    const std::string key = toLowerCopy(id);
    if (!key.empty()) {
        for (const auto& a : m_anims) {
            if (a && toLowerCopy(a->id()) == key)
                return a.get();
        }
    }
    for (const auto& a : m_anims) {
        if (a && a->id() == "genie")
            return a.get();
    }
    return m_anims.front().get();
}

void CDockAnimationRegistry::clear() {
    m_anims.clear();
    m_builtinsRegistered = false;
}
