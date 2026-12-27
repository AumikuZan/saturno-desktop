#!/usr/bin/env node
/**
 * runner.js
 * Master E2E Test Suite Runner for AGS Reconstruction & Saturn Mode.
 *
 * Usage:
 *   node tests/runner.js
 *   node tests/runner.js --tier=1
 *   node tests/runner.js --feature=F1
 *   node tests/runner.js --tap
 *   node tests/runner.js --json
 */

import harness, { describe } from './harness.js';

// Tier 1 Feature Isolation Suites
import { registerF1StartupTests } from './tier1_features/test_f1_startup.js';
import { registerF2SassPipelineTests } from './tier1_features/test_f2_sass_pipeline.js';
import { registerF3Gtk3CssBlurTests } from './tier1_features/test_f3_gtk3_css_blur.js';
import { registerF4MaterialThemingTests } from './tier1_features/test_f4_material_theming.js';
import { registerF5NotificationsTests } from './tier1_features/test_f5_notifications.js';
import { registerF6CodeCleanupTests } from './tier1_features/test_f6_code_cleanup.js';
import { registerF7SaturnDragTests } from './tier1_features/test_f7_saturn_drag.js';
import { registerF8ScrollThicknessTests } from './tier1_features/test_f8_scroll_thickness.js';
import { registerF9AppDndTests } from './tier1_features/test_f9_app_dnd.js';
import { registerF10BrowserInspectionTests } from './tier1_features/test_f10_browser_inspection.js';
import { registerF11SaturnZonesTests } from './tier1_features/test_f11_saturn_zones.js';
import { registerF12DockAppOopTests } from './tier1_features/test_f12_dock_app_oop.js';

// Tier 2 Boundary Value Analysis Suites
import { registerBvaF1StartupTests } from './tier2_boundaries/test_bva_f1_startup.js';
import { registerBvaF2SassTests } from './tier2_boundaries/test_bva_f2_sass.js';
import { registerBvaF3Gtk3CssTests } from './tier2_boundaries/test_bva_f3_gtk3_css.js';
import { registerBvaF4ThemingTests } from './tier2_boundaries/test_bva_f4_theming.js';
import { registerBvaF5NotificationsTests } from './tier2_boundaries/test_bva_f5_notifications.js';
import { registerBvaF6CleanupTests } from './tier2_boundaries/test_bva_f6_cleanup.js';
import { registerBvaF7SaturnDragTests } from './tier2_boundaries/test_bva_f7_saturn_drag.js';
import { registerBvaF8ThicknessTests } from './tier2_boundaries/test_bva_f8_thickness.js';
import { registerBvaF9AppDndTests } from './tier2_boundaries/test_bva_f9_app_dnd.js';
import { registerBvaF10BrowserTests } from './tier2_boundaries/test_bva_f10_browser.js';
import { registerBvaF11SaturnZonesTests } from './tier2_boundaries/test_bva_f11_saturn_zones.js';
import { registerBvaF12DockDndTests } from './tier2_boundaries/test_bva_f12_dock_dnd.js';

// Tier 3 & Tier 4 Suites
import { registerTier3CombinationTests } from './tier3_combinations/test_pairwise_combinations.js';
import { registerTier4RealWorldTests } from './tier4_realworld/test_realworld_scenarios.js';

// Parse CLI Flags
const args = process.argv.slice(2);
const options = {
    tier: null,
    feature: null,
    tap: false,
    json: false,
};

for (const arg of args) {
    if (arg.startsWith('--tier=')) {
        options.tier = parseInt(arg.split('=')[1], 10);
    } else if (arg.startsWith('--feature=')) {
        options.feature = arg.split('=')[1].toUpperCase();
    } else if (arg === '--tap') {
        options.tap = true;
    } else if (arg === '--json') {
        options.json = true;
    }
}

// Register Tier 1
if (!options.tier || options.tier === 1) {
    if (!options.feature || options.feature === 'F1') describe('Tier 1 - F1: Instant Startup', registerF1StartupTests);
    if (!options.feature || options.feature === 'F2') describe('Tier 1 - F2: Sass Pipeline', registerF2SassPipelineTests);
    if (!options.feature || options.feature === 'F3') describe('Tier 1 - F3: GTK3 CSS & Blur', registerF3Gtk3CssBlurTests);
    if (!options.feature || options.feature === 'F4') describe('Tier 1 - F4: Material Dynamic Theming', registerF4MaterialThemingTests);
    if (!options.feature || options.feature === 'F5') describe('Tier 1 - F5: Crash-Proof Notifications', registerF5NotificationsTests);
    if (!options.feature || options.feature === 'F6') describe('Tier 1 - F6: Deep Code Cleanup', registerF6CodeCleanupTests);
    if (!options.feature || options.feature === 'F7') describe('Tier 1 - F7: Saturn Super+K & Drag', registerF7SaturnDragTests);
    if (!options.feature || options.feature === 'F8') describe('Tier 1 - F8: Scroll Thickness Calibration', registerF8ScrollThicknessTests);
    if (!options.feature || options.feature === 'F9') describe('Tier 1 - F9: App Drag-and-Drop', registerF9AppDndTests);
    if (!options.feature || options.feature === 'F10') describe('Tier 1 - F10: Browser Inspection', registerF10BrowserInspectionTests);
    if (!options.feature || options.feature === 'F11') describe('Tier 1 - F11: Saturn Mode 3 Zones & Event Isolation', registerF11SaturnZonesTests);
    if (!options.feature || options.feature === 'F12') describe('Tier 1 - F12: App Widget OOP & Windows-Style Dock Reorder', registerF12DockAppOopTests);
}

// Register Tier 2
if (!options.tier || options.tier === 2) {
    if (!options.feature || options.feature === 'F1') describe('Tier 2 - BVA F1: Startup Boundaries', registerBvaF1StartupTests);
    if (!options.feature || options.feature === 'F2') describe('Tier 2 - BVA F2: Sass Boundaries', registerBvaF2SassTests);
    if (!options.feature || options.feature === 'F3') describe('Tier 2 - BVA F3: GTK3 CSS Boundaries', registerBvaF3Gtk3CssTests);
    if (!options.feature || options.feature === 'F4') describe('Tier 2 - BVA F4: Theming Boundaries', registerBvaF4ThemingTests);
    if (!options.feature || options.feature === 'F5') describe('Tier 2 - BVA F5: Notification Boundaries', registerBvaF5NotificationsTests);
    if (!options.feature || options.feature === 'F6') describe('Tier 2 - BVA F6: Cleanup Boundaries', registerBvaF6CleanupTests);
    if (!options.feature || options.feature === 'F7') describe('Tier 2 - BVA F7: Saturn Drag Boundaries', registerBvaF7SaturnDragTests);
    if (!options.feature || options.feature === 'F8') describe('Tier 2 - BVA F8: Thickness Boundaries', registerBvaF8ThicknessTests);
    if (!options.feature || options.feature === 'F9') describe('Tier 2 - BVA F9: App DND Boundaries', registerBvaF9AppDndTests);
    if (!options.feature || options.feature === 'F10') describe('Tier 2 - BVA F10: Browser Boundaries', registerBvaF10BrowserTests);
    if (!options.feature || options.feature === 'F11') describe('Tier 2 - BVA F11: Saturn Zones & Conflict Boundaries', registerBvaF11SaturnZonesTests);
    if (!options.feature || options.feature === 'F12') describe('Tier 2 - BVA F12: Dock Direct Reorder Boundaries', registerBvaF12DockDndTests);
}

// Register Tier 3
if (!options.tier || options.tier === 3) {
    if (!options.feature) describe('Tier 3 - Cross-Feature Pairwise Interactions', registerTier3CombinationTests);
}

// Register Tier 4
if (!options.tier || options.tier === 4) {
    if (!options.feature) describe('Tier 4 - Real-World End-to-End Scenarios', registerTier4RealWorldTests);
}

// Main execution
async function main() {
    const summary = await harness.run();

    if (options.json) {
        console.log(JSON.stringify(summary, null, 2));
        process.exit(summary.failed === 0 ? 0 : 1);
    }

    if (options.tap) {
        console.log(harness.toTAP());
        process.exit(summary.failed === 0 ? 0 : 1);
    }

    // Structured Human-Readable Output
    console.log('\n============================================================');
    console.log('       AGS RECONSTRUCTION & SATURN MODE E2E TEST SUITE      ');
    console.log('============================================================\n');

    let currentSuite = '';
    for (const res of summary.results) {
        if (res.suite !== currentSuite) {
            currentSuite = res.suite;
            console.log(`\n--- [${currentSuite}] ---`);
        }
        if (res.status === 'PASS') {
            console.log(`  ✓ PASS: ${res.name} (${res.durationMs}ms)`);
        } else if (res.status === 'SKIP') {
            console.log(`  - SKIP: ${res.name}`);
        } else {
            console.log(`  ✗ FAIL: ${res.name} (${res.durationMs}ms)`);
            if (res.error) {
                console.log(`    ↳ Error: ${res.error.message || res.error}`);
            }
        }
    }

    console.log('\n------------------------------------------------------------');
    console.log('TEST SUMMARY:');
    console.log(`  Total Tests Run : ${summary.total}`);
    console.log(`  Passed          : ${summary.passed}`);
    console.log(`  Failed          : ${summary.failed}`);
    console.log(`  Skipped         : ${summary.skipped}`);
    console.log(`  Duration        : ${(summary.durationMs / 1000).toFixed(2)}s`);
    console.log('------------------------------------------------------------');

    if (summary.failed > 0) {
        console.log(`\nFAILED TESTS (${summary.failed}):`);
        for (const res of summary.results.filter(r => r.status === 'FAIL')) {
            console.log(`  - [${res.suite}] ${res.name}`);
            console.log(`    ${res.error?.message || res.error}`);
        }
        console.log('\nStatus: FAIL\n');
        process.exit(1);
    } else {
        console.log('\nStatus: ALL TESTS PASSED (100%)\n');
        process.exit(0);
    }
}

main().catch((err) => {
    console.error('Fatal test runner error:', err);
    process.exit(2);
});
