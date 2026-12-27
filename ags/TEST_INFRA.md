# E2E Test Infra: AGS Reconstruction & Saturn Mode

## Test Philosophy
- Opaque-box, requirement-driven. Derived from `ORIGINAL_REQUEST.md` and `PROJECT.md`.
- No reliance on implementation internals — tests verify behavior via CLI flags, environment variables, IPC commands, config evaluation, CSS parsing, schema validation, and file persistence.
- Methodology: Category-Partition + Boundary Value Analysis (BVA) + Pairwise Combinatorial Testing + Real-World Workload Testing.

## Feature Inventory
| # | Feature | Source (Requirement) | Tier 1 | Tier 2 | Tier 3 |
|---|---------|----------------------|:------:|:------:|:------:|
| 1 | F1: Instant Startup (<1.5s) | ORIGINAL_REQUEST R1 | ≥5 | ≥5 | ✓ |
| 2 | F2: Sass Pipeline & Parallelization | ORIGINAL_REQUEST R1 | ≥5 | ≥5 | ✓ |
| 3 | F3: GTK3 CSS & Hyprland Blur | ORIGINAL_REQUEST R1 | ≥5 | ≥5 | ✓ |
| 4 | F4: Material You Dynamic Theming | ORIGINAL_REQUEST R1 | ≥5 | ≥5 | ✓ |
| 5 | F5: Crash-proof Notifications | ORIGINAL_REQUEST R1 | ≥5 | ≥5 | ✓ |
| 6 | F6: Deep Code Cleanup | ORIGINAL_REQUEST R4 | ≥5 | ≥5 | ✓ |
| 7 | F7: Saturn Super+K & Bar Drag | ORIGINAL_REQUEST R2 | ≥5 | ≥5 | ✓ |
| 8 | F8: Scroll Wheel Thickness Calibration | ORIGINAL_REQUEST R2 | ≥5 | ≥5 | ✓ |
| 9 | F9: App Drag-and-Drop Between Bars | ORIGINAL_REQUEST R3 | ≥5 | ≥5 | ✓ |
| 10 | F10: Browser Inspection (127.0.0.1:9222) | ORIGINAL_REQUEST R5 | ≥5 | ≥5 | ✓ |

## Test Architecture
- Test runner: `tests/run_all_tests.sh` (or `node tests/runner.js`) with exit code 0 on 100% pass, non-zero on any failure.
- Directory layout:
  - `tests/tier1_features/`: Feature isolation tests (≥5 per feature).
  - `tests/tier2_boundaries/`: Boundary, edge cases, malformed input, zero/negative, overflow tests (≥5 per feature).
  - `tests/tier3_combinations/`: Pairwise interaction tests (e.g. edit mode + app transfer, startup + theme switch, notification bursts during edit mode).
  - `tests/tier4_realworld/`: End-to-end user workflows (cold boot -> change wallpaper -> Super+K edit -> resize thickness -> drag app -> persist to positions.json).
- Test outputs: Structured TAP or JUnit / JSON test logs.

## Coverage Thresholds
- Tier 1: ≥5 per feature (5 × 10 = 50 tests)
- Tier 2: ≥5 per feature (5 × 10 = 50 tests)
- Tier 3: ≥10 major cross-feature interaction scenarios
- Tier 4: ≥5 realistic end-to-end application scenarios
- **Total minimum: ≥115 test cases**

