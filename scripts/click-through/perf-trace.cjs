'use strict';

const MAIN_THREAD_TASK_NAMES = new Set([
  'RunTask',
  'ThreadControllerImpl::RunTask',
  'ThreadControllerImpl::DoWork',
]);

function findMainThreadIds(traceEvents) {
  const ids = new Set();
  for (const ev of traceEvents) {
    if (
      ev &&
      ev.ph === 'M' &&
      ev.name === 'thread_name' &&
      ev.args &&
      ev.args.name === 'CrRendererMain'
    ) {
      ids.add(`${ev.pid}:${ev.tid}`);
    }
  }
  return ids;
}

function summarizeTrace(traceEvents, options = {}) {
  const events = Array.isArray(traceEvents) ? traceEvents : [];
  const startTs = typeof options.startTs === 'number' ? options.startTs : -Infinity;
  const endTs = typeof options.endTs === 'number' ? options.endTs : Infinity;
  const mainThreads = findMainThreadIds(events);

  const mainEvents = [];
  for (const ev of events) {
    if (!ev || ev.ph !== 'X' || typeof ev.dur !== 'number') continue;
    if (mainThreads.size > 0 && !mainThreads.has(`${ev.pid}:${ev.tid}`)) continue;
    if (ev.ts < startTs || ev.ts > endTs) continue;
    mainEvents.push(ev);
  }

  let worstTask = null;
  for (const ev of mainEvents) {
    const isTask = MAIN_THREAD_TASK_NAMES.has(ev.name);
    if (!isTask) continue;
    if (!worstTask || ev.dur > worstTask.dur) {
      worstTask = ev;
    }
  }

  if (!worstTask) {
    for (const ev of mainEvents) {
      if (!worstTask || ev.dur > worstTask.dur) {
        worstTask = ev;
      }
    }
  }

  const breakdown = {};
  if (worstTask) {
    const taskStart = worstTask.ts;
    const taskEnd = worstTask.ts + worstTask.dur;
    for (const ev of mainEvents) {
      if (ev === worstTask) continue;
      if (ev.ts >= taskStart && ev.ts + ev.dur <= taskEnd) {
        if (!MAIN_THREAD_TASK_NAMES.has(ev.name)) {
          breakdown[ev.name] = Math.round(((breakdown[ev.name] || 0) + ev.dur / 1000) * 10) / 10;
        }
      }
    }
  }

  const longestTaskMs = worstTask ? Math.round((worstTask.dur / 1000) * 10) / 10 : 0;
  const topBreakdown = Object.entries(breakdown)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5)
    .map(([name, ms]) => ({ name, ms }));

  return {
    totalEvents: events.length,
    mainThreadEvents: mainEvents.length,
    longestTaskMs,
    worstTaskName: worstTask ? worstTask.name : null,
    worstTaskStartUs: worstTask ? worstTask.ts : null,
    worstTaskDurUs: worstTask ? worstTask.dur : 0,
    topBreakdown,
  };
}

function evaluateFrameBudget(summary, observerEntries = [], thresholdMs = 200) {
  const observerMax = observerEntries.reduce(
    (max, entry) => Math.max(max, Number(entry.duration) || 0),
    0,
  );
  const longestMs = Math.round(Math.max(summary.longestTaskMs || 0, observerMax) * 10) / 10;
  const worstName =
    observerMax > (summary.longestTaskMs || 0)
      ? `observer:${observerEntries.find((e) => (Number(e.duration) || 0) === observerMax)?.entryType || 'longtask'}`
      : summary.worstTaskName || 'unknown';
  const passed = longestMs <= thresholdMs;
  return {
    passed,
    thresholdMs,
    longestMs,
    traceLongestMs: summary.longestTaskMs || 0,
    observerLongestMs: Math.round(observerMax * 10) / 10,
    worstName,
    topBreakdown: summary.topBreakdown || [],
  };
}

function medianMs(values) {
  const sorted = values.map(Number).sort((a, b) => a - b);
  if (sorted.length === 0 || sorted.some(Number.isNaN)) return NaN;
  const mid = sorted.length >> 1;
  const value = sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  return Math.round(value * 10) / 10;
}

module.exports = {
  medianMs,
  evaluateFrameBudget,
  findMainThreadIds,
  summarizeTrace,
};
