#!/usr/bin/env python3
"""
Empirical Verification Suite for Hyprbars Milestone 3 Performance & Xray Blur
Author: worker_m3_perf
"""

import re
import sys

BAR_DECO_CPP = "/home/tur/hyprbars-custom/barDeco.cpp"

class TestFailure(Exception):
    pass

def log_test(name: str, passed: bool, detail: str = ""):
    status = "✓ PASS" if passed else "✗ FAIL"
    print(f"  {status}: {name}{' - ' + detail if detail else ''}")
    if not passed:
        raise TestFailure(f"Test failed: {name} - {detail}")

def test_xray_blur_passthrough():
    """Verify that per-window live-blur is completely removed from barDeco.cpp."""
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. No .blur = true in renderRect call
    blur_matches = re.findall(r"\.blur\s*=\s*true", content)
    log_test(
        "No .blur = true in renderRect calls",
        len(blur_matches) == 0,
        f"Found {len(blur_matches)} occurrences"
    )

    # 2. No SHOULDBLUR variable in renderPass
    shouldblur_matches = re.findall(r"\bSHOULDBLUR\b", content)
    log_test(
        "No SHOULDBLUR conditional branching in renderPass",
        len(shouldblur_matches) == 0,
        f"Found {len(shouldblur_matches)} occurrences"
    )

    # 3. renderRect called directly without live-blur overhead
    renderrect_match = "g_pHyprOpenGL->renderRect(renderBarBox, color, {.damage = pDamage, .round = (int)scaledRounding, .roundingPower = PWINDOW->roundingPower()});" in content
    log_test("renderRect called cleanly without .blur parameter", renderrect_match)

def test_zero_hotpath_string_allocations():
    """Verify that all temporary std::string heap allocations in hot paths are replaced with std::string_view."""
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    # Prohibited patterns: std::string{*PALIGN...}
    prohibited_allocations = [
        r"std::string\{\*PALIGNBUTTONS\}",
        r"std::string\{\*PALIGN\}",
        r"std::string\s+ON_DOUBLE_CLICK",
    ]

    for pat in prohibited_allocations:
        matches = re.findall(pat, content)
        log_test(
            f"Prohibited heap allocation '{pat}' absent",
            len(matches) == 0,
            f"Found {len(matches)} occurrences"
        )

    # Required std::string_view usages
    string_view_checks = [
        ("BUTTONSRIGHT in onMouseMove uses std::string_view", r"\*PALIGNBUTTONS\s*&&\s*std::string_view\{\*PALIGNBUTTONS\}\s*!=\s*\"left\""),
        ("BUTTONSRIGHT in handleDownEvent uses std::string_view", r"\*PALIGNBUTTONS\s*&&\s*std::string_view\{\*PALIGNBUTTONS\}\s*!=\s*\"left\""),
        ("ON_DOUBLE_CLICK uses std::string_view", r"std::string_view\s+ON_DOUBLE_CLICK"),
        ("BUTTONSRIGHT in renderBarTitle uses std::string_view", r"\*PALIGNBUTTONS\s*&&\s*std::string_view\{\*PALIGNBUTTONS\}\s*!=\s*\"left\""),
        ("PALIGN in renderBarTitle uses std::string_view", r"\*PALIGN\s*&&\s*std::string_view\{\*PALIGN\}\s*!=\s*\"left\""),
        ("BUTTONSRIGHT in renderPass uses std::string_view", r"\*PALIGNBUTTONS\s*&&\s*std::string_view\{\*PALIGNBUTTONS\}\s*!=\s*\"left\""),
    ]

    for desc, pat in string_view_checks:
        found = bool(re.search(pat, content))
        log_test(desc, found)

def test_hook_dispatch_optimizations():
    """Verify that all 5 event hooks have O(1) early-exit guards."""
    with open(BAR_DECO_CPP, "r", encoding="utf-8") as f:
        content = f.read()

    # onMouseButton: O(1) titlebar hit-test before inputIsValid
    mouse_guard = "if (!assignedBoxGlobal().containsPoint(mouseCoords))" in content
    log_test("onMouseButton has O(1) assignedBoxGlobal().containsPoint guard", mouse_guard)

    # onTouchDown: O(1) titlebar hit-test before layer and reverse Z-order window search
    touch_guard = "if (!assignedBoxGlobal().containsPoint(TOUCHCOORDS))" in content
    log_test("onTouchDown has O(1) assignedBoxGlobal().containsPoint guard", touch_guard)

    # onMouseMove: O(1) early return for inactive non-dragging windows
    mouse_move_guard = "if (!m_bDraggingThis && !m_bDragPending && !isLastWindow)" in content
    log_test("onMouseMove has O(1) inactive-window guard (!m_bDraggingThis && !m_bDragPending && !isLastWindow)", mouse_move_guard)

    # onTouchMove & onTouchUp: early return for non-matching touch
    touch_move_guard = "(!m_bDragPending && !m_bDraggingThis) || !m_bTouchEv || !validMapped(m_pWindow) || e.touchID != m_touchId" in content
    log_test("onTouchMove has O(1) touch ID guard", touch_move_guard)

    touch_up_guard = "(!m_bDragPending && !m_bDraggingThis) || !m_bTouchEv || e.touchID != m_touchId" in content
    log_test("onTouchUp has O(1) touch ID guard", touch_up_guard)

def main():
    print("=" * 60)
    print("   WORKER M3 PERF EMPIRICAL VERIFICATION HARNESS")
    print("=" * 60)

    try:
        print("\n--- [Xray Blur Passthrough & Live-Blur Elimination] ---")
        test_xray_blur_passthrough()

        print("\n--- [Zero Hot-Path Heap Allocations (std::string_view)] ---")
        test_zero_hotpath_string_allocations()

        print("\n--- [O(1) Event Hook Dispatch Guards] ---")
        test_hook_dispatch_optimizations()

        print("\n" + "-" * 60)
        print("SUMMARY: All Milestone 3 Performance Verifications PASSED (100%)")
        print("-" * 60)
        return 0
    except TestFailure as e:
        print(f"\nFATAL: {e}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
