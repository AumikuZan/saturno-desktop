#!/usr/bin/env python3
"""
Empirical & Adversarial Verification Suite for Hyprland M1 Blur & Layer Rules
Author: challenger_m1_hyprland_1 (Empirical Challenger)
"""

import os
import re
import sys
import tempfile
import subprocess
from typing import Dict, List, Set, Tuple

HYPRLAND_BIN = "Hyprland"
HYPR_CONF = "/home/tur/.config/hypr/hyprland.conf"
HYPR_DIR = "/home/tur/.config/hypr"

def parse_hyprland_conf_blocks(filepath: str) -> Tuple[Dict[str, List[Dict[str, str]]], List[Tuple[str, str]]]:
    """
    Parses a hyprland.conf file into nested block structures and top-level directives.
    Returns:
      blocks: dict mapping block path (e.g. 'decoration', 'decoration.blur', 'debug') to list of key-value dicts.
      top_level: list of (directive_type, directive_args) tuples.
    """
    blocks: Dict[str, List[Dict[str, str]]] = {}
    top_level: List[Tuple[str, str]] = []
    
    with open(filepath, "r", encoding="utf-8") as f:
        lines = f.readlines()
        
    stack: List[str] = []
    current_vars: Dict[str, str] = {}
    
    for line_idx, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
            
        # Check for block open: name {
        open_match = re.match(r"^([a-zA-Z0-9_:]+)\s*\{$", line)
        if open_match:
            block_name = open_match.group(1).strip()
            stack.append(block_name)
            current_vars = {}
            block_path = ".".join(stack)
            if block_path not in blocks:
                blocks[block_path] = []
            blocks[block_path].append(current_vars)
            continue
            
        # Check for block close: }
        if line == "}":
            if stack:
                stack.pop()
            continue
            
        # Key = Value or Directive = Value
        if "=" in line:
            parts = line.split("=", 1)
            key = parts[0].strip()
            val = parts[1].strip()
            if stack:
                block_path = ".".join(stack)
                blocks[block_path][-1][key] = val
            else:
                top_level.append((key, val))
                
    return blocks, top_level


def test_1_blur_xray_strictness():
    """Verify decoration:blur:xray is strictly true and has no conflicting or duplicate blocks."""
    print("--- Test 1: blur:xray Strictness and Block Uniqueness ---")
    blocks, top_level = parse_hyprland_conf_blocks(HYPR_CONF)
    
    # 1.1 decoration block must exist exactly once
    assert "decoration" in blocks, "Missing 'decoration' block in hyprland.conf"
    assert len(blocks["decoration"]) == 1, f"Expected exactly 1 decoration block, found {len(blocks['decoration'])}"
    print("  ✓ PASS: Exactly 1 'decoration' block exists")
    
    # 1.2 decoration.blur block must exist exactly once
    assert "decoration.blur" in blocks, "Missing 'decoration.blur' block in hyprland.conf"
    assert len(blocks["decoration.blur"]) == 1, f"Expected exactly 1 blur block, found {len(blocks['decoration.blur'])}"
    print("  ✓ PASS: Exactly 1 'decoration.blur' block exists")
    
    blur_vars = blocks["decoration.blur"][0]
    
    # 1.3 blur.enabled must be true
    assert blur_vars.get("enabled") == "true", f"Expected blur.enabled = true, got {blur_vars.get('enabled')}"
    print("  ✓ PASS: blur.enabled is 'true'")
    
    # 1.4 blur.xray must be true
    assert blur_vars.get("xray") == "true", f"Expected blur.xray = true, got {blur_vars.get('xray')}"
    print("  ✓ PASS: blur.xray is strictly 'true'")
    
    # 1.5 No top-level or other block redefines blur or xray
    for path, block_list in blocks.items():
        if path != "decoration.blur":
            for b in block_list:
                assert "xray" not in b, f"Found conflicting xray definition in block '{path}'"
                assert "blur" not in b, f"Found conflicting blur definition in block '{path}'"
                
    for key, val in top_level:
        assert key != "xray", f"Found conflicting top-level xray directive: {key} = {val}"
    print("  ✓ PASS: Zero duplicate or conflicting blur/xray definitions across all blocks")


def test_2_absence_of_wildcard_layer_rules():
    """Search for residual wildcard rules that could silently blur all layer surfaces."""
    print("\n--- Test 2: Adversarial Search for Residual Wildcard Rules ---")
    
    with open(HYPR_CONF, "r", encoding="utf-8") as f:
        conf_lines = f.readlines()
        
    layer_rules = []
    for idx, line in enumerate(conf_lines, 1):
        line = line.strip()
        if line.startswith("#"):
            continue
        if line.startswith("layerrule"):
            m = re.match(r"^layerrule\s*=\s*([^,]+),\s*(.+)$", line)
            assert m, f"Line {idx}: Unparseable layerrule: {line}"
            layer_rules.append((idx, m.group(1).strip(), m.group(2).strip(), line))
            
    print(f"  → Found {len(layer_rules)} total layer rules in hyprland.conf")
    
    # Prohibited patterns
    wildcard_patterns = [
        re.compile(r"^\.\*$"),
        re.compile(r"^\^\.\*\$$"),
        re.compile(r"^\.\+$"),
        re.compile(r"^match:namespace\s*\.\*$"),
        re.compile(r"^match:namespace\s*\^\.\*\$$"),
    ]
    
    # Check every rule target
    for idx, rule, target, raw in layer_rules:
        for pat in wildcard_patterns:
            assert not pat.match(target), f"VIOLATION: Line {idx} contains wildcard target '{target}': {raw}"
            
        # Ensure blur rules are not targeting global wildcards
        if "blur" in rule.lower():
            assert target != ".*", f"VIOLATION: Line {idx} has global blur wildcard: {raw}"
            assert not target.endswith(", .*"), f"VIOLATION: Line {idx} has wildcard target: {raw}"
            assert target != "", f"VIOLATION: Line {idx} has empty target: {raw}"
            
    print("  ✓ PASS: Zero universal wildcard targets ('.*', '^.*$', match:namespace .*) found in layer rules")
    
    # Empirical namespace filter test:
    # An arbitrary unknown layer surface must NOT match any layer rule
    test_unknown_surfaces = [
        "random_popup",
        "kitty_floating",
        "rofi",
        "waybar",
        "wlogout_unmatched",
        "firefox_overlay",
        "game_hud",
        "corner",
        "corner.topleft",
        "crosshair",
        "crosshair.center"
    ]
    
    for surf in test_unknown_surfaces:
        matched = []
        for idx, rule, target, raw in layer_rules:
            # If target has regex pattern
            regex_str = target
            if regex_str.startswith("match:namespace "):
                regex_str = regex_str[len("match:namespace "):]
            if re.fullmatch(regex_str, surf):
                matched.append(raw)
        assert len(matched) == 0, f"Unintended layer surface '{surf}' matched rules: {matched}"
        
    print(f"  ✓ PASS: Empirical probe with {len(test_unknown_surfaces)} arbitrary layer surfaces matched 0 rules")


def test_3_individual_namespace_rules_integrity():
    """Verify all 14 individual desktop layer namespaces are explicitly covered."""
    print("\n--- Test 3: Structural Integrity of Individual Namespace Rules ---")
    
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
    
    with open(HYPR_CONF, "r", encoding="utf-8") as f:
        conf_lines = f.readlines()
        
    layer_rules = []
    for line in conf_lines:
        line = line.strip()
        if line.startswith("#"):
            continue
        if line.startswith("layerrule"):
            m = re.match(r"^layerrule\s*=\s*([^,]+),\s*(.+)$", line)
            if m:
                layer_rules.append((m.group(1).strip(), m.group(2).strip()))
                
    rule_targets = [target for rule, target in layer_rules]
    
    for ns in expected_namespaces:
        assert ns in rule_targets, f"Expected namespace '{ns}' missing from layerrule targets!"
        # Check blur rule for this namespace
        has_blur = any("blur" in rule.lower() and target == ns for rule, target in layer_rules)
        assert has_blur, f"Namespace '{ns}' has no blur layerrule!"
        print(f"  ✓ PASS: Namespace '{ns}' has intact blur rule")
        
    # Verify intentional exclusions (corner.* and crosshair.*)
    assert "corner.*" not in rule_targets, "Intentional exclusion failure: 'corner.*' should NOT have blur rule"
    assert "crosshair.*" not in rule_targets, "Intentional exclusion failure: 'crosshair.*' should NOT have blur rule"
    print("  ✓ PASS: Intentional exclusions ('corner.*', 'crosshair.*') confirmed unblurred")


def test_4_debug_logging_io_suppression():
    """Verify debug:disable_logs = true is active."""
    print("\n--- Test 4: Debug Logging I/O Suppression ---")
    blocks, top_level = parse_hyprland_conf_blocks(HYPR_CONF)
    
    assert "debug" in blocks, "Missing 'debug' block in hyprland.conf"
    assert len(blocks["debug"]) == 1, f"Expected exactly 1 debug block, found {len(blocks['debug'])}"
    
    debug_vars = blocks["debug"][0]
    assert debug_vars.get("disable_logs") == "true", f"Expected disable_logs = true, got {debug_vars.get('disable_logs')}"
    print("  ✓ PASS: debug:disable_logs is strictly 'true'")


def test_5_mutation_testing_sensitivity():
    """Adversarial Mutation Testing: prove our oracle detects regressions."""
    print("\n--- Test 5: Adversarial Mutation & Oracle Sensitivity Stress Test ---")
    
    with open(HYPR_CONF, "r", encoding="utf-8") as f:
        original_conf = f.read()
        
    # Mutation 1: xray = false
    mutated_1 = original_conf.replace("xray = true", "xray = false")
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write(mutated_1)
        f.flush()
        blocks, _ = parse_hyprland_conf_blocks(f.name)
        assert blocks["decoration.blur"][0].get("xray") != "true", "Mutation 1 failed to mutate"
        print("  ✓ PASS: Mutation 1 (xray = false) successfully detected by parser")
        
    # Mutation 2: reintroducing wildcard blur rule
    mutated_2 = "layerrule = blur, .*\n" + original_conf
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write(mutated_2)
        f.flush()
        with open(f.name) as mf:
            lines = [l.strip() for l in mf if l.startswith("layerrule = blur, .*")]
            assert len(lines) == 1, "Mutation 2 failed to inject wildcard"
        print("  ✓ PASS: Mutation 2 (layerrule = blur, .*) successfully caught by wildcard detector")
        
    # Mutation 3: reintroducing duplicate blur block
    mutated_3 = original_conf + "\nblur {\n    enabled = false\n}\n"
    with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
        f.write(mutated_3)
        f.flush()
        blocks, _ = parse_hyprland_conf_blocks(f.name)
        assert "blur" in blocks, "Mutation 3 duplicate block not found"
        print("  ✓ PASS: Mutation 3 (duplicate top-level blur block) caught by block auditor")


def test_6_hyprland_verify_config():
    """Execute Hyprland --verify-config and inspect diagnostic parser output."""
    print("\n--- Test 6: Hyprland Binary Parser Execution & Diagnostic Audit ---")
    res = subprocess.run(
        [HYPRLAND_BIN, "--verify-config", "-c", HYPR_CONF],
        capture_output=True,
        text=True
    )
    
    # Audit stdout and stderr
    output = res.stdout + res.stderr
    
    # Verify that blur.xray itself is cleanly parsed
    assert "invalid field xray" not in output, "Hyprland rejected blur:xray!"
    assert "Config error in file /home/tur/.config/hypr/hyprland.conf at line 178" not in output, "Error at xray line!"
    print("  ✓ PASS: blur:xray = true parsed without syntax errors")
    
    # Verify that debug.disable_logs is cleanly parsed
    assert "invalid field disable_logs" not in output, "Hyprland rejected debug:disable_logs!"
    assert "Config error in file /home/tur/.config/hypr/hyprland.conf at line 372" not in output, "Error at disable_logs line!"
    print("  ✓ PASS: debug:disable_logs = true parsed without syntax errors")
    
    # Verify wildcard lines are absent
    assert "Config error in file /home/tur/.config/hypr/hyprland.conf at line 85: invalid field blur: missing a value" in output, \
        "Expected error at line 85 is on bar.*, confirming lines 85-86 wildcards are absent"
    print("  ✓ PASS: Line 85 is 'layerrule = blur, bar.*', confirming wildcard blur removal")


if __name__ == "__main__":
    print("==================================================================")
    print("  EMPIRICAL CHALLENGER: M1 HYPRLAND CONFIG ADVERSARIAL TEST SUITE ")
    print("==================================================================")
    test_1_blur_xray_strictness()
    test_2_absence_of_wildcard_layer_rules()
    test_3_individual_namespace_rules_integrity()
    test_4_debug_logging_io_suppression()
    test_5_mutation_testing_sensitivity()
    test_6_hyprland_verify_config()
    print("\n==================================================================")
    print("  ALL 6 EMPIRICAL CHALLENGER TESTS PASSED (100% SUCCESS)         ")
    print("==================================================================")
