"""First-run Welcome & Quick-Start Guide window with Windows/Ubuntu profiles & real GLSL Liquid Glass showcase."""

from __future__ import annotations

import ctypes
import json
import math
import subprocess
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..core.runner import (
    AGS_CONFIG_DIR,
    AGS_STATE_DIR,
    ags_eval,
    build_clean_env,
    hyprctl_batch,
    run_bg_async,
    run_cmd_async,
    saturno_settings_cmd,
)
from ..core.theme_manager import ThemeManager
from ..core.widgets import InlineColorPickerButton, InlineModalOverlay, create_category_badge
from ..modules.color_theme import apply_hypr_visual_style, write_visual_style
from ..modules.system_stubs import _TuringAnimatedBadge

POSITIONS_CFG = AGS_CONFIG_DIR / "positions.json"
POSITIONS_STATE = AGS_STATE_DIR / "user" / "positions.json"
STARTMENU_CONFIG = AGS_STATE_DIR / "user" / "startmenu_config.json"
FXSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "fxset"
WELCOME_DONE_FLAG = Path.home() / ".local" / "state" / "turing" / "welcome_done"
DEFAULT_PINNED = ["kitty", "dolphin"]

GLASS_MATERIALS: list[tuple[str, str, int, dict]] = [
    (
        "frosted",
        "Liquid Glass",
        0,
        {"frost": 68, "refraction": 72, "dispersion": 44, "tint_alpha": 14, "tint_color": "#80E0B8", "grain": 0},
    ),
    (
        "clear",
        "Lente Clara",
        0,
        {"frost": 0, "refraction": 85, "dispersion": 62, "tint_alpha": 0, "tint_color": "#FFFFFF", "grain": 0},
    ),
    (
        "mineral",
        "Cristal Mineral",
        1,
        {"frost": 52, "refraction": 72, "dispersion": 44, "tint_alpha": 12, "tint_color": "#8CD1FA", "grain": 68},
    ),
]

_GL_VERTEX_SHADER_BODY = """
out vec2 v_uv;
void main() {
    vec2 pos = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
    v_uv = pos * 0.5 + 0.5;
    gl_Position = vec4(pos, 0.0, 1.0);
}
"""

_GL_FRAGMENT_SHADER_BODY = """
in vec2 v_uv;
out vec4 fragColor;

uniform vec2  u_res;
uniform float u_time;
uniform int   u_mode;   // 0=Liquid Glass, 1=Mineral Crystal
uniform float u_scale;
uniform float u_frost;
uniform float u_refraction;
uniform float u_dispersion;
uniform float u_tintAlpha;
uniform vec3  u_tintColor;
uniform float u_grain;

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

// Rich animated background scene (orbs + moving grid + diagonal ribbons)
// so real Snell 3D refraction & RGB chromatic dispersion are unmistakably visible.
vec3 evalScene(vec2 px, float t) {
    vec2 uv = px / max(u_res, vec2(1.0));
    vec3 col = mix(vec3(0.06, 0.08, 0.15), vec3(0.11, 0.08, 0.21), uv.x * 0.65 + uv.y * 0.35);

    // 3 gliding luminous orbs
    vec2 o1 = u_res * vec2(0.26 + 0.22 * sin(t * 0.85), 0.45 + 0.24 * cos(t * 1.05));
    vec2 o2 = u_res * vec2(0.74 + 0.20 * cos(t * 0.78), 0.54 + 0.22 * sin(t * 0.95));
    vec2 o3 = u_res * vec2(0.50 + 0.26 * sin(t * 0.62 + 1.6), 0.36 + 0.20 * cos(t * 1.2));
    float rad = 110.0 * u_scale;
    col += vec3(0.20, 0.76, 1.00) * exp(-dot(px - o1, px - o1) / (rad * rad * 0.65)) * 0.90;
    col += vec3(0.96, 0.30, 0.66) * exp(-dot(px - o2, px - o2) / (rad * rad * 0.72)) * 0.85;
    col += vec3(0.32, 0.92, 0.56) * exp(-dot(px - o3, px - o3) / (rad * rad * 0.58)) * 0.75;

    // Crisp moving grid lines & diagonal light band (makes lens curvature pop!)
    float stepPx = 26.0 * u_scale;
    float gx = abs(fract((px.x + t * 22.0 * u_scale) / stepPx) - 0.5);
    float gy = abs(fract((px.y - t * 10.0 * u_scale) / stepPx) - 0.5);
    float lineX = smoothstep(0.055, 0.012, gx);
    float lineY = smoothstep(0.055, 0.012, gy);
    col += vec3(0.92, 0.96, 1.0) * max(lineX, lineY) * 0.22;

    float rib = exp(-pow((uv.y - 0.5 - 0.22 * sin(uv.x * 5.0 - t * 1.2)) * 9.0, 2.0));
    col += vec3(1.0, 0.82, 0.48) * rib * 0.34;
    return clamp(col, 0.0, 1.0);
}

// Multi-tap frosted blur over the procedural scene
vec3 evalBlurredScene(vec2 px, float t, float radiusPx) {
    vec3 acc = evalScene(px, t) * 0.16;
    const int TAPS = 12;
    for (int i = 0; i < TAPS; ++i) {
        float ang = float(i) * 2.3999632; // golden angle
        float r = sqrt((float(i) + 0.5) / float(TAPS)) * radiusPx;
        acc += evalScene(px + vec2(cos(ang), sin(ang)) * r, t) * (0.84 / float(TAPS));
    }
    return acc;
}

void evalMineralCrystal(vec2 localPx, out vec2 outFacetNormal, out float outVeinMask, out float outMicaFlake) {
    vec2 uvCell = localPx / (22.0 * u_scale);
    vec2 iCell = floor(uvCell);
    vec2 fCell = fract(uvCell);
    float d1 = 8.0, d2 = 8.0;
    vec2 bestVec = vec2(0.0), bestId = vec2(0.0);
    for (int y = -1; y <= 1; ++y) {
        for (int x = -1; x <= 1; ++x) {
            vec2 nb = vec2(float(x), float(y));
            vec2 pt = nb + 0.15 + 0.70 * hash22(iCell + nb) - fCell;
            float dist = length(pt);
            if (dist < d1) { d2 = d1; d1 = dist; bestVec = pt; bestId = iCell + nb; }
            else if (dist < d2) { d2 = dist; }
        }
    }
    vec2 cellTilt = (hash22(bestId + vec2(17.3, 41.9)) - 0.5) * 2.0;
    float ridgeDist = max(0.0, d2 - d1);
    float smoothCell = smoothstep(0.0, 0.24, ridgeDist);
    outVeinMask = exp(-ridgeDist * 9.5);
    outFacetNormal = normalize(cellTilt * smoothCell * 0.70 - bestVec * 0.90 + vec2(1e-4));
    vec2 flakeRnd = hash22(floor(localPx / (3.5 * u_scale)));
    outMicaFlake = step(0.80, flakeRnd.x) * pow(flakeRnd.y, 1.8);
}

void evalRoundedBox(vec2 fragPx, vec4 boxRect, float radius, float bevelPx,
                    out float outMask, out float outRimProgress, out vec2 outInwardNormal) {
    vec2 center = boxRect.xy + boxRect.zw * 0.5;
    vec2 halfSize = boxRect.zw * 0.5;
    float r = clamp(radius, 0.0, min(halfSize.x, halfSize.y));
    vec2 rel = fragPx - center;
    vec2 sgn = sign(rel);
    vec2 q = abs(rel) - (halfSize - vec2(r));
    float dist = (q.x > 0.0 && q.y > 0.0) ? (length(q) - r) : (max(q.x, q.y) - r);

    float rNorm = clamp(max(r, bevelPx * 1.35), 1.0, min(halfSize.x, halfSize.y));
    vec2 qNorm = abs(rel) - (halfSize - vec2(rNorm));
    vec2 gradOut;
    if (qNorm.x > 0.0 && qNorm.y > 0.0) {
        gradOut = normalize(sgn * max(qNorm, vec2(1e-4)));
    } else {
        float diagBlend = smoothstep(-bevelPx * 0.85, bevelPx * 0.85, qNorm.x - qNorm.y);
        gradOut = normalize(vec2(sgn.x * diagBlend, sgn.y * (1.0 - diagBlend)) + sgn * 1e-4);
    }
    outMask = clamp(0.5 - dist, 0.0, 1.0);
    outRimProgress = clamp(-dist / max(bevelPx, 1.0), 0.0, 1.0);
    outInwardNormal = -gradOut;
}

void main() {
    vec2 fragPx = v_uv * u_res;
    vec3 bgCol = evalScene(fragPx, u_time);

    // Centered floating glass pill matching the real bar/panel geometry
    float pw = min(336.0 * u_scale, u_res.x - 48.0 * u_scale);
    float ph = 104.0 * u_scale;
    vec4 boxRect = vec4((u_res.x - pw) * 0.5, (u_res.y - ph) * 0.5, pw, ph);
    float radius = 22.0 * u_scale;
    float bevelPx = 22.0 * u_scale;

    float mask, rimProgress;
    vec2 inwardNormal;
    evalRoundedBox(fragPx, boxRect, radius, bevelPx, mask, rimProgress, inwardNormal);

    // Subtle soft ambient drop shadow outside the glass pill
    if (mask <= 0.001) {
        vec2 c = boxRect.xy + boxRect.zw * 0.5 - vec2(0.0, 4.0 * u_scale);
        vec2 q = abs(fragPx - c) - (boxRect.zw * 0.5 - vec2(radius));
        float d = max(length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - radius, 0.0);
        float sh = exp(-d / (14.0 * u_scale)) * 0.40;
        fragColor = vec4(bgCol * (1.0 - sh), 1.0);
        return;
    }

    // Physical parameters driven live from the compact preview controls
    float u_rim        = 0.85;
    float u_vibrancy   = 0.28;
    float u_contrast   = 1.10;
    float grainStrength = (u_mode == 1) ? max(0.30, u_grain) : 0.0;

    float bevelCurve = pow(1.0 - rimProgress, 1.75);
    float slope = bevelCurve * (0.45 + 3.15 * u_refraction);
    vec2 centerVec = (fragPx - (boxRect.xy + boxRect.zw * 0.5)) / max(boxRect.zw * 0.5, vec2(1.0));
    vec2 smoothDome2D = clamp(centerVec, vec2(-1.0), vec2(1.0)) * (1.0 - bevelCurve) * 0.18 * u_refraction;

    vec2 facetNormal = vec2(0.0);
    float veinMask = 0.0, micaFlake = 0.0;
    if (grainStrength > 0.001) {
        evalMineralCrystal(fragPx - boxRect.xy, facetNormal, veinMask, micaFlake);
    }

    vec2 combinedSlope2D = -inwardNormal * slope + smoothDome2D + facetNormal * grainStrength * (0.65 + 1.45 * u_refraction);
    vec3 N = normalize(vec3(combinedSlope2D, 1.0));
    vec3 I = vec3(0.0, 0.0, -1.0);

    float baseIOR = (u_mode == 1) ? 1.66 : 1.52;
    float dispDelta = u_dispersion * ((u_mode == 1) ? 0.44 : 0.32);

    vec2 refrR = refract(I, N, 1.0 / max(1.05, baseIOR - dispDelta)).xy;
    vec2 refrG = refract(I, N, 1.0 / baseIOR).xy;
    vec2 refrB = refract(I, N, 1.0 / (baseIOR + dispDelta)).xy;

    float lensThicknessPx = bevelPx * (1.25 + 3.10 * u_refraction) * (1.0 + 0.65 * u_frost);
    vec2 pxR = fragPx + refrR * lensThicknessPx;
    vec2 pxG = fragPx + refrG * lensThicknessPx;
    vec2 pxB = fragPx + refrB * lensThicknessPx;

    // LAYER 1: Real Snell 3D refraction & RGB dispersion
    vec3 layerDeformed;
    layerDeformed.r = evalScene(pxR, u_time).r;
    layerDeformed.g = evalScene(pxG, u_time).g;
    layerDeformed.b = evalScene(pxB, u_time).b;

    // LAYER 2: Frosted blur preserving crystal-clear meniscus bevel
    float meniscusLens = clamp(bevelCurve * 0.92 + veinMask * grainStrength * 0.72, 0.0, 0.92);
    vec3 col = layerDeformed;
    vec3 meniscusCaustic = vec3(0.0);
    if (u_frost > 0.002) {
        vec3 blurred = evalBlurredScene(pxG, u_time, (10.0 + 18.0 * u_frost) * u_scale);
        float topBlurOpacity = clamp(pow(u_frost, 0.72) * 1.12 * (1.0 - meniscusLens * 0.88), 0.0, 1.0);
        col = mix(layerDeformed, blurred, topBlurOpacity);
        meniscusCaustic = (layerDeformed - blurred) * meniscusLens * (0.78 + 0.65 * u_refraction);
    }

    vec3 localScene = col;

    // LAYER 3: Contrast & Vibrancy
    col = clamp((col - 0.5) * u_contrast + 0.5, 0.0, 1.0);
    float luma = dot(col, vec3(0.2126, 0.7152, 0.0722));
    col = clamp(mix(vec3(luma), col, 1.0 + u_vibrancy * 0.95), 0.0, 1.0);

    // LAYER 4: Physical Beer-Lambert optical absorption (no milky wash!)
    if (u_tintAlpha > 0.001) {
        vec3 absorbCoeff = -log(max(u_tintColor, vec3(0.04)));
        float opticalDepth = 1.0 + clamp(bevelCurve, 0.0, 1.0) * 1.15;
        col *= exp(-absorbCoeff * (u_tintAlpha * 2.4) * opticalDepth);
    }

    // LAYER 5: Top Fresnel reflections & caustics, subtly tinted by local scene
    vec3 localReflTint = mix(vec3(0.98, 0.99, 1.0), clamp(localScene * 1.35 + 0.22, 0.0, 1.0), 0.30);
    col = clamp(col + meniscusCaustic * mix(vec3(1.0), localReflTint, 0.30), 0.0, 1.0);

    if (u_mode == 1) {
        vec2 lightFacet = normalize(vec2(-0.58, 0.81));
        float facetDot = dot(facetNormal, lightFacet);
        col *= 1.0 + facetDot * grainStrength * 0.28;
        float facetHi = pow(max(facetDot, 0.0), 2.2);
        float veinGlow = veinMask * (0.30 + 0.48 * facetHi) * grainStrength;
        float flakeSparkle = micaFlake * (0.38 + 0.85 * bevelCurve) * grainStrength * 0.85;
        col = clamp(col + localReflTint * (veinGlow + facetHi * grainStrength * 0.16 + flakeSparkle * 0.75), 0.0, 1.0);
    }

    vec2 outward2D = -inwardNormal;
    vec2 lightMain = normalize(vec2(-0.62, 0.78));
    vec2 lightSub  = normalize(vec2( 0.62, -0.78));
    float dirMain = pow(max(dot(outward2D, lightMain), 0.0), 2.0);
    float dirSub  = pow(max(dot(outward2D, lightSub),  0.0), 2.8) * 0.58;
    float crispRim = exp(-rimProgress * 8.5);
    float softSheen = pow(1.0 - rimProgress, 3.5) * 0.24;
    float specular = crispRim * (0.28 + 0.98 * (dirMain + dirSub)) + softSheen * dirMain;
    col = clamp(col + localReflTint * specular * u_rim * 0.95, 0.0, 1.0);

    fragColor = vec4(mix(bgCol, col, mask), 1.0);
}
"""

_GL_VERTEX_SHADER = None


def _load_gl_api():
    """Resolve OpenGL/GLES entry points from libepoxy's global dispatch pointers."""
    from types import SimpleNamespace

    lib = ctypes.CDLL("libepoxy.so.0")

    def fn(name: str, res, *args):
        return ctypes.CFUNCTYPE(res, *args).in_dll(lib, f"epoxy_{name}")

    return SimpleNamespace(
        glCreateShader=fn("glCreateShader", ctypes.c_uint, ctypes.c_uint),
        glShaderSource=fn("glShaderSource", None, ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_int)),
        glCompileShader=fn("glCompileShader", None, ctypes.c_uint),
        glGetShaderiv=fn("glGetShaderiv", None, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_int)),
        glCreateProgram=fn("glCreateProgram", ctypes.c_uint),
        glAttachShader=fn("glAttachShader", None, ctypes.c_uint, ctypes.c_uint),
        glLinkProgram=fn("glLinkProgram", None, ctypes.c_uint),
        glGetProgramiv=fn("glGetProgramiv", None, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_int)),
        glDeleteShader=fn("glDeleteShader", None, ctypes.c_uint),
        glDeleteProgram=fn("glDeleteProgram", None, ctypes.c_uint),
        glUseProgram=fn("glUseProgram", None, ctypes.c_uint),
        glGetUniformLocation=fn("glGetUniformLocation", ctypes.c_int, ctypes.c_uint, ctypes.c_char_p),
        glUniform1f=fn("glUniform1f", None, ctypes.c_int, ctypes.c_float),
        glUniform1i=fn("glUniform1i", None, ctypes.c_int, ctypes.c_int),
        glUniform2f=fn("glUniform2f", None, ctypes.c_int, ctypes.c_float, ctypes.c_float),
        glUniform3f=fn("glUniform3f", None, ctypes.c_int, ctypes.c_float, ctypes.c_float, ctypes.c_float),
        glGenVertexArrays=fn("glGenVertexArrays", None, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)),
        glBindVertexArray=fn("glBindVertexArray", None, ctypes.c_uint),
        glDeleteVertexArrays=fn("glDeleteVertexArrays", None, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)),
        glDrawArrays=fn("glDrawArrays", None, ctypes.c_uint, ctypes.c_int, ctypes.c_int),
        glViewport=fn("glViewport", None, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int),
    )


class _RealLiquidGlassGLArea(Gtk.GLArea):
    """Real GPU-rendered Liquid Glass 2.0 preview running the actual Snell/Beer-Lambert GLSL shader."""

    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(-1, 182)
        self.set_hexpand(True)
        self.set_auto_render(True)
        self.set_required_version(3, 2)
        self._gl = None
        self._prog: int = 0
        self._vao: int = 0
        self._u_res: int = -1
        self._u_time: int = -1
        self._u_mode: int = -1
        self._u_scale: int = -1
        self._u_frost: int = -1
        self._u_refraction: int = -1
        self._u_dispersion: int = -1
        self._u_tint_alpha: int = -1
        self._u_tint_color: int = -1
        self._u_grain: int = -1
        self._mode_int: int = 0
        self._params: dict = {
            "frost": 68,
            "refraction": 72,
            "dispersion": 44,
            "tint_alpha": 14,
            "tint_color": "#80E0B8",
            "grain": 0,
        }
        self._t0: float = time.monotonic()
        self._ready: bool = False

        self.connect("realize", self._on_realize)
        self.connect("unrealize", self._on_unrealize)
        self.connect("render", self._on_render)

    def set_mode_index(self, idx: int) -> None:
        self._mode_int = int(idx)
        self.queue_render()

    def set_params(self, params: dict) -> None:
        self._params.update(params)
        self.queue_render()

    def _compile_shader(self, gl, stype: int, src: str) -> int:
        sid = gl.glCreateShader(stype)
        raw = src.encode("utf-8")
        c_src = ctypes.c_char_p(raw)
        c_len = ctypes.c_int(len(raw))
        gl.glShaderSource(sid, 1, ctypes.byref(c_src), ctypes.byref(c_len))
        gl.glCompileShader(sid)
        ok = ctypes.c_int(0)
        gl.glGetShaderiv(sid, 0x8B81, ctypes.byref(ok))  # GL_COMPILE_STATUS
        if not ok.value:
            gl.glDeleteShader(sid)
            return 0
        return sid

    def _on_realize(self, area: Gtk.GLArea) -> None:
        area.make_current()
        if area.get_error() is not None:
            return
        try:
            gl = _load_gl_api()
            ctx = area.get_context()
            use_es = bool(ctx and ctx.get_use_es())
            hdr = "#version 300 es\nprecision highp float;\n" if use_es else "#version 330 core\n"
            vs = self._compile_shader(gl, 0x8B31, hdr + _GL_VERTEX_SHADER_BODY)  # GL_VERTEX_SHADER
            fs = self._compile_shader(gl, 0x8B30, hdr + _GL_FRAGMENT_SHADER_BODY)  # GL_FRAGMENT_SHADER
            if not vs or not fs:
                if vs:
                    gl.glDeleteShader(vs)
                if fs:
                    gl.glDeleteShader(fs)
                return
            prog = gl.glCreateProgram()
            gl.glAttachShader(prog, vs)
            gl.glAttachShader(prog, fs)
            gl.glLinkProgram(prog)
            gl.glDeleteShader(vs)
            gl.glDeleteShader(fs)
            linked = ctypes.c_int(0)
            gl.glGetProgramiv(prog, 0x8B82, ctypes.byref(linked))  # GL_LINK_STATUS
            if not linked.value:
                gl.glDeleteProgram(prog)
                return
            vao = ctypes.c_uint(0)
            gl.glGenVertexArrays(1, ctypes.byref(vao))
            self._gl = gl
            self._prog = prog
            self._vao = vao.value
            self._u_res = gl.glGetUniformLocation(prog, b"u_res")
            self._u_time = gl.glGetUniformLocation(prog, b"u_time")
            self._u_mode = gl.glGetUniformLocation(prog, b"u_mode")
            self._u_scale = gl.glGetUniformLocation(prog, b"u_scale")
            self._u_frost = gl.glGetUniformLocation(prog, b"u_frost")
            self._u_refraction = gl.glGetUniformLocation(prog, b"u_refraction")
            self._u_dispersion = gl.glGetUniformLocation(prog, b"u_dispersion")
            self._u_tint_alpha = gl.glGetUniformLocation(prog, b"u_tintAlpha")
            self._u_tint_color = gl.glGetUniformLocation(prog, b"u_tintColor")
            self._u_grain = gl.glGetUniformLocation(prog, b"u_grain")
            self._ready = True
        except Exception:
            self._ready = False

    def _on_unrealize(self, area: Gtk.GLArea) -> None:
        if not self._ready or self._gl is None:
            return
        area.make_current()
        if area.get_error() is None:
            if self._vao:
                vao = ctypes.c_uint(self._vao)
                self._gl.glDeleteVertexArrays(1, ctypes.byref(vao))
                self._vao = 0
            if self._prog:
                self._gl.glDeleteProgram(self._prog)
                self._prog = 0
        self._ready = False

    def _on_render(self, area: Gtk.GLArea, _ctx) -> bool:
        if not self._ready or self._gl is None or not self._prog:
            return False
        scale = float(area.get_scale_factor() or 1)
        w = max(1, int(round(area.get_width() * scale)))
        h = max(1, int(round(area.get_height() * scale)))
        gl = self._gl
        gl.glViewport(0, 0, w, h)
        gl.glUseProgram(self._prog)
        gl.glUniform2f(self._u_res, float(w), float(h))
        gl.glUniform1f(self._u_time, float(time.monotonic() - self._t0))
        gl.glUniform1i(self._u_mode, self._mode_int)
        gl.glUniform1f(self._u_scale, scale)
        p = self._params
        gl.glUniform1f(self._u_frost, max(0.0, min(1.0, float(p.get("frost", 68)) / 100.0)))
        gl.glUniform1f(self._u_refraction, max(0.0, min(1.0, float(p.get("refraction", 72)) / 100.0)))
        gl.glUniform1f(self._u_dispersion, max(0.0, min(1.0, float(p.get("dispersion", 44)) / 100.0)))
        gl.glUniform1f(self._u_tint_alpha, max(0.0, min(0.5, float(p.get("tint_alpha", 14)) / 100.0)))
        hex_c = str(p.get("tint_color", "#80E0B8")).strip().lstrip("#")
        tr, tg, tb = 0.50, 0.88, 0.72
        if len(hex_c) == 6:
            try:
                rgb = int(hex_c, 16)
                tr = ((rgb >> 16) & 0xFF) / 255.0
                tg = ((rgb >> 8) & 0xFF) / 255.0
                tb = (rgb & 0xFF) / 255.0
            except ValueError:
                pass
        gl.glUniform3f(self._u_tint_color, tr, tg, tb)
        gl.glUniform1f(self._u_grain, max(0.0, min(1.0, float(p.get("grain", 0)) / 100.0)))
        gl.glBindVertexArray(self._vao)
        gl.glDrawArrays(0x0004, 0, 3)  # GL_TRIANGLES
        gl.glBindVertexArray(0)
        gl.glUseProgram(0)
        return True


def build_profile_positions(profile: str, win_style: str = "win11") -> tuple[dict, str]:
    """Return (positions_dict, startmenu_style) for 'windows' or 'ubuntu'."""
    pinned = list(DEFAULT_PINNED)
    try:
        if POSITIONS_CFG.exists():
            cur = json.loads(POSITIONS_CFG.read_text(encoding="utf-8"))
            if isinstance(cur, dict):
                for b in cur.values():
                    if isinstance(b, dict) and isinstance(b.get("pinned"), list) and b["pinned"]:
                        pinned = list(b["pinned"])
                        break
    except Exception:
        pass

    if profile == "ubuntu":
        positions = {
            "bar": {
                "pos": "top",
                "align": "center",
                "fill": True,
                "gap": 6,
                "thickness": 38,
                "pinned": [],
                "modules": [
                    {"id": "workspaces", "slot": "start"},
                    {"id": "system", "slot": "center"},
                    {"id": "indicators", "slot": "end"},
                ],
            },
            "dock": {
                "pos": "left",
                "align": "center",
                "fill": True,
                "gap": 6,
                "thickness": 58,
                "pinned": pinned,
                "modules": [
                    {"id": "dockapps", "slot": "center"},
                    {"id": "carrier", "slot": "end"},
                    {"id": "startmenu", "slot": "end", "style": "ubuntu"},
                ],
            },
        }
        return positions, "ubuntu"

    sm_style = "win10" if win_style == "win10" else "win11"
    positions = {
        "bar": {
            "pos": "bottom",
            "align": "center",
            "fill": True,
            "gap": 8,
            "thickness": 52,
            "pinned": pinned,
            "modules": [
                {"id": "workspaces", "slot": "start"},
                {"id": "startmenu", "slot": "center", "style": sm_style},
                {"id": "carrier", "slot": "center"},
                {"id": "dockapps", "slot": "center"},
                {"id": "system", "slot": "end"},
                {"id": "indicators", "slot": "end"},
            ],
        }
    }
    return positions, sm_style


def apply_desktop_profile(profile: str, win_style: str = "win11", reload_ags: bool = True) -> str:
    """Persist positions.json & startmenu_config.json for the chosen profile and reload bars."""
    positions, sm_style = build_profile_positions(profile, win_style=win_style)
    raw_pos = json.dumps(positions, indent=2) + "\n"
    for target, content in (
        (POSITIONS_CFG, raw_pos),
        (POSITIONS_STATE, raw_pos),
        (STARTMENU_CONFIG, json.dumps({"style": sm_style}, indent=2) + "\n"),
    ):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except OSError:
            pass

    if reload_ags:
        def _restart_ags() -> None:
            subprocess.run(["pkill", "-x", "ags"], check=False)
            subprocess.run(["pkill", "-f", "[a]gs-wrapped"], check=False)
            time.sleep(0.35)
            hyprctl_batch(["dispatch exec ags >/tmp/ags.log 2>&1"])

        run_bg_async(_restart_ags)
    return sm_style


def mark_welcome_done(done: bool = True) -> None:
    try:
        WELCOME_DONE_FLAG.parent.mkdir(parents=True, exist_ok=True)
        if done:
            WELCOME_DONE_FLAG.write_text("1\n", encoding="utf-8")
        else:
            WELCOME_DONE_FLAG.unlink(missing_ok=True)
    except OSError:
        pass


SHORTCUT_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Escritorio y menús",
        [
            ("Super", "Abrir Menú de Inicio / Aplicaciones"),
            ("Clic en reloj / indicadores", "Abrir Centro de Control y Notificaciones"),
            ("Alt + Tab", "Cambiar entre ventanas abiertas"),
            ("Super + 1..9", "Ir al escritorio correspondiente"),
            ("Super + Shift + 1..9", "Mover ventana activa a otro escritorio"),
        ],
    ),
    (
        "Aplicaciones y acciones rápidas",
        [
            ("Super + S", "Abrir Ajustes (Saturno Settings)"),
            ("Super + E", "Abrir gestor de archivos (Dolphin)"),
            ("Super + Q", "Abrir terminal (Kitty)"),
            ("Super + Shift + S", "Captura de pantalla de área"),
            ("Super + L", "Bloquear sesión (Hyprlock)"),
        ],
    ),
]


class LiquidGlassEffectsShowcase(Gtk.Box):
    """Real GPU-rendered Liquid Glass 2.0 showcase with a compact expandable material menu below."""

    def __init__(self, on_apply_live=None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._preset: str = "frosted"
        self._params: dict = dict(GLASS_MATERIALS[0][3])
        self._timer_id: int | None = None
        self._updating: bool = False
        self._on_apply_live = on_apply_live

        self._gl_area = _RealLiquidGlassGLArea()

        # Crisp HiDPI GTK4 label centered directly over the real GLSL glass pill
        self._overlay_title = Gtk.Label(label="Liquid Glass 2.0", xalign=0.5)
        self._overlay_sub = Gtk.Label(label="por el equipo de EKS", xalign=0.5)
        overlay_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
        )
        overlay_box.append(self._overlay_title)
        overlay_box.append(self._overlay_sub)
        overlay_css = Gtk.CssProvider()
        overlay_css.load_from_string(
            ".lg-showcase-title { color: #FFFFFF; font-size: 16px; font-weight: 800; "
            "text-shadow: 0 1px 3px rgba(0, 0, 0, 0.78), 0 0 8px rgba(0, 0, 0, 0.38); }\n"
            ".lg-showcase-sub { color: rgba(242, 246, 255, 0.90); font-size: 11px; font-weight: 600; "
            "text-shadow: 0 1px 3px rgba(0, 0, 0, 0.72); }"
        )
        self._overlay_title.add_css_class("lg-showcase-title")
        self._overlay_sub.add_css_class("lg-showcase-sub")
        for w in (self._overlay_title, self._overlay_sub):
            w.get_style_context().add_provider(overlay_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2)

        overlay = Gtk.Overlay()
        overlay.set_child(self._gl_area)
        overlay.add_overlay(overlay_box)
        overlay.set_measure_overlay(overlay_box, False)

        frame = Gtk.Frame()
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        frame.set_child(overlay)
        self.append(frame)

        # Action bar right below: expand compact materials menu + apply live
        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER)
        self._toggle_btn = Gtk.ToggleButton(label="Materiales y ajustes ▾")
        self._toggle_btn.add_css_class("pill")
        self._toggle_btn.connect("toggled", self._on_drawer_toggled)

        try_btn = Gtk.Button(label="Activar Liquid Glass 2.0")
        try_btn.add_css_class("suggested-action")
        try_btn.add_css_class("pill")
        try_btn.connect("clicked", lambda *_: self._apply_live())

        action_row.append(self._toggle_btn)
        action_row.append(try_btn)
        self.append(action_row)

        # Super-compact collapsible menu ONLY for tweaking this live sample
        self._revealer = Gtk.Revealer()
        self._revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self._revealer.set_transition_duration(180)
        self._revealer.set_reveal_child(False)

        drawer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        drawer.add_css_class("card")
        drawer.set_margin_top(2)
        drawer.set_margin_bottom(2)
        drawer.set_margin_start(4)
        drawer.set_margin_end(4)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.set_margin_top(10)
        inner.set_margin_bottom(10)
        inner.set_margin_start(12)
        inner.set_margin_end(12)

        # Material row
        mat_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mat_lbl = Gtk.Label(label="Material", xalign=0, hexpand=True)
        mat_lbl.add_css_class("caption")
        self._mat_btns: dict[str, Gtk.Button] = {}
        mat_pills = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for pid, label, _mat_idx, _defaults in GLASS_MATERIALS:
            mb = Gtk.Button(label=label)
            mb.add_css_class("pill")
            mb.add_css_class("caption")
            mb.connect("clicked", lambda _b, p=pid: self.set_material(p))
            self._mat_btns[pid] = mb
            mat_pills.append(mb)
        mat_row.append(mat_lbl)
        mat_row.append(mat_pills)
        inner.append(mat_row)

        # Compact 2-column sliders grid
        grid = Gtk.Grid(column_spacing=14, row_spacing=4, column_homogeneous=True)
        self._adjs: dict[str, Gtk.Adjustment] = {}
        slider_defs = [
            ("frost", "Escarcha", 0, 100, 0, 0),
            ("refraction", "Refracción", 0, 100, 1, 0),
            ("dispersion", "Dispersión RGB", 0, 100, 0, 1),
            ("tint_alpha", "Densidad color", 0, 50, 1, 1),
        ]
        for key, lbl_txt, mn, mx, col_i, row_i in slider_defs:
            cell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            l = Gtk.Label(label=lbl_txt, xalign=0)
            l.add_css_class("caption")
            l.set_size_request(88, -1)
            adj = Gtk.Adjustment(value=float(self._params[key]), lower=mn, upper=mx, step_increment=1, page_increment=5)
            sc = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, hexpand=True)
            sc.set_draw_value(False)
            adj.connect("value-changed", lambda a, k=key: self._on_slider(k, int(round(a.get_value()))))
            self._adjs[key] = adj
            cell.append(l)
            cell.append(sc)
            grid.attach(cell, col_i, row_i, 1, 1)
        inner.append(grid)

        # Compact glass color picker row (Beer-Lambert)
        col_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        col_lbl = Gtk.Label(label="Color óptico del cristal", xalign=0, hexpand=True)
        col_lbl.add_css_class("caption")
        self._color_btn = InlineColorPickerButton(
            self._params["tint_color"],
            title="Color del cristal",
            subtitle="Solo modifica esta vista previa de Liquid Glass 2.0",
            on_change=self._on_color_picked,
        )
        col_row.append(col_lbl)
        col_row.append(self._color_btn)
        inner.append(col_row)

        drawer.append(inner)
        self._revealer.set_child(drawer)
        self.append(self._revealer)

        self.set_material("frosted")

    def _on_drawer_toggled(self, btn: Gtk.ToggleButton) -> None:
        opened = btn.get_active()
        self._revealer.set_reveal_child(opened)
        btn.set_label("Ocultar materiales ▴" if opened else "Materiales y ajustes ▾")

    def set_material(self, preset_id: str) -> None:
        self._preset = preset_id
        meta = next((m for m in GLASS_MATERIALS if m[0] == preset_id), GLASS_MATERIALS[0])
        _pid, _lbl, mat_idx, defaults = meta
        self._params = dict(defaults)
        self._updating = True
        try:
            for k, adj in self._adjs.items():
                if k in self._params:
                    adj.set_value(float(self._params[k]))
            self._color_btn.set_hex_color_silent(self._params["tint_color"])
        finally:
            self._updating = False
        for pid, btn in self._mat_btns.items():
            if pid == preset_id:
                btn.add_css_class("suggested-action")
            else:
                btn.remove_css_class("suggested-action")
        self._overlay_sub.set_text(f"{_lbl} · por el equipo de EKS")
        self._gl_area.set_mode_index(mat_idx)
        self._gl_area.set_params(self._params)

    def _on_slider(self, key: str, val: int) -> None:
        if self._updating:
            return
        self._params[key] = val
        self._gl_area.set_params({key: val})

    def _on_color_picked(self, hex_color: str) -> None:
        self._params["tint_color"] = hex_color
        self._gl_area.set_params({"tint_color": hex_color})

    def set_running(self, active: bool) -> None:
        if active and self._timer_id is None:
            self._timer_id = GLib.timeout_add(16, self._tick)
        elif not active and self._timer_id is not None:
            try:
                GLib.source_remove(self._timer_id)
            except Exception:
                pass
            self._timer_id = None

    def _tick(self) -> bool:
        self._gl_area.queue_render()
        return True

    def _apply_live(self) -> None:
        if self._on_apply_live is not None:
            self._on_apply_live(self._preset, dict(self._params))


class WelcomeGuideWindow(Adw.ApplicationWindow):
    """Interactive 4-step Welcome & Quick-Start Guide for Turing OS (floats centered, no hyprbars)."""

    def __init__(self, app: Adw.Application, theme_manager: ThemeManager) -> None:
        super().__init__(application=app, title="Guía rápida de Turing OS")
        self.theme_manager = theme_manager
        self._selected_profile: str = self._detect_current_profile()
        self._win_style: str = "win11"
        self._step_idx: int = 0
        self._profile_cards: dict[str, Gtk.Button] = {}
        self._win_style_row: Adw.ComboRow | None = None
        self._effects_showcase: LiquidGlassEffectsShowcase | None = None
        self._welcome_badge: _TuringAnimatedBadge | None = None
        self._summary_lbl: Gtk.Label | None = None
        self._show_on_boot_chk: Gtk.CheckButton | None = None
        self._status_lbl: Gtk.Label | None = None

        self.set_default_size(760, 640)
        self.set_size_request(560, 480)
        self.add_css_class("saturno-window")
        self.theme_manager.attach_window(self)
        self.connect("close-request", self._on_close_request)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_start_title_buttons(False)
        header.set_show_end_title_buttons(True)
        header.set_decoration_layout(":close")
        header.set_title_widget(Adw.WindowTitle(title="Bienvenido a Turing OS", subtitle="Guía rápida y perfil de escritorio"))
        toolbar.add_top_bar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(18)
        root.set_margin_end(18)

        self._step_pills: list[Gtk.Label] = []
        step_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER)
        for title in ("1. Tu estilo", "2. Efectos", "3. Atajos", "4. Listo"):
            pill = Gtk.Label(label=title)
            pill.add_css_class("caption")
            pill.add_css_class("value-pill")
            self._step_pills.append(pill)
            step_bar.append(pill)
        root.append(step_bar)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self._stack.set_transition_duration(200)
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)

        self._stack.add_named(self._build_profile_step(), "step0")
        self._stack.add_named(self._build_effects_step(), "step1")
        self._stack.add_named(self._build_shortcuts_step(), "step2")
        self._stack.add_named(self._build_done_step(), "step3")
        root.append(self._stack)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._back_btn = Gtk.Button(label="Anterior")
        self._back_btn.add_css_class("pill")
        self._back_btn.connect("clicked", lambda *_: self._go_step(self._step_idx - 1))

        self._status_lbl = Gtk.Label(label="", xalign=0.5, hexpand=True)
        self._status_lbl.add_css_class("dim-label")
        self._status_lbl.add_css_class("caption")

        self._next_btn = Gtk.Button(label="Siguiente")
        self._next_btn.add_css_class("suggested-action")
        self._next_btn.add_css_class("pill")
        self._next_btn.connect("clicked", lambda *_: self._on_next_clicked())

        footer.append(self._back_btn)
        footer.append(self._status_lbl)
        footer.append(self._next_btn)
        root.append(footer)

        toolbar.set_content(root)
        self._modal_overlay = InlineModalOverlay(toolbar)
        self.set_content(self._modal_overlay)

        self._select_profile(self._selected_profile)
        self._go_step(0)

    def present_inline_modal(self, card: Gtk.Widget, max_width: int = 380, compact: bool = False):
        return self._modal_overlay.present_modal(card, max_width=max_width, compact=compact)

    def _on_close_request(self, *_args) -> bool:
        if self._effects_showcase is not None:
            self._effects_showcase.set_running(False)
        return False

    def _detect_current_profile(self) -> str:
        try:
            if STARTMENU_CONFIG.exists():
                st = json.loads(STARTMENU_CONFIG.read_text(encoding="utf-8"))
                if st.get("style") == "ubuntu":
                    return "ubuntu"
        except Exception:
            pass
        return "windows"

    def _build_profile_step(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_width(False)
        scroll.set_propagate_natural_height(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        self._welcome_badge = _TuringAnimatedBadge()
        box.append(self._welcome_badge)

        hero = Gtk.Label(label="¿De qué sistema vienes?", xalign=0.5)
        hero.add_css_class("title-2")
        sub = Gtk.Label(
            label="Adaptamos tus barras, posición de apps y menú de inicio al instante. Luego puedes cambiar todo libremente en Ajustes → Saturno.",
            xalign=0.5,
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        sub.add_css_class("dim-label")
        box.append(hero)
        box.append(sub)

        cards_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        cards_row.set_margin_top(6)

        specs = [
            (
                "windows",
                "Vengo de Windows",
                "Barra inferior unificada · Menú Inicio centrado · Atajos de Windows",
                "view-app-grid-symbolic",
                "primary",
                [
                    "Barra inferior completa con Inicio, Carrier y Apps al centro",
                    "Reloj, red, audio y notificaciones abajo a la derecha",
                    "Atajos familiares (Super, Alt+Tab, Super+E, Super+Shift+S)",
                ],
            ),
            (
                "ubuntu",
                "Vengo de Ubuntu",
                "Barra superior con hora centrada · Dock de apps a la izquierda · Menú Ubuntu",
                "view-grid-symbolic",
                "secondary",
                [
                    "Barra superior limpia con escritorios, hora centrada e indicadores",
                    "Barra izquierda vertical con tus apps ancladas y activas",
                    "Menú de aplicaciones pantalla completa con vista previa de escritorios",
                ],
            ),
        ]

        for pid, title, subtitle, icon, badge_style, bullets in specs:
            btn = Gtk.Button()
            btn.add_css_class("wallpaper-gallery-card")
            btn.add_css_class("flat")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            inner.set_margin_top(10)
            inner.set_margin_bottom(10)
            inner.set_margin_start(10)
            inner.set_margin_end(10)

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            top.append(create_category_badge(icon, badge_style, size=38))
            tcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            tl = Gtk.Label(label=title, xalign=0)
            tl.add_css_class("heading")
            sl = Gtk.Label(label=subtitle, xalign=0, wrap=True)
            sl.add_css_class("dim-label")
            sl.add_css_class("caption")
            tcol.append(tl)
            tcol.append(sl)
            top.append(tcol)
            inner.append(top)

            for btxt in bullets:
                bl = Gtk.Label(label=f"• {btxt}", xalign=0, wrap=True)
                bl.add_css_class("caption")
                inner.append(bl)

            btn.set_child(inner)
            btn.connect("clicked", lambda _b, p=pid: self._select_profile(p))
            self._profile_cards[pid] = btn
            cards_row.append(btn)

        box.append(cards_row)

        opt_group = Adw.PreferencesGroup()
        self._win_style_row = Adw.ComboRow(
            title="Estilo de menú de inicio (Windows)",
            subtitle="Elige entre el diseño moderno centrado o la vista clásica en lista",
            model=Gtk.StringList.new(["Windows 11 (Centrado con apps ancladas)", "Windows 10 (Clásico con lista lateral)"]),
        )
        self._win_style_row.connect("notify::selected", self._on_win_style_changed)
        opt_group.add(self._win_style_row)

        apply_now_row = Adw.ActionRow(
            title="Probar este perfil ahora mismo",
            subtitle="Aplica las barras y el menú de inicio en vivo sin cerrar esta guía",
        )
        apply_btn = Gtk.Button(label="Aplicar perfil", valign=Gtk.Align.CENTER)
        apply_btn.add_css_class("pill")
        apply_btn.connect("clicked", lambda *_: self._apply_current_profile())
        apply_now_row.add_suffix(apply_btn)
        opt_group.add(apply_now_row)
        box.append(opt_group)

        scroll.set_child(box)
        return scroll

    def _build_effects_step(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_width(False)
        scroll.set_propagate_natural_height(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        hero = Gtk.Label(label="Efectos al siguiente nivel", xalign=0.5)
        hero.add_css_class("title-2")
        sub = Gtk.Label(
            label='Solo en Turing tenemos "Liquid Glass 2.0" desarrollado por el equipo de EKS',
            xalign=0.5,
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        sub.add_css_class("dim-label")
        box.append(hero)
        box.append(sub)

        self._effects_showcase = LiquidGlassEffectsShowcase(on_apply_live=self._apply_effect_live)
        box.append(self._effects_showcase)

        scroll.set_child(box)
        return scroll

    def _apply_effect_live(self, mode: str, params: dict | None = None) -> None:
        write_visual_style("default", "auto")
        self.theme_manager.apply()
        ags_eval("globalThis.setVisualStyle && globalThis.setVisualStyle('default')", async_call=True)
        apply_hypr_visual_style("default")
        run_cmd_async([str(FXSET_SH), "glass", mode])
        if params:
            p = dict(params)
            tint_hex = str(p.get("tint_color", "#80E0B8")).strip().lstrip("#").upper()
            cmds = [
                f"keyword plugin:liquidglass:frost {int(p.get('frost', 68))}",
                f"keyword plugin:liquidglass:refraction {int(p.get('refraction', 72))}",
                f"keyword plugin:liquidglass:dispersion {int(p.get('dispersion', 44))}",
                f"keyword plugin:liquidglass:tint_alpha {int(p.get('tint_alpha', 0))}",
                f"keyword plugin:liquidglass:tint_color {tint_hex}",
                "liquidglass damage",
            ]
            run_bg_async(lambda: hyprctl_batch(cmds))
        label = next((m[1] for m in GLASS_MATERIALS if m[0] == mode), "Liquid Glass 2.0")
        if self._status_lbl is not None:
            self._status_lbl.set_text(f"✓ {label} aplicado en tu escritorio")

    def _build_shortcuts_step(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_width(False)
        scroll.set_propagate_natural_height(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        hero = Gtk.Label(label="Atajos y trucos clave", xalign=0.5)
        hero.add_css_class("title-2")
        box.append(hero)

        for section_title, items in SHORTCUT_SECTIONS:
            grp = Adw.PreferencesGroup(title=section_title)
            for keys, desc in items:
                row = Adw.ActionRow(title=desc)
                kbd = Gtk.Label(label=keys, valign=Gtk.Align.CENTER)
                kbd.add_css_class("value-pill")
                kbd.add_css_class("caption")
                row.add_suffix(kbd)
                grp.add(row)
            box.append(grp)

        tips_grp = Adw.PreferencesGroup(title="Personaliza tu escritorio cuando quieras")
        sat_row = Adw.ActionRow(
            title="Editor de barras Saturno",
            subtitle="Mueve barras arriba/abajo/izquierda/derecha o agrega widgets por separado",
        )
        sat_btn = Gtk.Button(label="Abrir Saturno", valign=Gtk.Align.CENTER)
        sat_btn.add_css_class("pill")
        sat_btn.connect("clicked", lambda *_: self._launch_settings_tab("saturno"))
        sat_row.add_suffix(sat_btn)
        tips_grp.add(sat_row)
        box.append(tips_grp)

        scroll.set_child(box)
        return scroll

    def _build_done_step(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, valign=Gtk.Align.CENTER)
        box.set_margin_top(16)
        box.set_margin_bottom(16)

        badge = create_category_badge("emblem-ok-symbolic", "primary", size=56)
        badge.set_halign(Gtk.Align.CENTER)
        box.append(badge)

        title = Gtk.Label(label="¡Todo listo para usar Turing OS!", xalign=0.5)
        title.add_css_class("title-1")
        box.append(title)

        self._summary_lbl = Gtk.Label(label="", xalign=0.5, wrap=True, justify=Gtk.Justification.CENTER)
        self._summary_lbl.add_css_class("dim-label")
        box.append(self._summary_lbl)

        self._show_on_boot_chk = Gtk.CheckButton(label="Volver a mostrar esta guía en el próximo inicio de sesión")
        self._show_on_boot_chk.set_halign(Gtk.Align.CENTER)
        self._show_on_boot_chk.set_active(False)
        box.append(self._show_on_boot_chk)

        open_btn = Gtk.Button(label="Abrir Ajustes completos")
        open_btn.add_css_class("pill")
        open_btn.set_halign(Gtk.Align.CENTER)
        open_btn.connect("clicked", lambda *_: self._launch_settings_tab(None))
        box.append(open_btn)
        return box

    def _select_profile(self, profile: str) -> None:
        self._selected_profile = profile
        for pid, btn in self._profile_cards.items():
            if pid == profile:
                btn.add_css_class("is-active")
            else:
                btn.remove_css_class("is-active")
        if self._win_style_row is not None:
            self._win_style_row.set_visible(profile == "windows")
        self._update_summary_text()

    def _on_win_style_changed(self, combo: Adw.ComboRow, _param) -> None:
        self._win_style = "win10" if combo.get_selected() == 1 else "win11"
        self._update_summary_text()

    def _update_summary_text(self) -> None:
        if self._summary_lbl is None:
            return
        if self._selected_profile == "ubuntu":
            self._summary_lbl.set_text(
                "Perfil seleccionado: Ubuntu\n"
                "Barra superior con reloj centrado, dock vertical a la izquierda y menú de aplicaciones pantalla completa."
            )
        else:
            st_lbl = "Windows 10" if self._win_style == "win10" else "Windows 11"
            self._summary_lbl.set_text(
                f"Perfil seleccionado: Windows ({st_lbl})\n"
                "Barra inferior unificada con menú de inicio, apps centradas y atajos estilo Windows."
            )

    def _apply_current_profile(self) -> None:
        try:
            sm = apply_desktop_profile(self._selected_profile, win_style=self._win_style, reload_ags=True)
            if self._status_lbl is not None:
                lbl = "Ubuntu" if self._selected_profile == "ubuntu" else f"Windows ({sm})"
                self._status_lbl.set_text(f"✓ Perfil {lbl} aplicado en vivo")
        except Exception as exc:
            if self._status_lbl is not None:
                self._status_lbl.set_text(f"Aviso al aplicar perfil: {exc}")

    def _launch_settings_tab(self, tab_id: str | None) -> None:
        cmd = saturno_settings_cmd("--tab", tab_id) if tab_id else saturno_settings_cmd()
        subprocess.Popen(cmd, env=build_clean_env(), start_new_session=True)

    def _go_step(self, idx: int) -> None:
        idx = max(0, min(3, idx))
        self._step_idx = idx
        self._stack.set_visible_child_name(f"step{idx}")
        self._back_btn.set_sensitive(idx > 0)
        self._next_btn.set_label("Empezar" if idx == 3 else "Siguiente")
        if self._effects_showcase is not None:
            self._effects_showcase.set_running(idx == 1)
        for i, pill in enumerate(self._step_pills):
            if i == idx:
                pill.add_css_class("accent")
                pill.remove_css_class("dim-label")
            else:
                pill.remove_css_class("accent")
                pill.add_css_class("dim-label")
        if idx == 0 and self._welcome_badge is not None:
            self._welcome_badge.replay()
        if idx == 3:
            self._update_summary_text()

    def _on_next_clicked(self) -> None:
        if self._step_idx == 0:
            self._apply_current_profile()
            self._go_step(1)
        elif self._step_idx < 3:
            self._go_step(self._step_idx + 1)
        else:
            keep_showing = bool(self._show_on_boot_chk.get_active()) if self._show_on_boot_chk else False
            mark_welcome_done(not keep_showing)
            if self._effects_showcase is not None:
                self._effects_showcase.set_running(False)
            self.close()
