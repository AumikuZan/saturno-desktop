#!/usr/bin/env python3
"""
css_validator.py
Validates CSS stylesheets against the GTK3 CSS engine using PyGObject Gtk.CssProvider.
Exits 0 on valid CSS, 1 on syntax or parsing errors.
"""

import sys
import os
import re

def validate_css_file(filepath):
    if not os.path.isfile(filepath):
        print(f"[ERROR] File not found: {filepath}", file=sys.stderr)
        return False, f"File not found: {filepath}"

    with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()

    # Direct check for prohibited GTK3 CSS properties
    line_height_matches = list(re.finditer(r'line-height\s*:\s*([^;]+);', content))
    if line_height_matches:
        err = f"Prohibited 'line-height' property found ({len(line_height_matches)} occurrences) in {filepath}"
        print(f"[FAIL] {err}", file=sys.stderr)
        return False, err

    # GTK3 CssProvider parsing
    try:
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk, GLib

        provider = Gtk.CssProvider.new()
        provider.load_from_path(filepath)
        return True, "Valid GTK3 CSS"
    except Exception as e:
        err = f"GTK3 CSS Parse Error in {filepath}: {str(e)}"
        print(f"[FAIL] {err}", file=sys.stderr)
        return False, err

def validate_css_string(css_string):
    line_height_matches = list(re.finditer(r'line-height\s*:\s*([^;]+);', css_string))
    if line_height_matches:
        err = f"Prohibited 'line-height' property found ({len(line_height_matches)} occurrences)"
        return False, err

    try:
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk

        provider = Gtk.CssProvider.new()
        provider.load_from_data(css_string.encode('utf-8'))
        return True, "Valid GTK3 CSS"
    except Exception as e:
        return False, f"GTK3 CSS Parse Error: {str(e)}"

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("Usage: css_validator.py <file.css> [--string <css_content>]")
        sys.exit(2)

    if sys.argv[1] == '--string' and len(sys.argv) > 2:
        ok, msg = validate_css_string(sys.argv[2])
    else:
        ok, msg = validate_css_file(sys.argv[1])

    if ok:
        print(f"[OK] {msg}")
        sys.exit(0)
    else:
        print(f"[FAIL] {msg}", file=sys.stderr)
        sys.exit(1)
