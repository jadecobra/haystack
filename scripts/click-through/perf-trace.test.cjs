'use strict';

const assert = require('node:assert/strict');
const { describe, it } = require('node:test');
const {
  evaluateFrameBudget,
  medianMs,
  summarizeTrace,
  summarizeWebVitals,
} = require('./perf-trace.cjs');

describe('perf-trace helper (#217)', () => {
  it('identifies the longest CrRendererMain task and its child breakdown', () => {
    const events = [
      { ph: 'M', pid: 1, tid: 10, name: 'thread_name', args: { name: 'CrRendererMain' } },
      { ph: 'M', pid: 1, tid: 20, name: 'thread_name', args: { name: 'Compositor' } },
      { ph: 'X', pid: 1, tid: 20, name: 'RunTask', ts: 1000, dur: 500000 },
      { ph: 'X', pid: 1, tid: 10, name: 'RunTask', ts: 2000, dur: 250000 },
      { ph: 'X', pid: 1, tid: 10, name: 'Paint', ts: 2100, dur: 180000 },
      { ph: 'X', pid: 1, tid: 10, name: 'UpdateLayoutTree', ts: 2000, dur: 40000 },
    ];

    const summary = summarizeTrace(events);
    assert.equal(summary.longestTaskMs, 250);
    assert.equal(summary.worstTaskName, 'RunTask');
    assert.deepEqual(summary.topBreakdown, [
      { name: 'Paint', ms: 180 },
      { name: 'UpdateLayoutTree', ms: 40 },
    ]);

    const budget = evaluateFrameBudget(summary, [], 200);
    assert.equal(budget.passed, false);
    assert.equal(budget.longestMs, 250);
    assert.equal(budget.worstName, 'RunTask');
  });

  it('passes when both trace and observer durations are within 200 ms', () => {
    const events = [
      { ph: 'M', pid: 1, tid: 10, name: 'thread_name', args: { name: 'CrRendererMain' } },
      { ph: 'X', pid: 1, tid: 10, name: 'RunTask', ts: 2000, dur: 45000 },
    ];
    const summary = summarizeTrace(events);
    const budget = evaluateFrameBudget(summary, [{ entryType: 'longtask', duration: 62.4 }], 200);
    assert.equal(budget.passed, true);
    assert.equal(budget.longestMs, 62.4);
  });

  it('gates on the median of the traces (#297)', () => {
    assert.equal(medianMs([201.4, 119.9, 150.2]), 150.2);
    assert.equal(medianMs([10, 20]), 15);
    assert.ok(Number.isNaN(medianMs([])));
  });

  it('summarizes navigation timing, LCP, long tasks, and top 10 slowest resources (#365)', () => {
    const resources = Array.from({ length: 12 }, (_, idx) => ({
      name: `http://127.0.0.1:3480/_next/static/chunk-${idx}.js?v=1`,
      duration: (idx + 1) * 10.25,
      transferSize: (idx + 1) * 100,
    }));
    const vitals = summarizeWebVitals({
      navigation: {
        responseStart: 12.34,
        domContentLoadedEventEnd: 145.67,
        loadEventEnd: 298.91,
      },
      resources,
      lcpEntries: [{ startTime: 180.2 }, { startTime: 312.46 }],
      observerEntries: [
        { entryType: 'longtask', duration: 49.9 },
        { entryType: 'longtask', duration: 55.26 },
        { entryType: 'longtask', duration: 112.84 },
        { entryType: 'long-animation-frame', duration: 210.0 },
      ],
    });

    assert.equal(vitals.ttfb_ms, 12.3);
    assert.equal(vitals.domContentLoaded_ms, 145.7);
    assert.equal(vitals.load_ms, 298.9);
    assert.equal(vitals.lcp_ms, 312.5);
    assert.equal(vitals.long_task_count, 2);
    assert.equal(vitals.long_task_max_ms, 112.8);
    assert.equal(vitals.top_resources.length, 10);
    assert.deepEqual(vitals.top_resources[0], {
      path: '/_next/static/chunk-11.js?v=1',
      duration: 123,
      transferSize: 1200,
    });
    assert.equal(vitals.top_resources[9].path, '/_next/static/chunk-2.js?v=1');
  });

  it('returns null timings and empty lists when browser metrics are absent (#365)', () => {
    assert.deepEqual(summarizeWebVitals({}), {
      ttfb_ms: null,
      domContentLoaded_ms: null,
      load_ms: null,
      lcp_ms: null,
      long_task_count: 0,
      long_task_max_ms: 0,
      top_resources: [],
    });
  });
});
