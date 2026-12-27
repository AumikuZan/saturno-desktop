/**
 * test_harness.js
 * Lightweight, robust, TAP-compliant test harness for AGS E2E test suite.
 */

import assert from 'node:assert';

class TestHarness {
    constructor() {
        this.suites = [];
        this.currentSuite = null;
        this.results = [];
        this.totalCount = 0;
        this.passCount = 0;
        this.failCount = 0;
        this.skipCount = 0;
        this.startTime = 0;
        this.endTime = 0;
    }

    describe(name, fn) {
        const suite = {
            name,
            tests: [],
        };
        this.suites.push(suite);
        const prevSuite = this.currentSuite;
        this.currentSuite = suite;
        try {
            fn();
        } finally {
            this.currentSuite = prevSuite;
        }
    }

    test(name, fn, options = {}) {
        const testCase = {
            name,
            fn,
            timeout: options.timeout || 10000,
            skip: options.skip || false,
            suite: this.currentSuite ? this.currentSuite.name : 'Default',
        };
        if (this.currentSuite) {
            this.currentSuite.tests.push(testCase);
        } else {
            let defSuite = this.suites.find(s => s.name === 'Default');
            if (!defSuite) {
                defSuite = { name: 'Default', tests: [] };
                this.suites.push(defSuite);
            }
            defSuite.tests.push(testCase);
        }
    }

    async run() {
        this.startTime = Date.now();
        this.results = [];
        this.totalCount = 0;
        this.passCount = 0;
        this.failCount = 0;
        this.skipCount = 0;

        for (const suite of this.suites) {
            for (const t of suite.tests) {
                this.totalCount++;
                const testResult = {
                    id: this.totalCount,
                    suite: suite.name,
                    name: t.name,
                    status: 'PENDING',
                    durationMs: 0,
                    error: null,
                };

                if (t.skip) {
                    testResult.status = 'SKIP';
                    this.skipCount++;
                    this.results.push(testResult);
                    continue;
                }

                const tStart = Date.now();
                try {
                    // Timeout wrapper
                    await Promise.race([
                        Promise.resolve(t.fn()),
                        new Promise((_, reject) =>
                            setTimeout(() => reject(new Error(`Test timed out after ${t.timeout}ms`)), t.timeout)
                        ),
                    ]);
                    testResult.durationMs = Date.now() - tStart;
                    testResult.status = 'PASS';
                    this.passCount++;
                } catch (err) {
                    testResult.durationMs = Date.now() - tStart;
                    testResult.status = 'FAIL';
                    testResult.error = err;
                    this.failCount++;
                }
                this.results.push(testResult);
            }
        }
        this.endTime = Date.now();
        return this.getSummary();
    }

    getSummary() {
        return {
            total: this.totalCount,
            passed: this.passCount,
            failed: this.failCount,
            skipped: this.skipCount,
            durationMs: this.endTime - this.startTime,
            results: this.results,
        };
    }

    toTAP() {
        const lines = [`1..${this.totalCount}`];
        for (const r of this.results) {
            if (r.status === 'PASS') {
                lines.push(`ok ${r.id} - [${r.suite}] ${r.name} (${r.durationMs}ms)`);
            } else if (r.status === 'SKIP') {
                lines.push(`ok ${r.id} - [${r.suite}] ${r.name} # SKIP`);
            } else {
                lines.push(`not ok ${r.id} - [${r.suite}] ${r.name} (${r.durationMs}ms)`);
                if (r.error) {
                    lines.push(`  ---`);
                    lines.push(`  message: "${String(r.error.message || r.error).replace(/"/g, '\\"')}"`);
                    if (r.error.stack) {
                        const stackSnippet = r.error.stack.split('\n').slice(0, 4).join(' ');
                        lines.push(`  stack: "${stackSnippet.replace(/"/g, '\\"')}"`);
                    }
                    lines.push(`  ...`);
                }
            }
        }
        return lines.join('\n');
    }
}

export const harness = new TestHarness();
export const describe = (name, fn) => harness.describe(name, fn);
export const test = (name, fn, options) => harness.test(name, fn, options);
export { assert };
export default harness;
