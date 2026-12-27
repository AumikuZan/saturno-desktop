return {
    bind = {
        'hl.bind("SUPER + Q", hl.dsp.exec_cmd("kitty"), { description = "App: Terminal" })',
        'hl.bind("CTRL + SUPER + ALT + Slash", hl.dsp.exec_cmd("xdg-open ~/.config/hypr/custom/keybinds.lua"), { description = "Edit user keybinds" })'
    }
}
