#!/usr/bin/env node
/**
 * tests/run_adversarial_m3.js
 * Standalone executable for Milestone M3 Adversarial Empirical Stress Testing.
 */

import harness, { describe } from './harness.js';
import { registerM3AdversarialStressTests } from './adversarial_stress_m3.js';

describe('Adversarial Empirical Stress Suite — Milestone M3 (Saturno)', registerM3AdversarialStressTests);

const summary = await harness.run();
console.log(harness.toTAP());
console.log(`\n============================================================`);
console.log(`M3 ADVERSARIAL STRESS TEST SUMMARY:`);
console.log(`  Total  : ${summary.total}`);
console.log(`  Passed : ${summary.passed}`);
console.log(`  Failed : ${summary.failed}`);
console.log(`  Duration: ${(summary.durationMs / 1000).toFixed(2)}s`);
console.log(`============================================================`);

if (summary.failed > 0) {
    process.exit(1);
} else {
    process.exit(0);
}
