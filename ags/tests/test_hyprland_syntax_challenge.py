#!/usr/bin/env python3
"""
Empirical Challenge Harness: Hyprland 0.56 Configuration & Layer Rule Parser
Tests syntax variants, namespace coverage, warnings, and error detection.
"""

import os
import sys
import tempfile
import subprocess
import re

HYPRLAND_BIN = "Hyprland"

def verify_config_snippet(snippet: str):
    """
    Runs Hyprland --verify-config with snippet in a temp config file.
    Returns (returncode, stdout, stderr)
    """
    with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as f:
        f.write(snippet)
        temp_path = f.name
    try:
        res = subprocess.run(
            [HYPRLAND_BIN, "--verify-config", "-c", temp_path],
            capture_output=True,
            text=True
        )
        return res.returncode, res.stdout, res.stderr
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

def test_layerrule_variants():
    print("=== Testing Layerrule Syntax Variants in Hyprland 0.56 ===")
    test_cases = [
        ("legacy blur", "layerrule = blur, match:namespace bar.*"),
        ("modern blur 1", "layerrule = blur 1, match:namespace bar.*"),
        ("blur 0 (disable)", "layerrule = blur 0, match:namespace bar.*"),
        ("legacy ignorealpha", "layerrule = ignorealpha 0.2, match:namespace bar.*"),
        ("modern ignore_alpha", "layerrule = ignore_alpha 0.6, match:namespace bar.*"),
        ("modern no_anim 1", "layerrule = no_anim 1, match:namespace sideright.*"),
        ("legacy noanim", "layerrule = noanim, match:namespace sideright.*"),
        ("modern animation slide", "layerrule = animation slide, match:namespace bar.*"),
        ("layerrule v1 style (no match: prefix)", "layerrule = blur, bar.*"),
        ("layerrule v1 ignorealpha", "layerrule = ignorealpha 0.2, bar.*"),
    ]
    for name, snippet in test_cases:
        rc, stdout, stderr = verify_config_snippet(snippet)
        ok = (rc == 0 and "config ok" in stdout and "Config error" not in stdout)
        print(f"[{'PASS' if ok else 'FAIL'}] {name} (rc={rc})")
        if not ok:
            print("   Output:", stdout.strip())

def test_windowrule_variants():
    print("\n=== Testing Windowrule Syntax Variants in Hyprland 0.56 ===")
    test_cases = [
        ("windowrule float 1 with match:class", "windowrule = float 1, match:class .*"),
        ("windowrule border_color with match:pin", "windowrule = border_color rgba(8CACFFAA) rgba(8CACFF77), match:pin 1"),
        ("deprecated windowrulev2 float", "windowrulev2 = float, class:.*"),
        ("deprecated windowrulev2 bordercolor", "windowrulev2 = bordercolor rgba(8CACFFAA) rgba(8CACFF77),pinned:1"),
        ("windowrule float without argument", "windowrule = float, match:class .*"),
    ]
    for name, snippet in test_cases:
        rc, stdout, stderr = verify_config_snippet(snippet)
        ok = (rc == 0 and "config ok" in stdout and "Config error" not in stdout)
        print(f"[{'PASS' if ok else 'FAIL'}] {name} (rc={rc})")
        if "deprecated" in snippet:
            print(f"   (Expected deprecation failure: {rc != 0})")
        elif not ok:
            print("   Output:", stdout.strip())

if __name__ == "__main__":
    test_layerrule_variants()
    test_windowrule_variants()
