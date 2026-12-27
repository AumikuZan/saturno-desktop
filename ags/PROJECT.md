# Project: Hyprland Xray Blur Architecture & hyprbars-custom C++ Optimization

## Architecture
- **Compositor**: Hyprland 0.56.0 on NixOS / Wayland.
- **Window Decoration Plugin**: `hyprbars-custom` C++23 plugin (`CHyprBar` inheriting from `IHyprWindowDecoration`, `CBarPassElement` implementing `IPassElement`).
  - Sources: `/home/tur/hyprbars-custom/{main.cpp, barDeco.cpp, barDeco.hpp, BarPassElement.cpp, BarPassElement.hpp, globals.hpp}`.
  - Shared library output: `/home/tur/hyprbars-custom/build/libhyprbars.so`.
- **Blur Architecture ("Tragaluz" / Xray)**:
  - Hyprland single background blur pass enabled via `decoration:blur:xray = true`.
  - Elimination of wildcard layer blur (`layerrule = blur, .*`) to prevent GPU overdraw across layers.
  - Deactivation of per-window FBO live-blur passes in `CBarPassElement` and `barDeco`, turning titlebars into translucent alpha cutouts (`rgba(05092FD0)`) that allow the background blur to pass through in O(1) constant time.
- **Titlebar Buttons & Interaction Model**:
  - 5 buttons configured in `colors.conf:28-32` (Close, Maximize, Toggle Float/Tile, Minimize to scratchpad, Stash to scratchpad).
  - 1:1 touch dragging (`moveFloatingTo` with `warp()`), flick-to-tile (`speed >= 3.0`), floating inertia (`speed > 1.2`), double-click (<400ms).
- **Desktop Shell**: Aylur's GTK Shell (AGS v1) with automated 144-test verification suite (`tests/run_all_tests.sh`).

---

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F1 | Hyprland Background Xray Blur | Set `decoration:blur:xray = true`, remove wildcard `layerrule = blur, .*` and `ignorealpha 0.2, .*` to stop GPU saturation | M1 | ORIGINAL_REQUEST R1, Survey Hyprland |
| F2 | I/O Logging Suppression | Set `debug:disable_logs = true` in `hyprland.conf` to stop disk I/O bottlenecks during window movement | M1 | ORIGINAL_REQUEST R3, Survey Hyprland |
| F3 | Elimination of 6 Redundant Functions | Remove `damageOnButtonHover`, `renderText`, `renderBarButtonsText`, `cursorRelativeToBar`, `handleMovement`, `applyRule` from `CHyprBar` and cleanly inline call sites | M2 | ORIGINAL_REQUEST R2, Survey Codebase |
| F4 | Preservation of Core Behaviors | Preserve 1:1 touch drag (`moveFloatingTo`), flick-to-tile, inertia, double-click, window rules (`nobar`, `bar_color`, `title_color`), and 5 titlebar buttons | M2 | ORIGINAL_REQUEST R2, Survey Codebase |
| F5 | Translucent Xray Blur Pass | Deactivate `CBarPassElement::needsLiveBlur()`, remove `.blur = true` in `barDeco.cpp:renderPass` for O(1) alpha blur passthrough | M3 | ORIGINAL_REQUEST R1, Survey Codebase |
| F6 | Anti-Lag & Memory Optimization | Remove `.expand(10)` from `BarPassElement.cpp:boundingBox`, replace heap `std::string` allocations with `std::string_view` in hot paths, optimize hook dispatch | M3 | ORIGINAL_REQUEST R3, Survey Codebase |
| F7 | Clean C++ Shared Library Build | Compile `/home/tur/hyprbars-custom/build/libhyprbars.so` using repository build environment | M4 | ORIGINAL_REQUEST R4, Survey Build |
| F8 | Live Plugin Hot-Reload | Execute hot reload via `hyprctl plugin reload` (or unload/load) and verify with `hyprctl plugin list` without compositor crashes | M4 | ORIGINAL_REQUEST R4, Survey Build |
| F9 | Full System & AGS Non-Regression | Ensure all 144 AGS tests pass (`run_all_tests.sh`), `mpvpaper-daemon.py` remains stable, and no regressions occur | M4 | ORIGINAL_REQUEST R4, Survey Build |

---

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Hyprland Config & Xray Blur Rules | F1, F2 (Enable `blur:xray = true`, remove `layerrule = blur, .*`, set `debug:disable_logs = true`) | none | DONE |
| M2 | CHyprBar 6 Redundant Functions Refactoring | F3, F4 (Remove the 6 approved functions, preserve all core behaviors, window rules, and 5 buttons) | none | DONE |
| M3 | Anti-Lag Optimizations & Translucent Blur Pass | F5, F6 (Deactivate `needsLiveBlur`, remove `.expand(10)`, replace hot-path `std::string` with `std::string_view`, optimize event dispatch) | M2 | DONE |
| M4 | Compilation, Live Reload & End-to-End Verification | F7, F8, F9 (Compile `libhyprbars.so`, hot reload in Hyprland, verify plugin list, verify 144/144 AGS tests pass) | M1, M2, M3 | DONE |

---

## Phase 2: Storm Engine & Single-Layer Effect Deduplication

### Phase 2 Architecture
- **Compositor Option**: `decoration:blur:xray = false` in `hyprland.conf` so underlying windows are visible through translucent surfaces without background bleeding.
- **Storm Engine**: Dedicated C++23 plugin in `/home/tur/storm/` compiling to `libstorm.so` under `namespace Storm`.
  - Single-layer blur deduplication: in top-to-bottom Z-order, if a surface above applies blur, covered regions behind do not sum blur.
  - Single-layer transparency deduplication: topmost windows render with ~0.90 opacity and clean blur; covered windows dynamically switch to opacity 1.0 + noBlur, restoring transparency and blur when uncovered.
  - Exposes options: `plugin:storm:enabled`, `plugin:storm:opacity`, `plugin:storm:dedup_blur`, `plugin:storm:dedup_transparency`, `plugin:storm:dedup_layer_surfaces`.
- **hyprbars-custom Fine-Tuning**:
  - Remove `.expand(10)` from `CBarPassElement::boundingBox()` in `BarPassElement.cpp:46`.
  - Fix Hyprland 0.56.0 window list API (`Desktop::windowState()->windows()` instead of `g_pCompositor->m_windows`).
  - Restore real non-xray titlebar blur without live-blur on occluded bars.
- **Session Startup**: `/home/tur/.config/hypr/scripts/init_session.sh` loads both `libstorm.so` and `libhyprbars.so`.

### Phase 2 Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F10 | Revert Hyprland Blur Xray to False | Set `decoration:blur:xray = false` in `hyprland.conf:178` | S1 | Follow-up 2026-10-31T05:13:10Z |
| F11 | Session Persistence for Dual Plugins | Update `init_session.sh` to load both `libstorm.so` and `libhyprbars.so` | S1 | Follow-up 2026-10-31T05:13:10Z |
| F12 | Storm C++23 Engine Scaffolding | Create `/home/tur/storm/` with `meson.build`, `Makefile`, and modular structure under `namespace Storm` | S2 | Follow-up 2026-10-31T05:13:10Z |
| F13 | Single-Layer Blur Deduplication | Top-to-bottom Z-order CRegion geometry evaluation preventing stacked blur passes | S2 | Follow-up 2026-10-31T05:13:10Z |
| F14 | Single-Layer Transparency Deduplication | Top windows at ~0.90 opacity; covered windows dynamically set to opacity 1.0 + noBlur | S2 | Follow-up 2026-10-31T05:13:10Z |
| F15 | Storm Configurable Options | Register `plugin:storm:enabled`, `plugin:storm:opacity`, `plugin:storm:dedup_blur`, etc. | S2 | Follow-up 2026-10-31T05:13:10Z |
| F16 | hyprbars BarPassElement Seam Removal | Remove `.expand(10)` in `BarPassElement.cpp:46` to align blur box with bar | S3 | Follow-up 2026-10-31T05:13:10Z |
| F17 | hyprbars Hyprland 0.56.0 Window List Fix | Update `barDeco.cpp:178` to `Desktop::windowState()->windows()` | S3 | Survey Report explorer_survey_storm_1 |
| F18 | hyprbars Real Bar Blur Restoration | Restore non-xray bar blur pass while skipping occluded bars | S3 | Follow-up 2026-10-31T05:13:10Z |
| F19 | Dual Plugin Build & Verification | Compile `libstorm.so` and `libhyprbars.so`, verify loading and 144/144 AGS tests pass | S4 | Follow-up 2026-10-31T05:13:10Z |

### Phase 2 Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| S1 | Hyprland Config Reversion & Session Persistence | F10, F11 (Set `xray = false`, update `init_session.sh`) | none | DONE |
| S2 | Storm Engine C++23 Implementation | F12, F13, F14, F15 (Scaffold `/home/tur/storm/`, build `libstorm.so` with single-layer dedup) | none | DONE |
| S3 | hyprbars-custom Fine-Tuning & 0.56.0 Fix | F16, F17, F18 (Remove `.expand(10)`, fix window list API, restore non-xray bar blur) | none | IN_PROGRESS |
| S4 | Dual Plugin Build, Hot-Reload & Master Verification | F19 (Compile both plugins, verify plugin load, execute 144/144 AGS tests) | S1, S2, S3 | PLANNED |

---

## Interface Contracts

### 1. Hyprland Configuration Contract (`hyprland.conf`)
- `decoration:blur` must contain `xray = false` (per Phase 2 user specification).
- Global wildcard layer rules `layerrule = blur, .*` and `layerrule = ignorealpha 0.2, .*` must remain removed.
- Layer blur rules targeting explicit namespaces (e.g. `layerrule = blur, bar.*` or `layerrule = blur 1, match:namespace bar.*`) must remain so AGS test F3.4 and panels maintain intended blur.
- `debug:disable_logs = true` must be set in `hyprland.conf`.

### 2. CHyprBar Function Removal & Preservation Contract (`barDeco.hpp` / `barDeco.cpp`)
- ONLY the following 6 member functions are removed:
  1. `damageOnButtonHover()`: replaced by bitmask comparison with `m_iButtonHoverState`.
  2. `renderText()`: button icon text rendered directly into Cairo context inside `renderBarButtons()` using PangoCairo.
  3. `renderBarButtonsText()`: button circles and icon glyphs combined in `m_pButtonsTex` in `renderBarButtons()`.
  4. `cursorRelativeToBar()`: replaced by `barBox.pos()` vector subtraction.
  5. `handleMovement()`: inlined into `onMouseMove()`.
  6. `applyRule()`: inlined into `updateRules()` with `std::string_view` prefix matching.
- Strictly prohibited to remove or break:
  - `moveFloatingTo` (touch drag 1:1 tracking)
  - `handleUpEvent` (flick-to-tile `speed >= 3.0`, inertia `speed > 1.2`)
  - `handleDownEvent` (double-click <400ms)
  - `doButtonPress` (button click detection)
  - `getVisibleButtonCount`
  - `endDrag`
  - `updateRules` (`nobar`, `bar_color`, `title_color`)
  - `renderBarTitle`, `renderBarButtons`, `renderPass`
  - 5 buttons in `colors.conf:28-32`

### 3. Blur Passthrough & Bounding Box Contract (`BarPassElement.cpp`)
- `CBarPassElement::needsLiveBlur()` must return `false`.
- `BarPassElement.cpp:46`: `boundingBox()` must return `box.translate(-PMONITOR->m_position)` without `.expand(10)`.
- `barDeco.cpp:798`: `renderRect()` must not request `.blur = true`.

### 4. Build & Reload Contract
- Build command: `meson compile -C /home/tur/hyprbars-custom/build` or `make -C /home/tur/hyprbars-custom/build` / `cmake --build /home/tur/hyprbars-custom/build`.
- Shared library artifact: `/home/tur/hyprbars-custom/build/libhyprbars.so`.
- Reload command: `hyprctl plugin reload /home/tur/hyprbars-custom/build/libhyprbars.so` (or `hyprctl plugin unload <path> && hyprctl plugin load <path>`).
- Success validation: `hyprctl plugin list` shows `hyprbars` loaded.
- Shell non-regression: `/home/tur/.config/ags/tests/run_all_tests.sh` passes 144/144 tests.

---

## Code Layout
```
/home/tur/
├── hyprbars-custom/
│   ├── CMakeLists.txt              # Build configuration
│   ├── globals.hpp                 # Data structures (SHyprButton, SGlobalState)
│   ├── barDeco.hpp                 # CHyprBar class declaration
│   ├── barDeco.cpp                 # CHyprBar implementation
│   ├── BarPassElement.hpp          # CBarPassElement declaration
│   ├── BarPassElement.cpp          # CBarPassElement implementation
│   ├── main.cpp                    # Plugin entry point & dynamic hooks
│   └── build/
│       └── libhyprbars.so          # Compiled plugin shared object
├── .config/
│   ├── hypr/
│   │   ├── hyprland.conf           # Master Hyprland config (blur:xray, debug:disable_logs)
│   │   └── hyprland/
│   │       ├── colors.conf         # 5 hyprbars buttons definition & bar colors
│   │       └── rings_rules.conf    # Window rules
│   └── ags/
│       └── tests/
│           └── run_all_tests.sh    # E2E test suite (144 tests)
```
