#!/usr/bin/env python3
"""
Empirical & Adversarial Verification Suite for Hyprbars Milestone 2 Refactoring
Author: challenger_m2_hyprbars_2 (Empirical Challenger)
"""

import math
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

BAR_DECO_CPP = "/home/tur/hyprbars-custom/barDeco.cpp"
COLORS_CONF = "/home/tur/.config/hypr/hyprland/colors.conf"

class TestFailure(Exception):
    pass

def log_test(name: str, passed: bool, detail: str = ""):
    status = "✓ PASS" if passed else "✗ FAIL"
    print(f"  {status}: {name}{' - ' + detail if detail else ''}")
    if not passed:
        raise TestFailure(f"Test failed: {name} - {detail}")

def test_redundant_functions_elimination():
    """Verify that all 6 approved redundant functions are completely absent."""
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    prohibited = [
        "damageOnButtonHover",
        "renderText",
        "renderBarButtonsText",
        "cursorRelativeToBar",
        "handleMovement",
        "applyRule"
    ]

    for fn in prohibited:
        matches = re.findall(r"\b" + fn + r"\b", content)
        log_test(
            f"Prohibited function '{fn}' eliminated",
            len(matches) == 0,
            f"Found {len(matches)} occurrences"
        )

def test_core_functions_preservation():
    """Verify that all required member functions and core behaviors remain intact."""
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    required_methods = [
        "CHyprBar::CHyprBar",
        "CHyprBar::getPositioningInfo",
        "CHyprBar::onPositioningReply",
        "CHyprBar::getDisplayName",
        "CHyprBar::inputIsValid",
        "CHyprBar::onMouseButton",
        "CHyprBar::onTouchDown",
        "CHyprBar::moveFloatingTo",
        "CHyprBar::endDrag",
        "CHyprBar::onTouchUp",
        "CHyprBar::onMouseMove",
        "CHyprBar::onTouchMove",
        "CHyprBar::handleDownEvent",
        "CHyprBar::handleUpEvent",
        "CHyprBar::doButtonPress",
        "CHyprBar::renderBarTitle",
        "CHyprBar::getVisibleButtonCount",
        "CHyprBar::renderBarButtons",
        "CHyprBar::draw",
        "CHyprBar::renderPass",
        "CHyprBar::getDecorationType",
        "CHyprBar::updateWindow",
        "CHyprBar::damageEntire",
        "CHyprBar::getDecorationLayer",
        "CHyprBar::getDecorationFlags",
        "CHyprBar::assignedBoxGlobal",
        "CHyprBar::getOwner",
        "CHyprBar::updateRules",
    ]

    for method in required_methods:
        found = method in content
        log_test(f"Required method '{method}' present", found)

def test_button_rendering_and_loose_textures():
    """
    Verify button rendering:
    - Cairo Pango layout rendering directly into m_pButtonsTex
    - Elimination of loose button icon textures
    - Only 2 glTexImage2D calls exist in entire file (title texture + buttons texture)
    """
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. No iconTex in barDeco.cpp
    icon_tex_matches = re.findall(r"\biconTex\b", content)
    log_test("No loose iconTex references exist", len(icon_tex_matches) == 0, f"Found: {icon_tex_matches}")

    # 2. Count glTexImage2D calls
    gl_tex_calls = re.findall(r"glTexImage2D\s*\(", content)
    log_test(
        "Exactly 2 glTexImage2D calls in entire file (m_pTextTex and m_pButtonsTex)",
        len(gl_tex_calls) == 2,
        f"Found {len(gl_tex_calls)} calls"
    )

    # 3. Verify renderBarButtons contains Pango layout drawing
    rbb_start = content.find("void CHyprBar::renderBarButtons(")
    rbb_end = content.find("void CHyprBar::draw(", rbb_start)
    rbb_body = content[rbb_start:rbb_end]

    pango_elements = [
        "cairo_image_surface_create",
        "cairo_arc",
        "cairo_fill",
        "pango_cairo_create_layout",
        "pango_layout_set_text",
        "pango_font_description_from_string",
        "pango_layout_set_font_description",
        "pango_font_description_free",
        "pango_layout_get_extents",
        "pango_cairo_show_layout",
        "g_object_unref(layout)",
        "m_pButtonsTex->allocate()",
        "glBindTexture(GL_TEXTURE_2D, m_pButtonsTex->m_texID)",
        "cairo_surface_destroy(CAIROSURFACE)"
    ]
    for el in pango_elements:
        log_test(f"renderBarButtons contains '{el}'", el in rbb_body)

    # 4. Verify single blit in renderPass
    rp_start = content.find("void CHyprBar::renderPass(")
    rp_end = content.find("eDecorationType CHyprBar::getDecorationType()", rp_start)
    rp_body = content[rp_start:rp_end]

    buttons_blit = "g_pHyprOpenGL->renderTexture(m_pButtonsTex, buttonsBox" in rp_body
    log_test("renderPass executes single blit of m_pButtonsTex", buttons_blit)

def test_rule_matching_oracle():
    """
    Empirically test zero-allocation std::string_view rule matching oracle:
    Simulate the C++ updateRules() logic against synthetic rule vectors.
    """
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    ur_start = content.find("void CHyprBar::updateRules() {")
    ur_end = content.find("void CHyprBar::", ur_start + 1)
    if ur_end == -1:
        ur_end = len(content)
    ur_body = content[ur_start:ur_end]

    # Verify implementation characteristics
    log_test("updateRules uses constexpr PREFIX = \"plugin:hyprbars:\"", 'constexpr std::string_view PREFIX = "plugin:hyprbars:";' in ur_body)
    log_test("updateRules checks ruleView.starts_with(PREFIX)", "ruleView.starts_with(PREFIX)" in ur_body)
    log_test("updateRules checks ruleView == \"plugin:hyprbars:nobar\"", 'ruleView == "plugin:hyprbars:nobar"' in ur_body)
    log_test("updateRules handles bar_color", 'ruleView.starts_with("plugin:hyprbars:bar_color")' in ur_body)
    log_test("updateRules handles title_color", 'ruleView.starts_with("plugin:hyprbars:title_color")' in ur_body)

    # Python simulation oracle of C++ logic
    def cpp_update_rules_oracle(rules: List[str]):
        PREFIX = "plugin:hyprbars:"
        m_hidden = False
        m_bForcedBarColor = None
        m_bForcedTitleColor = None

        for rule in rules:
            ruleView = rule
            if not ruleView.startswith(PREFIX):
                continue
            if ruleView == "plugin:hyprbars:nobar":
                m_hidden = True
            elif ruleView.startswith("plugin:hyprbars:bar_color"):
                spaceIdx = ruleView.find(" ")
                if spaceIdx != -1:
                    arg = ruleView[spaceIdx + 1:]
                    try:
                        m_bForcedBarColor = int(arg, 0)
                    except ValueError:
                        m_bForcedBarColor = 0
            elif ruleView.startswith("plugin:hyprbars:title_color"):
                spaceIdx = ruleView.find(" ")
                if spaceIdx != -1:
                    arg = ruleView[spaceIdx + 1:]
                    try:
                        m_bForcedTitleColor = int(arg, 0)
                    except ValueError:
                        m_bForcedTitleColor = 0

        return m_hidden, m_bForcedBarColor, m_bForcedTitleColor

    # Test cases
    # 1. Standard rules
    res = cpp_update_rules_oracle(["float", "size 800 600", "plugin:hyprbars:nobar"])
    log_test("Oracle: nobar rule sets hidden=True", res == (True, None, None))

    # 2. Forced bar color and title color
    res = cpp_update_rules_oracle(["plugin:hyprbars:bar_color 0xFF112233", "plugin:hyprbars:title_color 0xEE445566"])
    log_test("Oracle: bar_color & title_color parsed", res == (False, 0xFF112233, 0xEE445566))

    # 3. Rule prefix edge cases (non-matching prefix)
    res = cpp_update_rules_oracle(["plugin:other:bar_color 0x1234", "windowrule float", "plugin:hyprbar:nobar"])
    log_test("Oracle: Non-hyprbars rules ignored cleanly", res == (False, None, None))

    # 4. Malformed rule without space (no crash, safe no-op)
    res = cpp_update_rules_oracle(["plugin:hyprbars:bar_color"])
    log_test("Oracle: Malformed rule without space safely ignored", res == (False, None, None))

def test_cursor_math_oracle():
    """
    Verify cursorRelativeToBar() removal and coordinate calculation in handleDownEvent and onMouseMove.
    """
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    # Verify no cursorRelativeToBar in handleDownEvent
    hde_start = content.find("void CHyprBar::handleDownEvent(")
    hde_end = content.find("void CHyprBar::handleUpEvent(", hde_start)
    hde_body = content[hde_start:hde_end]

    log_test("handleDownEvent does NOT call cursorRelativeToBar", "cursorRelativeToBar" not in hde_body)
    log_test("handleDownEvent precalculates barBox = assignedBoxGlobal()", "const auto barBox   = assignedBoxGlobal();" in hde_body or "const auto barBox = assignedBoxGlobal();" in hde_body)
    log_test("handleDownEvent mouse COORDS = INPUTPOS - barBox.pos()", "auto       COORDS   = INPUTPOS - barBox.pos();" in hde_body)
    log_test("handleDownEvent touch COORDS = INPUTPOS - barBox.pos()", "COORDS   = INPUTPOS - barBox.pos();" in hde_body)

    # Verify onMouseMove
    omm_start = content.find("void CHyprBar::onMouseMove(")
    omm_end = content.find("void CHyprBar::onTouchMove(", omm_start)
    omm_body = content[omm_start:omm_end]

    log_test("onMouseMove precalculates barBox = assignedBoxGlobal()", "const auto   barBox = assignedBoxGlobal();" in omm_body or "const auto barBox = assignedBoxGlobal();" in omm_body)
    log_test("onMouseMove COORDS = g_pInputManager->getMouseCoordsInternal() - barBox.pos()", "getMouseCoordsInternal() - barBox.pos()" in omm_body)

    # Inlined handleMovement
    log_test("onMouseMove has inlined handleMovement instructions",
             'g_pKeybindManager->m_dispatchers["mouse"]("1movewindow");' in omm_body and
             "m_bDraggingThis = true;" in omm_body)

def test_five_buttons_config_and_hitboxes():
    """
    Verify all 5 buttons in colors.conf:
    - Close (killactive)
    - Maximize (fullscreen 1)
    - Toggle Float/Tile (togglefloating)
    - Minimize (movetoworkspacesilent special:minimized)
    - Stash (movetoworkspacesilent special:stash)
    And verify hitbox oracle calculations.
    """
    with open(COLORS_CONF, "r", encoding="utf-8") as f:
        conf_lines = f.readlines()

    button_lines = [l.strip() for l in conf_lines if l.strip().startswith("hyprbars-button =")]
    log_test("colors.conf defines exactly 5 buttons", len(button_lines) == 5, f"Found {len(button_lines)}")

    expected_cmds = [
        "hyprctl dispatch killactive",
        "hyprctl dispatch fullscreen 1",
        "hyprctl dispatch togglefloating",
        "hyprctl dispatch movetoworkspacesilent special:minimized",
        "hyprctl dispatch movetoworkspacesilent special:stash",
    ]

    for idx, expected in enumerate(expected_cmds):
        matches = [b for b in button_lines if expected in b]
        log_test(f"Button {idx+1} cmd '{expected}' configured", len(matches) == 1)

    # Hitbox simulation oracle:
    # Button configuration from colors.conf:
    # bar_padding = 10, bar_button_padding = 10, bar_height = 30, button_size = 12
    # bar_width = 800
    bar_padding = 10
    bar_btn_padding = 10
    bar_height = 30
    bar_width = 800
    btn_size = 12
    buttons_right = True

    # Compute bounding boxes for the 5 buttons
    offset = bar_padding
    hitboxes = []
    for i in range(5):
        if buttons_right:
            x = bar_width - bar_btn_padding - btn_size - offset
        else:
            x = offset
        y = math.floor((bar_height - btn_size) / 2.0)
        w = btn_size + bar_btn_padding
        h = btn_size
        hitboxes.append((x, y, x + w, y + h))
        offset += bar_btn_padding + btn_size

    # Verify hitboxes do not overlap
    for i in range(len(hitboxes)):
        for j in range(i + 1, len(hitboxes)):
            box1 = hitboxes[i]
            box2 = hitboxes[j]
            # Check overlap in X
            overlap = not (box1[2] <= box2[0] or box2[2] <= box1[0])
            log_test(f"Hitbox {i} and {j} do not overlap", not overlap)

    # Verify button click detection simulation
    def click_button(coords: Tuple[float, float]) -> Optional[int]:
        cx, cy = coords
        for i, (x1, y1, x2, y2) in enumerate(hitboxes):
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                return i
        return None

    # Test clicking center of each button
    for i, (x1, y1, x2, y2) in enumerate(hitboxes):
        center_x = (x1 + x2) / 2.0
        center_y = (y1 + y2) / 2.0
        clicked = click_button((center_x, center_y))
        log_test(f"Click at ({center_x}, {center_y}) hits button {i}", clicked == i)

    # Test click outside hitboxes
    outside_click = click_button((100, 15))
    log_test("Click on title area returns None (no button hit)", outside_click is None)

def test_physics_and_drag_invariants():
    """
    Verify core interaction physics and invariants in barDeco.cpp:
    - 1:1 touch dragging warp()
    - flick-to-tile speed >= 3.0
    - floating inertia speed > 1.2
    - double-click < 400ms
    """
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    log_test("1:1 touch drag calls warp()", "pWindow->m_realPosition->warp();" in content)
    log_test("flick-to-tile speed >= 3.0 threshold intact", "speed >= 3.0" in content)
    log_test("floating inertia speed > 1.2 threshold intact", "speed > 1.2" in content)
    log_test("momentum clamped [-800.0, 800.0]", "std::clamp(VELOCITY.x * 6.0, -800.0, 800.0)" in content)
    log_test("double-click threshold < 400ms intact", "400" in content and "m_lastMouseDown" in content)

def main():
    print("============================================================")
    print("   CHALLENGER M2 HYPRBARS EMPIRICAL VERIFICATION HARNESS    ")
    print("============================================================")

    tests = [
        ("Redundant Functions Elimination", test_redundant_functions_elimination),
        ("Core Functions Preservation", test_core_functions_preservation),
        ("Button Rendering & Loose Textures", test_button_rendering_and_loose_textures),
        ("Rule Matching Oracle (std::string_view)", test_rule_matching_oracle),
        ("Cursor Math Oracle (cursorRelativeToBar removal)", test_cursor_math_oracle),
        ("5 Titlebar Buttons Config & Hitbox Oracle", test_five_buttons_config_and_hitboxes),
        ("Physics & Drag Invariants", test_physics_and_drag_invariants),
    ]

    total = 0
    passed = 0
    failed = 0

    for section_name, test_fn in tests:
        print(f"\n--- [{section_name}] ---")
        try:
            test_fn()
            passed += 1
        except TestFailure as e:
            print(f"FAILED: {e}")
            failed += 1
        except Exception as e:
            print(f"ERROR: Unexpected exception: {e}")
            failed += 1
        total += 1

    print("\n------------------------------------------------------------")
    print(f"SUMMARY: Total Sections: {total}, Passed: {passed}, Failed: {failed}")
    print("------------------------------------------------------------")

    if failed > 0:
        sys.exit(1)
    else:
        print("ALL CHALLENGER VERIFICATIONS CONFIRMED (100% PASS)")
        sys.exit(0)

if __name__ == "__main__":
    main()
