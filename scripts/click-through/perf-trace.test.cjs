'use strict';

const assert = require('node:assert/strict');
const { describe, it } = require('node:test');
const { evaluateFrameBudget, summarizeTrace } = require('./perf-trace.cjs');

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
});
