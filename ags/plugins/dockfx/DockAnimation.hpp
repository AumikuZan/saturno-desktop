#pragma once

#include "globals.hpp"
#include <hyprutils/math/Box.hpp>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

struct SDockAnimEvalParams {
    CBox      winPx;
    CBox      iconPx;
    int       fbW           = 0;
    int       fbH           = 0;
    float     rawT          = 0.0f;
    EDockEdge edge          = EDGE_BOTTOM;
    bool      isOut         = true;
    float     curveStrength = 0.85f;
    float     sheen         = 0.35f;
};

struct SDockAnimShaderUniforms {
    float progress      = 0.0f; // 0.0 = full window, 1.0 = tucked into dock icon
    float rawT          = 0.0f; // raw normalized elapsed time [0, 1]
    int   shaderMode    = 0;
    float param0        = 0.0f;
    float param1        = 0.0f;
    float param2        = 0.0f;
    float param3        = 0.0f;
    float sheen         = 0.35f;
    float curveStrength = 0.85f;
};

/**
 * Base class for extensible DockFX window animations.
 * Subclass and register in CDockAnimationRegistry to add new easing curves,
 * shader parameterizations, or completely custom GLSL vertex/fragment programs.
 */
class IDockAnimation {
  public:
    virtual ~IDockAnimation() = default;

    virtual std::string_view id() const          = 0;
    virtual std::string_view label() const       = 0;
    virtual std::string_view description() const = 0;
    virtual int              shaderMode() const  = 0;

    virtual const char* customVertexGLSL() const { return nullptr; }
    virtual const char* customFragmentGLSL() const { return nullptr; }

    virtual float evalProgress(float rawT, bool isOut) const = 0;
    virtual void  fillUniforms(const SDockAnimEvalParams& in, SDockAnimShaderUniforms& out) const;
};

class CDockAnimationRegistry {
  public:
    static CDockAnimationRegistry& instance();

    void registerAnimation(std::unique_ptr<IDockAnimation> anim);
    void registerBuiltins();
    const IDockAnimation* find(std::string_view id) const;
    const std::vector<std::unique_ptr<IDockAnimation>>& list() const { return m_anims; }
    void clear();

  private:
    CDockAnimationRegistry() = default;
    std::vector<std::unique_ptr<IDockAnimation>> m_anims;
    bool                                         m_builtinsRegistered = false;
};
