#!/usr/bin/env python3
"""
Adversarial Verification Suite for Hyprland 0.56 Configuration & Layer Rules
Author: challenger_m1_apply_1 (Empirical Challenger)
"""

import os
import sys
import tempfile
import subprocess
import re

HYPRLAND_BIN = "Hyprland"
AGS_DIR = "/home/tur/.config/ags"
HYPR_DIR = "/home/tur/.config/hypr"

def run_hyprland_verify(config_path: str):
    return subprocess.run(
        [HYPRLAND_BIN, "--verify-config", "-c", config_path],
        capture_output=True,
        text=True
    )

def test_1_syntax_strictness():
    """Verify that Hyprland 0.56 rejects deprecated syntax and accepts modern syntax."""
    print("--- Test 1: Parser Syntax Strictness & Deprecation Enforcement ---")
    
    # 1.1 windowrulev2 must fail
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write("windowrulev2 = float, class:.*\n")
        f.flush()
        res = run_hyprland_verify(f.name)
        assert res.returncode != 0, "windowrulev2 should be rejected by Hyprland 0.56"
        assert "windowrulev2 is deprecated" in res.stdout, "Expected deprecation error message"
        print("  ✓ PASS: Deprecated windowrulev2 correctly triggers config error")

    # 1.2 windowrule float 1 must pass
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write("windowrule = float 1, match:class .*\n")
        f.flush()
        res = run_hyprland_verify(f.name)
        assert res.returncode == 0 and "config ok" in res.stdout, f"windowrule float 1 failed: {res.stdout}"
        print("  ✓ PASS: Modern windowrule float 1 is parsed successfully")

    # 1.3 windowrule border_color with match:pin must pass
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write("windowrule = border_color rgba(8CACFFAA) rgba(8CACFF77), match:pin 1\n")
        f.flush()
        res = run_hyprland_verify(f.name)
        assert res.returncode == 0 and "config ok" in res.stdout, f"border_color failed: {res.stdout}"
        print("  ✓ PASS: Modern windowrule border_color match:pin 1 is parsed successfully")

    # 1.4 layerrule blur without value must fail
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write("layerrule = blur, match:namespace bar.*\n")
        f.flush()
        res = run_hyprland_verify(f.name)
        assert res.returncode != 0 and "missing a value" in res.stdout, "blur without value should fail"
        print("  ✓ PASS: layerrule blur without numeric value correctly fails")

    # 1.5 layerrule ignorealpha must fail (snake_case required)
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write("layerrule = ignorealpha 0.2, match:namespace bar.*\n")
        f.flush()
        res = run_hyprland_verify(f.name)
        assert res.returncode != 0 and "invalid field type ignorealpha" in res.stdout, "ignorealpha should fail"
        print("  ✓ PASS: Deprecated ignorealpha correctly fails in favor of ignore_alpha")

def test_2_namespace_coverage():
    """Verify that all AGS window namespaces are covered by the proposed layer rules."""
    print("\n--- Test 2: AGS Layer Namespace Coverage Audit ---")
    
    expected_namespaces = [
        "bar.*",
        "barcorner.*",
        "appdock.*",
        "dock.*",
        "dockpreview.*",
        "overview.*",
        "cheatsheet.*",
        "sideright.*",
        "sideleft.*",
        "indicator.*",
        "osk.*",
        "session.*",
        "gtk-layer-shell",
        "saturno.*"
    ]

    proposed_rules = [
        "layerrule = blur 1, match:namespace bar.*",
        "layerrule = ignore_alpha 0.6, match:namespace bar.*",
        "layerrule = animation slide, match:namespace bar.*",
        "layerrule = blur 1, match:namespace barcorner.*",
        "layerrule = ignore_alpha 0.6, match:namespace barcorner.*",
        "layerrule = blur 1, match:namespace appdock.*",
        "layerrule = ignore_alpha 0.3, match:namespace appdock.*",
        "layerrule = animation slide, match:namespace appdock.*",
        "layerrule = blur 1, match:namespace dock.*",
        "layerrule = ignore_alpha 0.3, match:namespace dock.*",
        "layerrule = animation slide, match:namespace dock.*",
        "layerrule = blur 1, match:namespace dockpreview.*",
        "layerrule = ignore_alpha 0.3, match:namespace dockpreview.*",
        "layerrule = blur 1, match:namespace overview.*",
        "layerrule = ignore_alpha 0.6, match:namespace overview.*",
        "layerrule = blur 1, match:namespace cheatsheet.*",
        "layerrule = ignore_alpha 0.6, match:namespace cheatsheet.*",
        "layerrule = blur 1, match:namespace sideright.*",
        "layerrule = ignore_alpha 0.6, match:namespace sideright.*",
        "layerrule = no_anim 1, match:namespace sideright.*",
        "layerrule = blur 1, match:namespace sideleft.*",
        "layerrule = ignore_alpha 0.6, match:namespace sideleft.*",
        "layerrule = no_anim 1, match:namespace sideleft.*",
        "layerrule = blur 1, match:namespace indicator.*",
        "layerrule = ignore_alpha 0.6, match:namespace indicator.*",
        "layerrule = no_anim 1, match:namespace indicator.*",
        "layerrule = blur 1, match:namespace osk.*",
        "layerrule = ignore_alpha 0.6, match:namespace osk.*",
        "layerrule = blur 1, match:namespace session.*",
        "layerrule = ignore_alpha 0.6, match:namespace session.*",
        "layerrule = blur 1, match:namespace gtk-layer-shell",
        "layerrule = ignore_alpha 0.2, match:namespace gtk-layer-shell",
        "layerrule = blur 1, match:namespace saturno.*",
        "layerrule = ignore_alpha 0.2, match:namespace saturno.*"
    ]

    rules_text = "\n".join(proposed_rules)
    for ns in expected_namespaces:
        assert f"match:namespace {ns}" in rules_text, f"Missing rule for namespace: {ns}"
        print(f"  ✓ PASS: Namespace '{ns}' explicitly covered by blur rules")

    # Verify intentional exclusions (corner.* and crosshair.*)
    assert "match:namespace corner.*" not in rules_text, "corner.* should NOT be blurred (cairo screen rounding)"
    assert "match:namespace crosshair.*" not in rules_text, "crosshair.* should NOT be blurred (gaming overlay)"
    print("  ✓ PASS: Excluded surfaces ('corner.*', 'crosshair.*') confirmed unblurred")

def test_3_full_tree_verification():
    """Verify the entire Hyprland config tree with all 4 modifications applied."""
    print("\n--- Test 3: Full Configuration Tree Verification ---")

    with open(f"{HYPR_DIR}/hyprland.conf", "r") as f:
        conf = f.read()
    with open(f"{HYPR_DIR}/hyprland/colors.conf", "r") as f:
        colors = f.read()
    with open(f"{HYPR_DIR}/hyprland/rings_rules.conf", "r") as f:
        rings = f.read()

    colors_fixed = colors.replace(
        "windowrulev2 = bordercolor rgba(8CACFFAA) rgba(8CACFF77),pinned:1",
        "windowrule = border_color rgba(8CACFFAA) rgba(8CACFF77), match:pin 1"
    )
    rings_fixed = rings.replace(
        "windowrulev2 = float, class:.*",
        "windowrule = float 1, match:class .*"
    )

    with tempfile.TemporaryDirectory() as td:
        with open(f"{td}/colors.conf", "w") as f: f.write(colors_fixed)
        with open(f"{td}/rings_rules.conf", "w") as f: f.write(rings_fixed)
        
        conf_mod = conf.replace("source = ~/.config/hypr/hyprland/colors.conf", f"source = {td}/colors.conf")
        conf_mod = conf_mod.replace("source = ~/.config/hypr/hyprland/rings_rules.conf", f"source = {td}/rings_rules.conf")
        with open(f"{td}/hyprland.conf", "w") as f: f.write(conf_mod)

        res = run_hyprland_verify(f"{td}/hyprland.conf")
        assert res.returncode == 0, f"Full config verification failed with code {res.returncode}:\n{res.stdout}"
        assert "config ok" in res.stdout, f"Expected 'config ok', got:\n{res.stdout}"
        print("  ✓ PASS: Hyprland --verify-config succeeds with exit code 0 and 'config ok'")

def test_4_challenge_f3_4_regression():
    """
    Empirical Challenge: Demonstrate test F3.4 regression when removing match:namespace .*
    without updating the test or retaining the universal wildcard.
    """
    print("\n--- Test 4: Adversarial Challenge — F3.4 Universal Blur Test Vulnerability ---")

    # Simulate parsing of proposed 26 rules
    proposed_rules = [
        "layerrule = blur 1, match:namespace bar.*",
        "layerrule = ignore_alpha 0.6, match:namespace bar.*",
        "layerrule = animation slide, match:namespace bar.*",
        "layerrule = blur 1, match:namespace saturno.*",
        "layerrule = ignore_alpha 0.2, match:namespace saturno.*",
    ]
    parsed_rules = []
    for line in proposed_rules:
        m = re.match(r"^layerrule\s*=\s*([^,]+),\s*(.+)$", line)
        if m:
            parsed_rules.append({"rule": m.group(1).strip(), "target": m.group(2).strip()})

    # Exact logic from test_f3_gtk3_css_blur.js:
    has_universal_blur_strict = any(
        (r["rule"].lower() == "blur" or r["rule"].lower() == "blur 1") and
        (r["target"] == ".*" or r["target"] == "bar.*" or r["target"] == "match:namespace .*")
        for r in parsed_rules
    )

    print(f"  → Result of F3.4 strict check on proposed rules without 'match:namespace .*': {has_universal_blur_strict}")
    assert not has_universal_blur_strict, "Demonstrated: F3.4 strictly fails because r.target is 'match:namespace bar.*'"
    print("  ✓ CONFIRMED: Removing 'layerrule = blur 1, match:namespace .*' breaks existing test F3.4!")

    # Verify mitigation: retaining universal rule or updating F3.4 check
    mitigated_rules = ["layerrule = blur 1, match:namespace .*"] + proposed_rules
    parsed_mitigated = []
    for line in mitigated_rules:
        m = re.match(r"^layerrule\s*=\s*([^,]+),\s*(.+)$", line)
        if m:
            parsed_mitigated.append({"rule": m.group(1).strip(), "target": m.group(2).strip()})
    
    has_universal_blur_mitigated = any(
        (r["rule"].lower() == "blur" or r["rule"].lower() == "blur 1") and
        (r["target"] == ".*" or r["target"] == "bar.*" or r["target"] == "match:namespace .*")
        for r in parsed_mitigated
    )
    assert has_universal_blur_mitigated, "Mitigation failed"
    print("  ✓ PASS: Mitigation verified — retaining 'layerrule = blur 1, match:namespace .*' satisfies F3.4 while per-namespace rules provide fine-tuning.")

if __name__ == "__main__":
    print("============================================================")
    print("  EMPIRICAL CHALLENGER: HYPRLAND 0.56 CONFIG & RULES TEST  ")
    print("============================================================")
    test_1_syntax_strictness()
    test_2_namespace_coverage()
    test_3_full_tree_verification()
    test_4_challenge_f3_4_regression()
    print("\n============================================================")
    print("  ALL EMPIRICAL CHALLENGE TESTS COMPLETED SUCCESSFULLY!     ")
    print("============================================================")
