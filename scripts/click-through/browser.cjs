#!/usr/bin/env node
/**
 * Playwright browser runner for LongMuch click-through checks and verify-haystack.
 * Does NOT start Next, does NOT use ports 3000 or 8000.
 *
 * Usage:
 *   FEATURE=home-search node scripts/click-through/browser.cjs snapshot
 *   FEATURE=analyze-results node scripts/click-through/browser.cjs analyze AAPL
 *   FEATURE=home-search node scripts/click-through/browser.cjs check-issues
 *   CLICK_ORIGIN=http://127.0.0.1:3466 node scripts/click-through/browser.cjs click-through
 *
 * check-issues [path...] (default "/") FAILS (exit 1) when the Next.js overlay / badge
 * shows a visible "1 Issue" / "N Issues" (data-error=true), or when console error /
 * pageerror fires (except "Failed to load resource"). Ignoring that gate is invalid.
 *
 * If Playwright/Chromium is missing, writes browser-skipped.txt and exits 0 for
 * snapshot/analyze (HTTP proof remains valid). For check-issues, missing Playwright
 * exits 2 (hard-flag: issues gate not run).
 */
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const { evaluateFrameBudget, summarizeTrace, summarizeWebVitals } = require('./perf-trace.cjs');

const repoRoot = path.resolve(__dirname, '../..');
const skillDir = path.join(repoRoot, '.cursor/skills/verify-haystack');
const artifactsDir = path.join(skillDir, 'artifacts');
const currentRunFile = path.join(skillDir, '.current-run');

function die(msg) {
  console.error(`verify-haystack browser: ${msg}`);
  process.exit(1);
}

function loadRun() {
  const runDir = process.env.RUN_DIR || (fs.existsSync(currentRunFile)
    ? fs.readFileSync(currentRunFile, 'utf8').trim()
    : '');
  if (!runDir) die('no RUN_DIR / .current-run; run helpers/launch first');
  const envPath = path.join(runDir, 'run.env');
  if (!fs.existsSync(envPath)) die(`missing ${envPath}`);
  const env = {};
  for (const line of fs.readFileSync(envPath, 'utf8').split('\n')) {
    const i = line.indexOf('=');
    if (i > 0) env[line.slice(0, i)] = line.slice(i + 1);
  }
  return env;
}

function refuseOrigin(origin) {
  const m = String(origin).match(/:(\d+)/);
  const port = m ? m[1] : '';
  if (port === '3000' || port === '8000') {
    die(`refusing origin ${origin} (forbidden shared port)`);
  }
}

function loadPlaywright() {
  const roots = [__dirname, skillDir];
  for (const root of roots) {
    try {
      return createRequire(path.join(root, 'package.json'))('playwright');
    } catch {
      /* try next */
    }
  }
  try {
    return require('playwright');
  } catch {
    return null;
  }
}

function existingChromiumExecutables() {
  const fromEnv = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  const found = [];
  if (fromEnv && fs.existsSync(fromEnv)) found.push(fromEnv);
  const cache = path.join(
    process.env.HOME || '',
    'Library',
    'Caches',
    'ms-playwright',
  );
  if (!fs.existsSync(cache)) return found;
  const names = fs.readdirSync(cache).filter((n) => n.startsWith('chromium'));
  names.sort().reverse();
  for (const name of names) {
    const root = path.join(cache, name);
    const walk = [root];
    for (let i = 0; i < walk.length; i++) {
      let entries;
      try {
        entries = fs.readdirSync(walk[i], { withFileTypes: true });
      } catch {
        continue;
      }
      for (const ent of entries) {
        const p = path.join(walk[i], ent.name);
        if (ent.isDirectory()) {
          if (walk.length < 80) walk.push(p);
          continue;
        }
        if (
          ent.name === 'chrome-headless-shell' ||
          ent.name === 'headless_shell' ||
          ent.name === 'chrome' ||
          ent.name === 'Chromium'
        ) {
          found.push(p);
        }
      }
    }
  }
  return [...new Set(found)];
}

async function launchChromium(pw) {
  try {
    return await pw.chromium.launch({ headless: true });
  } catch (first) {
    const tried = [];
    for (const executablePath of existingChromiumExecutables()) {
      tried.push(executablePath);
      try {
        return await pw.chromium.launch({ headless: true, executablePath });
      } catch {
        /* try next binary */
      }
    }
    const extra = tried.length
      ? `; also failed executablePath fallbacks: ${tried.join(', ')}`
      : '';
    const err = new Error(
      `${first && first.message ? first.message : first}${extra}`,
    );
    throw err;
  }
}

/**
 * Detect Next.js Dev Tools "N Issues" badge / error indicator.
 * The badge lives in <nextjs-portal>'s open shadow root, so walk shadow roots for
 * [data-next-badge] and join text nodes with spaces so "1" + "Issue" reads "1 Issue".
 */
async function detectNextIssues(page, settleMs = 800) {
  // Give the badge a moment to hydrate after navigation / HMR.
  if (settleMs > 0) await page.waitForTimeout(settleMs);
  return page.evaluate(() => {
    function spacedText(root) {
      const parts = [];
      const walk = (node) => {
        if (node.nodeType === 3) {
          const text = (node.textContent || '').trim();
          if (text) parts.push(text);
          return;
        }
        if (/^(style|script)$/i.test(node.nodeName)) return;
        if (node.shadowRoot) walk(node.shadowRoot);
        for (const child of node.childNodes) walk(child);
      };
      walk(root);
      return parts.join(' ');
    }

    const badges = [];
    const portalTexts = [];
    const collect = (node) => {
      if (node.nodeType === 1) {
        if (node.hasAttribute('data-next-badge')) badges.push(node);
        if (node.matches('[data-next-badge-root], nextjs-portal, [data-nextjs-toast]')) {
          portalTexts.push(spacedText(node));
        }
      }
      if (node.shadowRoot) collect(node.shadowRoot);
      for (const child of node.children) collect(child);
    };
    collect(document.documentElement);

    const badgeInfos = badges.map((el) => ({
      error: el.getAttribute('data-error'),
      errorExpanded: el.getAttribute('data-error-expanded'),
      status: el.getAttribute('data-status'),
      text: spacedText(el),
      aria: el.getAttribute('aria-label') || '',
    }));

    const bodyText = (document.body && document.body.innerText) || '';
    const blob = [bodyText, ...portalTexts, ...badgeInfos.map((b) => `${b.text} ${b.aria}`)].join('\n');
    const issueRe = /\b(\d+)\s+Issues?\b/i;
    const m = blob.match(issueRe);

    const errorBadge = badgeInfos.find((b) => b.error === 'true');
    const issueCount = m ? Number(m[1]) : errorBadge ? 1 : 0;
    const hasIssues = Boolean(errorBadge) || (m !== null && issueCount > 0);

    return {
      hasIssues,
      issueCount: hasIssues ? issueCount || 1 : 0,
      matchText: m ? m[0] : '',
      badgeInfos,
      errorBadge: Boolean(errorBadge),
      note: hasIssues
        ? 'Next.js issues badge/overlay visible'
        : 'no Next.js issues badge text / data-error=true',
    };
  });
}

function issueArtifactNames(routePath) {
  // "/" keeps the historical filenames. Other routes get a sanitized suffix.
  if (!routePath || routePath === '/') {
    return {
      txt: 'next-issue.txt',
      json: 'next-issue-raw.json',
      png: 'next-issue.png',
      badge: 'next-issue-badge-corner.png',
    };
  }
  const safe = String(routePath).replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'path';
  return {
    txt: `next-issue-${safe}.txt`,
    json: `next-issue-${safe}-raw.json`,
    png: `next-issue-${safe}.png`,
    badge: `next-issue-${safe}-badge-corner.png`,
  };
}

function isIgnoredConsoleError(text) {
  return /Failed to load resource/i.test(text);
}

function isAgedStaleSnapshotAlert(text) {
  return /^Stale snapshot\.?$/.test(String(text || '').trim());
}

function isEdgarTimeoutError(err) {
  return Boolean(err && err.edgarTimeout);
}

function edgarTimeout(message) {
  const err = new Error(message);
  err.edgarTimeout = true;
  return err;
}

const CLICK_WIDTHS = [390, 1440];
const CLICK_METRICS_TIMEOUT_MS = 180000;
const VALID_CLICK_MODES = new Set(['preview', 'prod']);
const PREVIEW_EXCLUDED_SCENARIOS = new Set(['home', 'docs', 'screen', 'sectors', 'backtest', 'logo', 'header-footer-links', 'sector-debt-filter']);

function resolveClickMode(mode) {
  const resolved = mode || process.env.CLICK_MODE || 'prod';
  if (!VALID_CLICK_MODES.has(resolved)) {
    throw new Error(`unknown click-through mode: ${resolved} (expected 'preview' or 'prod')`);
  }
  return resolved;
}

function shouldRunScenario(mode, id) {
  if (mode === 'prod') return true;
  return !PREVIEW_EXCLUDED_SCENARIOS.has(id);
}

/**
 * SSR renders Analyze disabled. A fill that lands before hydration never reaches React state,
 * so refill until the hydrated input enables the button, then click.
 */
async function submitTicker(page, ticker, timeoutMs = 15000) {
  const input = page.locator('input[placeholder="enter stock ticker e.g. AAPL"]').first();
  const analyze = page.locator('button:not([disabled])', { hasText: 'Analyze' }).first();
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    await input.fill(ticker);
    try {
      await analyze.waitFor({ timeout: 1000 });
      break;
    } catch {
      if (Date.now() >= deadline) throw new Error('Analyze button stayed disabled after filling the ticker');
    }
  }
  await analyze.click();
}

function clickShotName(width, id) {
  const safe = String(id).replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'path';
  return `${width}-${safe}.png`;
}

async function shoot(page, outDir, width, id) {
  const file = path.join(outDir, clickShotName(width, id));
  await page.screenshot({ path: file, fullPage: true, caret: 'initial' }).catch(() => {});
  return file;
}

function attachClickWatch(page, bag, targetOrigin) {
  const onConsole = (msg) => {
    if (msg.type() !== 'error') return;
    const text = msg.text();
    if (isIgnoredConsoleError(text)) return;
    bag.consoleErrors.push(text);
  };
  const onPageError = (err) => {
    bag.consoleErrors.push(String(err && err.message ? err.message : err));
  };
  const started = new WeakSet();
  const onRequest = (req) => {
    started.add(req);
  };
  const onResponse = (res) => {
    if (!started.has(res.request())) return;
    let url = '';
    try {
      url = res.url();
    } catch {
      return;
    }
    const status = res.status();
    let pathname = '';
    let sameOrigin = false;
    try {
      const parsed = new URL(url);
      pathname = parsed.pathname;
      sameOrigin = Boolean(targetOrigin) && parsed.origin === targetOrigin;
    } catch {
      pathname = url;
    }
    const interesting = pathname.startsWith('/api/') || pathname.startsWith('/analyze');
    if (interesting || (sameOrigin && status >= 400)) {
      bag.responses.push({ url: pathname || url, status, interesting, sameOrigin });
    }
  };
  page.on('console', onConsole);
  page.on('pageerror', onPageError);
  page.on('request', onRequest);
  page.on('response', onResponse);
  return () => {
    page.off('console', onConsole);
    page.off('pageerror', onPageError);
    page.off('request', onRequest);
    page.off('response', onResponse);
  };
}

function findResponseError(responses, opts = {}) {
  const allowedApiStatuses = opts.allowedApiStatuses || [];
  for (const res of responses || []) {
    if (res.status < 400) continue;
    if (res.url.includes('/api/analyze/') && allowedApiStatuses.includes(res.status)) continue;
    if (opts.apiOnly && !res.interesting) continue;
    if (opts.nonApiOnly && (res.interesting || !res.sameOrigin)) continue;
    if (!opts.apiOnly && !opts.nonApiOnly && !res.interesting && !res.sameOrigin) continue;
    const err = new Error(`request ${res.url} status ${res.status}`);
    if (res.status === 408 || res.status === 504) err.edgarTimeout = true;
    return err;
  }
  return null;
}

async function readAlertError(page, opts = {}) {
  if (opts.allowAlert) return null;
  const alerts = (await page.locator('p[role="alert"]').allTextContents().catch(() => [])) || [];
  const filtered = alerts
    .map((text) => text.trim())
    .filter((text) => text && !(opts.allowStaleSnapshot && isAgedStaleSnapshotAlert(text)));
  const alertText = filtered.join(' ');
  if (!alertText) return null;
  if (/taking too long|timed out|timeout/i.test(alertText)) return edgarTimeout('EDGAR timeout');
  return new Error(`valid path shows an error message: ${alertText}`);
}

async function layoutProblem(page, width) {
  if (width !== 390) return null;
  return page.evaluate(() => {
    const overflowing = [];
    const nodes = [document.documentElement, document.body, ...document.querySelectorAll('body *')];
    for (const el of nodes) {
      if (!el) continue;
      const style = getComputedStyle(el);
      const hides = style.overflowX === 'hidden' || style.overflowX === 'clip';
      if (!hides && el !== document.documentElement && el !== document.body) continue;
      if (el.clientWidth < 8) continue;
      const cls = typeof el.className === 'string' ? el.className : '';
      if (cls.split(/\s+/).includes('sr-only')) continue;
      if (el.scrollWidth <= el.clientWidth + 8) continue;
      let ancestor = el.parentElement;
      let insideScroller = false;
      while (ancestor) {
        const parentStyle = getComputedStyle(ancestor);
        const scrolls = parentStyle.overflowX === 'auto' || parentStyle.overflowX === 'scroll';
        if (scrolls && ancestor.clientWidth > 0 && ancestor.scrollWidth > ancestor.clientWidth + 8) {
          insideScroller = true;
          break;
        }
        ancestor = ancestor.parentElement;
      }
      if (insideScroller) continue;
      overflowing.push(el.tagName);
    }
    if (overflowing.length === 0) return null;
    return 'content overflows or is clipped at mobile width';
  });
}

async function imageProblem(page) {
  return page.evaluate(() => {
    const images = Array.from(document.querySelectorAll('img'));
    for (const img of images) {
      if (!img.complete || img.naturalWidth === 0) {
        return `image did not load (${img.alt || img.getAttribute('src') || 'img'})`;
      }
    }
    return null;
  });
}

/**
 * Waiting-state table checks. `waiting` needs the status line and the footer nav, which renders
 * after the table, so a streamed /screen fallback is fully parsed before cells are counted.
 */
async function readWaitingTable(page, statusSelector) {
  return page.evaluate((selector) => {
    const placeholders = Array.from(document.querySelectorAll('table td:not(:first-child)')).filter(
      (cell) => (cell.textContent || '').trim() === '—',
    );
    return {
      waiting: Boolean(document.querySelector(selector) && document.querySelector('nav[data-testid="site-nav"]')),
      ariaBusy: Boolean(document.querySelector('table[aria-busy="true"]')),
      placeholderCells: placeholders.length,
      pulseCells: placeholders.filter((cell) => cell.querySelector('.lm-skeleton-bar')).length,
    };
  }, statusSelector);
}

function waitingTableProblem(state) {
  if (!state.ariaBusy) return 'waiting table is missing aria-busy="true"';
  if (state.pulseCells === 0 || state.pulseCells < state.placeholderCells) {
    return 'waiting cells are missing the skeleton pulse';
  }
  return null;
}

/**
 * /screen streams its Suspense fallback before the snapshot rows. Throttle the download so the
 * waiting table stays in the DOM long enough to check, then restore full speed.
 */
async function gotoScreenWaiting(page, url) {
  const cdp = await page.context().newCDPSession(page);
  const network = (downloadThroughput) =>
    cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 0, downloadThroughput, uploadThroughput: -1 });
  try {
    await network(16 * 1024);
    const response = await page.goto(url, { waitUntil: 'commit', timeout: 30000 });
    if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
    const deadline = Date.now() + 30000;
    while (Date.now() <= deadline) {
      const state = await readWaitingTable(page, '[data-testid="screen-wait-status"]');
      if (state.waiting) {
        const problem = waitingTableProblem(state);
        if (problem) throw new Error(problem);
        return;
      }
      await page.waitForTimeout(100);
    }
    throw new Error('screen waiting state did not render');
  } finally {
    await network(-1).catch(() => {});
    await cdp.detach().catch(() => {});
  }
}

async function assertHealthy(page, bag, width, opts = {}) {
  const detection = await detectNextIssues(page, opts.settleMs);
  if (detection.hasIssues) {
    throw new Error(`Next.js issues badge or error overlay (${detection.matchText || 'data-error=true'})`);
  }
  if (bag.consoleErrors.length > 0) {
    throw new Error(`console error: ${bag.consoleErrors[0]}`);
  }
  const apiErr = findResponseError(bag.responses, { ...opts, apiOnly: true });
  if (apiErr) throw apiErr;
  const brokenImage = await imageProblem(page);
  if (brokenImage) throw new Error(brokenImage);
  const assetErr = findResponseError(bag.responses, { ...opts, nonApiOnly: true });
  if (assetErr) throw assetErr;
  const alertErr = await readAlertError(page, opts);
  if (alertErr) throw alertErr;
  const clipped = await layoutProblem(page, width);
  if (clipped) throw new Error(clipped);
}

/** Analyze sections start collapsed (#314); open them before reading rows. */
async function expandSections(page) {
  const expandAll = page.locator('[data-testid="sections-expand-all"]');
  if ((await expandAll.count()) < 1) return;
  const cells = page.locator('table').first().locator('tr td:not(:first-child)');
  const deadline = Date.now() + 5000;
  while (Date.now() < deadline) {
    await expandAll.first().click();
    if ((await cells.count()) > 0) return;
    await page.waitForTimeout(150);
  }
}

async function waitForMetrics(page, timeoutMs, bag) {
  const started = Date.now();
  let heading = '';
  while (Date.now() - started <= timeoutMs) {
    const apiErr = findResponseError(bag && bag.responses, { apiOnly: true });
    if (apiErr) throw apiErr;
    const alertErr = await readAlertError(page, {});
    if (alertErr) {
      const retryApiErr = findResponseError(bag && bag.responses, { apiOnly: true });
      if (retryApiErr) throw retryApiErr;
      throw alertErr;
    }
    const headings = await page.locator('[data-testid="company-heading"]').allTextContents().catch(() => []);
    const sources = await page.locator('[data-testid="sec-source-link"]').allTextContents().catch(() => []);
    const hasReadySource = sources.some((text) => /source\s*:/i.test(text));
    const trimmedHeadings = headings.map((text) => text.trim()).filter(Boolean);
    const readyHeading =
      trimmedHeadings.find((text) => /source\s*:/i.test(text)) ||
      (hasReadySource
        ? trimmedHeadings.find((text) => !/\bFinancial Metrics\b/.test(text)) || ''
        : '');
    if (readyHeading) {
      heading = readyHeading;
      break;
    }
    await page.waitForTimeout(200);
  }
  if (!heading) throw edgarTimeout('EDGAR timeout waiting for metrics table');
  const alertErr = await readAlertError(page, {});
  if (alertErr) throw alertErr;
  if (!/·|\([^)]+\)|Apple/.test(heading)) throw new Error('company name is missing');
  await expandSections(page);
  const metricsTable = page.locator('table').first();
  if ((await metricsTable.count()) < 1) throw new Error('metrics table is missing');
  const cells = await metricsTable.locator('tr td:not(:first-child)').allTextContents();
  const values = cells.map((cell) => cell.trim()).filter(Boolean);
  if (values.length === 0) throw new Error('metrics table has no rows');
  const blank = values.every((cell) => cell === '—' || cell === '-' || /^nan$/i.test(cell));
  if (blank) throw new Error('metrics table values are empty');
}

async function runClickThrough(options = {}) {
  const mode = resolveClickMode(options.mode);
  const origin = String(options.origin || '').replace(/\/$/, '');
  refuseOrigin(origin);
  const targetOrigin = new URL(origin).origin;
  const outDir = options.outDir;
  fs.mkdirSync(outDir, { recursive: true });
  const widths = options.widths || CLICK_WIDTHS;
  const metricsTimeoutMs = options.metricsTimeoutMs || CLICK_METRICS_TIMEOUT_MS;
  const pw = options.playwright || loadPlaywright();
  if (!pw || !pw.chromium) {
    console.error('click-through FAIL path=setup width=0 problem=Playwright is missing');
    return 2;
  }
  let browser;
  try {
    browser = await launchChromium(pw);
  } catch (err) {
    console.error(`click-through FAIL path=setup width=0 problem=${String(err && err.message ? err.message : err)}`);
    return 2;
  }
  const results = [];
  try {
    const context = await browser.newContext({
      extraHTTPHeaders: options.headers || {},
      viewport: { width: widths[0], height: 900 },
    });
    const page = await context.newPage();
    if (options.installRoutes) await options.installRoutes(page);
    page.setDefaultTimeout(15000);

    const record = async (width, id, fn, pathOpts = {}) => {
      if (!shouldRunScenario(mode, id)) return;
      let attempts = 0;
      const runOnce = async () => {
        attempts += 1;
        const bag = { consoleErrors: [], responses: [] };
        const detach = attachClickWatch(page, bag, targetOrigin);
        try {
          await fn(bag);
          if (!pathOpts.skipOuterHealth) {
            await assertHealthy(page, bag, width, { settleMs: options.settleMs, ...pathOpts });
          }
        } finally {
          detach();
          await shoot(page, outDir, width, id);
        }
      };
      try {
        if (!pathOpts.edgar) {
          await runOnce();
        } else {
          try {
            await runOnce();
          } catch (err) {
            if (!isEdgarTimeoutError(err)) throw err;
            await runOnce();
            console.log(`click-through path=${id} width=${width} result=pass note=passed after retry`);
            results.push({ id, width, ok: true, retry: true });
            return;
          }
        }
        console.log(`click-through path=${id} width=${width} result=pass`);
        results.push({ id, width, ok: true });
      } catch (err) {
        const problem =
          pathOpts.edgar && isEdgarTimeoutError(err) && attempts >= 2
            ? 'two EDGAR timeouts'
            : String(err && err.message ? err.message : err);
        console.log(`click-through path=${id} width=${width} result=fail problem=${problem}`);
        results.push({ id, width, ok: false, problem });
      }
    };

    for (const width of widths) {
      await page.setViewportSize({ width, height: 900 });

      await record(width, 'home', async () => {
        const response = await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
        await page.locator('img[alt="LongMuch"]').first().waitFor({ timeout: 15000 });
        const tickerInput = page.locator('input[placeholder="enter stock ticker e.g. AAPL"]');
        if ((await tickerInput.count()) < 1) throw new Error('ticker form is missing');
        const analyze = page.locator('button', { hasText: 'Analyze' });
        if ((await analyze.count()) < 1) throw new Error('ticker form is missing');
      }, { edgar: false });

      await record(width, 'analyze', async (bag) => {
        await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        await submitTicker(page, 'AAPL');
        await waitForMetrics(page, metricsTimeoutMs, bag);
      }, { edgar: true });

      await record(width, 'sector', async (bag) => {
        const headings = await page.locator('[data-testid="company-heading"]').allTextContents().catch(() => []);
        const sources = await page.locator('[data-testid="sec-source-link"]').allTextContents().catch(() => []);
        const onReadyAapl =
          headings.some((text) => /source\s*:/i.test(text)) ||
          sources.some((text) => /source\s*:/i.test(text));
        if (!onReadyAapl) {
          const response = await page.goto(`${origin}/AAPL`, { waitUntil: 'domcontentloaded', timeout: 30000 });
          if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
          await waitForMetrics(page, metricsTimeoutMs, bag);
        }
        const sectorLink = page.locator('[data-testid="sector-table"] [data-testid="sector-widen-link"]').first();
        try {
          await sectorLink.waitFor({ timeout: 15000 });
        } catch {
          throw new Error('sector link is missing on the AAPL result');
        }
        const href = await sectorLink.getAttribute('href');
        if (!href || !href.startsWith('/sector/')) {
          throw new Error('sector link is missing on the AAPL result');
        }
        await sectorLink.click();
        await page.waitForURL((url) => url.pathname === href, { timeout: 20000 });
        if (new URL(page.url()).pathname !== href) {
          throw new Error(`sector link opened the wrong page (${href})`);
        }
        await page.locator('[data-testid="sector-row-link"]').first().waitFor({ timeout: 20000 });
        const peers = await page.locator('[data-testid="sector-row-link"]').count();
        if (peers < 1) throw new Error('sector page peer list is empty');
      }, { edgar: true });

      await record(width, 'deep-link', async (bag) => {
        const response = await page.goto(`${origin}/AAPL`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
        await waitForMetrics(page, metricsTimeoutMs, bag);
      }, { edgar: true });

      await record(width, 'logo', async () => {
        if (new URL(page.url()).pathname === '/') {
          throw new Error('logo check must start off home');
        }
        const logoLink = page.locator('a[href="/"]', { has: page.locator('img[alt="LongMuch"]') }).first();
        if ((await logoLink.count()) < 1) throw new Error('logo link is missing');
        await logoLink.click();
        await page.waitForURL((url) => url.pathname === '/', { timeout: 5000 });
        if (new URL(page.url()).pathname !== '/') throw new Error('logo link opened the wrong page');
        await page.locator('input[placeholder="enter stock ticker e.g. AAPL"]').first().waitFor({ timeout: 5000 });
      }, { edgar: false });

      await record(width, 'invalid-ticker', async (bag) => {
        const response = await page.goto(`${origin}/ZZZZQ`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
        const started = Date.now();
        let apiDoneAt = null;
        while (Date.now() - started <= metricsTimeoutMs) {
          const apiErr = findResponseError(bag.responses, {
            apiOnly: true,
            allowedApiStatuses: [400, 404],
          });
          if (apiErr) throw apiErr;
          const alerts = (await page.locator('p[role="alert"]').allTextContents().catch(() => []))
            .map((text) => text.trim())
            .filter(Boolean);
          if (alerts.length > 0) {
            const alertText = alerts.join(' ');
            if (/taking too long|timed out|timeout/i.test(alertText)) {
              throw edgarTimeout('EDGAR timeout');
            }
            if (/find that ticker|check the symbol/i.test(alertText)) {
              return;
            }
            throw new Error(`invalid ticker does not show its error message (${alertText})`);
          }
          if (apiDoneAt === null && bag.responses.some((res) => res.url.includes('/api/analyze/'))) {
            apiDoneAt = Date.now();
          }
          if (apiDoneAt !== null && Date.now() - apiDoneAt > 1500) {
            throw new Error('invalid ticker does not show its error message (empty)');
          }
          await page.waitForTimeout(200);
        }
        throw edgarTimeout('EDGAR timeout waiting for invalid-ticker error');
      }, { edgar: true, allowedApiStatuses: [400, 404], allowAlert: true });

      await record(width, 'screen', async (bag) => {
        await gotoScreenWaiting(page, `${origin}/screen`);
        const started = Date.now();
        let rows = 0;
        while (Date.now() - started <= 30000) {
          const apiErr = findResponseError(bag.responses, { apiOnly: true });
          if (apiErr) throw apiErr;
          const alertErr = await readAlertError(page, { allowStaleSnapshot: true });
          if (alertErr) throw alertErr;
          rows = await page.locator('[data-testid="screen-oe-yield"]').count();
          if (rows >= 1) break;
          await page.waitForTimeout(200);
        }
        if (rows < 1) throw new Error('screen table has no rows');
      }, { edgar: false, allowStaleSnapshot: true });

      await record(width, 'sectors', async (bag) => {
        const response = await page.goto(`${origin}/sectors`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
        const started = Date.now();
        let groupCount = 0;
        while (Date.now() - started <= 30000) {
          const apiErr = findResponseError(bag.responses, { apiOnly: true });
          if (apiErr) throw apiErr;
          const alertErr = await readAlertError(page, { allowStaleSnapshot: true });
          if (alertErr) throw alertErr;
          groupCount = await page.locator('[data-testid="sector-top-group-link"]').count();
          if (groupCount >= 11) break;
          await page.waitForTimeout(200);
        }
        if (groupCount < 11) throw new Error(`sectors table expected 11 groups, got ${groupCount}`);
        await assertHealthy(page, bag, width, { settleMs: options.settleMs, edgar: false, allowStaleSnapshot: true });
        const firstGroupLink = page.locator('[data-testid="sector-top-group-link"]').first();
        const firstTickerLink = page.locator('[data-testid="sector-top-ticker-link"]').first();
        const groupHref = await firstGroupLink.getAttribute('href');
        const tickerHref = await firstTickerLink.getAttribute('href');
        const expectedTopTicker = ((await firstTickerLink.textContent()) || '').trim();
        if (!groupHref || !groupHref.startsWith('/sector/')) {
          throw new Error(`invalid group href on /sectors: ${groupHref}`);
        }
        if (!tickerHref || !/^\/[A-Z0-9.-]+$/.test(tickerHref)) {
          throw new Error(`invalid ticker href on /sectors: ${tickerHref}`);
        }
        await Promise.all([
          page.waitForURL((url) => url.pathname === groupHref.split('?')[0], { timeout: 15000 }),
          firstGroupLink.click(),
        ]);
        await page.locator('[data-testid="sector-row-link"]').first().waitFor({ timeout: 15000 });
        const sectorTopTicker = ((await page.locator('[data-testid="sector-row-link"]').first().textContent()) || '').trim();
        if (sectorTopTicker !== expectedTopTicker) {
          throw new Error(`/sectors top ${expectedTopTicker} !== ${groupHref} top ${sectorTopTicker}`);
        }
        await page.goto(`${origin}/sectors`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        await page.locator('[data-testid="sector-top-ticker-link"]').first().waitFor({ timeout: 15000 });
        await Promise.all([
          page.waitForURL((url) => url.pathname === tickerHref, { timeout: 15000 }),
          page.locator('[data-testid="sector-top-ticker-link"]').first().click(),
        ]);
      }, { edgar: false, allowStaleSnapshot: true });

      await record(width, 'sector-debt-filter', async () => {
        const res = await page.goto(`${origin}/sector/information-technology?debt=none`, {
          waitUntil: 'domcontentloaded',
          timeout: 30000,
        });
        if (res && res.status() >= 400) throw new Error(`page status ${res.status()}`);
        await page.locator('[data-testid="sector-debt-toggle"]').waitFor({ timeout: 15000 });
        await page.locator('[data-testid="sector-debt-caveat"]').waitFor({ timeout: 15000 });
        const debtCells = page.locator('[data-testid="sector-de"]');
        const debtCount = await debtCells.count();
        if (debtCount < 1) throw new Error('expected at least 1 debt-free row on /sector/information-technology?debt=none');
        const texts = await debtCells.allTextContents();
        const nonZero = texts.filter((t) => t.trim() !== '0 (no debt)');
        if (nonZero.length > 0) {
          throw new Error(`expected all debt cells to read "0 (no debt)", got: ${nonZero.slice(0, 3).join(', ')}`);
        }

        const finRes = await page.goto(`${origin}/sector/financials`, {
          waitUntil: 'domcontentloaded',
          timeout: 30000,
        });
        if (finRes && finRes.status() >= 400) throw new Error(`page status ${finRes.status()}`);
        await page.locator('[data-testid="sector-table"]').waitFor({ timeout: 15000 });
        const toggleCount = await page.locator('[data-testid="sector-debt-toggle"]').count();
        if (toggleCount !== 0) throw new Error(`expected no debt toggle on /sector/financials, got ${toggleCount}`);
      }, { edgar: false, allowStaleSnapshot: true });

      await record(width, 'backtest', async () => {
        const response = await page.goto(`${origin}/backtest`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
        await page.locator('[data-testid="backtest-portfolio-end"]').waitFor({ timeout: 15000 });
        await page.locator('svg[data-testid="backtest-chart"]').waitFor({ timeout: 15000 });
        await page.locator('[data-testid="backtest-caveats"]').waitFor({ timeout: 15000 });
        const initialPortfolio = ((await page.locator('[data-testid="backtest-portfolio-end"]').textContent()) || '').trim();
        const initialSpy = ((await page.locator('[data-testid="backtest-spy-end"]').textContent()) || '').trim();
        const initialBaseline = ((await page.locator('[data-testid="backtest-baseline-end"]').textContent()) || '').trim();
        if (!initialPortfolio.startsWith('$') || !initialSpy.startsWith('$') || !initialBaseline.startsWith('$')) {
          throw new Error('backtest end values are missing');
        }
        const startSelect = page.locator('[data-testid="backtest-start-year"]');
        const options = await startSelect.locator('option').allTextContents();
        if (options.includes('2011')) {
          throw new Error('excluded year 2011 must not be selectable');
        }
        if (options.includes('2015')) {
          await startSelect.selectOption('2015');
          const updatedPortfolio = ((await page.locator('[data-testid="backtest-portfolio-end"]').textContent()) || '').trim();
          if (updatedPortfolio === initialPortfolio) {
            throw new Error('changing start year did not update backtest end value');
          }
        }
      }, { edgar: false });

      await record(width, 'docs', async () => {
        const response = await page.goto(`${origin}/docs`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        if (response && response.status() >= 400) throw new Error(`page status ${response.status()}`);
        const h1 = ((await page.locator('h1').first().textContent()) || '').trim();
        if (!/How metrics are calculated/.test(h1)) throw new Error('docs text is missing');
      }, { edgar: false });

      await record(width, 'header-footer-links', async () => {
        await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded', timeout: 30000 });
        const hrefs = await page.locator('nav[data-testid="site-nav"] a, a[href="/"]:has(img[alt="LongMuch"])').evaluateAll((els) => {
          const out = [];
          for (const el of els) {
            const href = el.getAttribute('href');
            if (href && href.startsWith('/') && !out.includes(href)) out.push(href);
          }
          return out;
        });
        const hasDocs = hrefs.some((href) => href.split('?')[0] === '/docs');
        const hasScreen = hrefs.some((href) => href.split('?')[0] === '/screen');
        const hasSector = hrefs.some((href) => href.startsWith('/sector/'));
        if (!hasDocs || !hasScreen || !hasSector) {
          throw new Error('header or footer links are missing');
        }
        for (const href of hrefs) {
          const linkBag = { consoleErrors: [], responses: [] };
          const detachLink = attachClickWatch(page, linkBag, targetOrigin);
          try {
            const response = await page.goto(`${origin}${href}`, { waitUntil: 'domcontentloaded', timeout: 30000 });
            const status = response ? response.status() : 0;
            if (status >= 400) throw new Error(`link ${href} status ${status}`);
            const pathname = new URL(page.url()).pathname;
            const expected = href.split('?')[0];
            if (pathname !== expected && !(expected === '/' && pathname === '/')) {
              throw new Error(`link ${href} opened the wrong page ${pathname}`);
            }
            const title = await page.title();
            const bodyText = ((await page.locator('body').innerText()) || '').slice(0, 400);
            if (/404|page could not be found|this page does not exist/i.test(`${title}\n${bodyText}`) && expected !== '/') {
              throw new Error(`link ${href} opened a 404`);
            }
            if (expected.startsWith('/sector/')) {
              await page
                .locator('[data-testid="sector-row-link"], [data-testid="sector-table-missing"]')
                .first()
                .waitFor({ timeout: 15000 });
            } else if (expected === '/screen') {
              await page
                .locator('[data-testid="screen-oe-yield"], p[role="alert"]')
                .first()
                .waitFor({ timeout: 15000 });
            }
            await assertHealthy(page, linkBag, width, {
              allowStaleSnapshot: expected === '/screen',
              settleMs: options.settleMs ?? 250,
            });
          } finally {
            detachLink();
          }
        }
      }, { edgar: false, skipOuterHealth: true });
    }
  } finally {
    await browser.close();
  }
  const failed = results.filter((row) => !row.ok);
  return failed.length === 0 ? 0 : 1;
}

function fixtureAnalyzeAllowed(env) {
  return env.CLICK_ALLOW_FIXTURE === '1';
}

function analyzeSourceReady(text, allowFixture) {
  if (!text) return false;
  if (
    text.includes('Source: SEC filings (EDGAR)') ||
    text.includes('source : EDGAR')
  ) {
    return true;
  }
  return (
    allowFixture === true &&
    (text.includes('Source: SEC filings (FIXTURE)') ||
      text.includes('source : FIXTURE'))
  );
}

module.exports = {
  runClickThrough,
  detectNextIssues,
  loadPlaywright,
  launchChromium,
  fixtureAnalyzeAllowed,
  analyzeSourceReady,
  PREVIEW_EXCLUDED_SCENARIOS,
  resolveClickMode,
  shouldRunScenario,
};

async function writeIssueArtifacts(outDir, label, detection, page, routePath) {
  const names = issueArtifactNames(routePath);
  const lines = [
    `NEXT ISSUE CHECK (${label})`,
    `path=${routePath || '/'}`,
    `hasIssues=${detection.hasIssues}`,
    `issueCount=${detection.issueCount}`,
    `matchText=${detection.matchText || '(none)'}`,
    `errorBadge=${detection.errorBadge}`,
    `consoleErrors=${(detection.consoleErrors || []).length}`,
    `note=${detection.note}`,
    `badges=${JSON.stringify(detection.badgeInfos || [])}`,
    `console=${JSON.stringify(detection.consoleErrors || [])}`,
    '',
  ];
  fs.writeFileSync(path.join(outDir, names.txt), lines.join('\n'));
  fs.writeFileSync(path.join(outDir, names.json), JSON.stringify(detection, null, 2));
  try {
    await page.screenshot({ path: path.join(outDir, names.png), fullPage: true, caret: 'initial' });
    const badge = page.locator('[data-next-badge]').first();
    if (await badge.count()) {
      await badge.screenshot({ path: path.join(outDir, names.badge), caret: 'initial' }).catch(() => {});
    }
  } catch {
    /* screenshots are best-effort */
  }
}

/**
 * Navigate one path, collect console errors + pageerrors from navigation start,
 * wait for ticker auto-analyze, then run the badge detector.
 */
async function checkIssuesOnPath(page, origin, routePath) {
  const consoleErrors = [];
  const onConsole = (msg) => {
    if (msg.type() !== 'error') return;
    const text = msg.text();
    if (isIgnoredConsoleError(text)) return;
    consoleErrors.push(text);
  };
  const onPageError = (err) => {
    consoleErrors.push(String(err && err.message ? err.message : err));
  };
  page.on('console', onConsole);
  page.on('pageerror', onPageError);
  try {
    const target = routePath.startsWith('/') ? routePath : `/${routePath}`;
    await page.goto(origin + target, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(3000);
    const detection = await detectNextIssues(page);
    detection.consoleErrors = consoleErrors.slice();
    detection.path = target;
    return detection;
  } finally {
    page.off('console', onConsole);
    page.off('pageerror', onPageError);
  }
}

if (require.main === module) (async () => {
  const cmd = process.argv[2] || 'snapshot';
  if (cmd === 'click-through') {
    const origin = process.env.CLICK_ORIGIN || process.env.FRONTEND_ORIGIN || (() => {
      const run = loadRun();
      return run.FRONTEND_ORIGIN;
    })();
    const outDir = process.env.CLICK_OUT_DIR || path.join(artifactsDir, 'click-through');
    const code = await runClickThrough({
      origin,
      outDir,
      mode: process.env.CLICK_MODE || 'prod',
      playwright: loadPlaywright(),
    });
    process.exit(code);
  }

  const origin = process.env.FRONTEND_ORIGIN || loadRun().FRONTEND_ORIGIN;
  refuseOrigin(origin);

  const feature = process.env.FEATURE || (cmd === 'analyze' ? 'analyze-results' : 'home-search');
  const outDir = path.join(artifactsDir, feature);
  fs.mkdirSync(outDir, { recursive: true });

  const pw = loadPlaywright();
  if (!pw || !pw.chromium) {
    const msg = 'playwright module not importable; HTTP proof remains valid but Next issues badge gate did not run';
    fs.writeFileSync(path.join(outDir, 'browser-skipped.txt'), msg + '\n');
    console.log(`browser skipped: ${msg}`);
    if (cmd === 'check-issues') {
      console.error('NEXT_ISSUES_CHECK=skipped (Playwright missing); prove that ignores this gate is invalid');
      process.exit(2);
    }
    process.exit(0);
  }

  let browser;
  try {
    browser = await launchChromium(pw);
  } catch (err) {
    const msg = String(err && err.message ? err.message : err);
    fs.writeFileSync(path.join(outDir, 'browser-skipped.txt'), msg);
    console.log(`browser skipped (chromium not installed): ${msg}`);
    if (cmd === 'check-issues') {
      console.error('NEXT_ISSUES_CHECK=skipped (Chromium missing); prove that ignores this gate is invalid');
      process.exit(2);
    }
    process.exit(0);
  }

  const reducedMotion =
    process.argv.includes('--reduced-motion') || process.env.REDUCED_MOTION === 'reduce';
  const context =
    cmd === 'analyze'
      ? await browser.newContext({
          viewport: { width: 390, height: 844 },
          deviceScaleFactor: 3,
          isMobile: true,
          hasTouch: true,
          reducedMotion: reducedMotion ? 'reduce' : 'no-preference',
        })
      : await browser.newContext();
  if (cmd === 'analyze') {
    await context.addInitScript(() => {
      window.__perfLongFrames = [];
      window.__perfLcpEntries = [];
      if (typeof PerformanceObserver !== 'function') return;
      for (const entryType of ['longtask', 'long-animation-frame']) {
        try {
          const observer = new PerformanceObserver((list) => {
            for (const entry of list.getEntries()) {
              window.__perfLongFrames.push({
                entryType: entry.entryType,
                name: entry.name,
                startTime: entry.startTime,
                duration: entry.duration,
                blockingDuration:
                  typeof entry.blockingDuration === 'number' ? entry.blockingDuration : null,
              });
            }
          });
          observer.observe({ type: entryType, buffered: true });
        } catch {
          /* entryType not supported in this browser build */
        }
      }
      try {
        const lcpObserver = new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) {
            window.__perfLcpEntries.push({
              startTime: entry.startTime,
              size: entry.size,
            });
          }
        });
        lcpObserver.observe({ type: 'largest-contentful-paint', buffered: true });
      } catch {
        /* largest-contentful-paint not supported in this browser build */
      }
    });
  }
  const page = await context.newPage();
  const cdp = cmd === 'analyze' ? await context.newCDPSession(page) : null;
  if (cdp) {
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });
  }
  try {
    await page.goto(origin + '/', { waitUntil: 'domcontentloaded', timeout: 30000 });
    const h1 = await page.locator('h1').first().textContent();

    if (cmd === 'check-issues') {
      const paths = process.argv.slice(3).filter(Boolean);
      const routePaths = paths.length > 0 ? paths : ['/'];
      let failed = false;
      for (const routePath of routePaths) {
        const detection = await checkIssuesOnPath(page, origin, routePath);
        await writeIssueArtifacts(outDir, 'check-issues', detection, page, detection.path);
        const consoleCount = (detection.consoleErrors || []).length;
        console.log(
          `NEXT_ISSUES_CHECK path=${detection.path} badge=${detection.issueCount || 0} console_errors=${consoleCount}`
        );
        if (detection.hasIssues || consoleCount > 0) failed = true;
      }
      if (failed) {
        console.error('NEXT_ISSUES_FAIL: visible Next issues badge or console error');
        process.exit(1);
      }
      process.exit(0);
    }

    const shot = path.join(outDir, `${cmd === 'analyze' ? 'analyze' : 'snapshot'}.png`);
    // Default caret: 'hide' sets inline caret-color on inputs; before hydration React reports a mismatch (1 Issue).
    await page.screenshot({ path: shot, fullPage: true, caret: 'initial' });
    fs.writeFileSync(path.join(outDir, `${cmd === 'analyze' ? 'analyze' : 'snapshot'}.h1.txt`), String(h1 || '').trim() + '\n');

    // Always gate on Next issues for snapshot / analyze — ignoring the badge is invalid.
    let detection = await detectNextIssues(page);
    await writeIssueArtifacts(outDir, cmd === 'analyze' ? 'before-analyze' : 'snapshot', detection, page);
    if (detection.hasIssues) {
      console.error(
        `NEXT_ISSUES_FAIL: visible Next issues badge (${detection.matchText || 'data-error=true'}; count=${detection.issueCount})`
      );
      process.exit(1);
    }

    if (cmd === 'analyze') {
      const tickerArg = process.argv.slice(3).find((a) => a && !a.startsWith('-'));
      const ticker = (tickerArg || 'AAPL').toUpperCase();
      const traceEvents = [];
      const traceComplete = new Promise((resolve) => {
        cdp.once('Tracing.tracingComplete', resolve);
      });
      cdp.on('Tracing.dataCollected', (event) => {
        if (event && Array.isArray(event.value)) {
          traceEvents.push(...event.value);
        }
      });
      await page.evaluate(() => {
        window.__perfLongFrames = [];
      });
      await cdp.send('Tracing.start', {
        categories: [
          'devtools.timeline',
          'disabled-by-default-devtools.timeline',
          'disabled-by-default-devtools.timeline.frame',
          'blink.animations',
          'cc',
          'benchmark',
        ].join(','),
        transferMode: 'ReportEvents',
      });
      const setDownload = (downloadThroughput) =>
        cdp.send('Network.emulateNetworkConditions', {
          offline: false,
          latency: 0,
          downloadThroughput,
          uploadThroughput: -1,
        });
      let waitTable;
      let waitHtml;
      let waitStatus;
      let groupCount;
      try {
        await setDownload(16 * 1024);
        await submitTicker(page, ticker);
        await page.waitForSelector('[data-testid="analyze-wait-status"]', { timeout: 5000 });
        await expandSections(page);
        waitTable = await readWaitingTable(page, '[data-testid="analyze-wait-status"]');
        waitHtml = await page.content();
        fs.writeFileSync(path.join(outDir, 'wait.html'), waitHtml);
        await page.screenshot({ path: path.join(outDir, 'wait.png'), fullPage: true, caret: 'initial' });
        waitStatus = (await page.locator('[data-testid="analyze-wait-status"]').textContent()) || '';
        groupCount = await page.locator('th[scope="colgroup"]').count();
      } finally {
        await setDownload(-1).catch(() => {});
      }
      const hasSkeleton = waitHtml.includes('Financial Metrics') && waitHtml.includes('—');
      const forbiddenWait = /cold start|waking|Render|API/i.test(waitStatus);
      fs.writeFileSync(
        path.join(outDir, 'wait.meta.txt'),
        [
          `ticker=${ticker}`,
          `status=${waitStatus.trim()}`,
          `group_headers=${groupCount}`,
          `has_skeleton=${hasSkeleton}`,
          `forbidden_copy=${forbiddenWait}`,
          `aria_busy=${waitTable.ariaBusy}`,
          `pulse_cells=${waitTable.pulseCells}`,
        ].join('\n') + '\n'
      );
      if (forbiddenWait) {
        console.error('WAIT_UX_FAIL: forbidden copy in status line');
        process.exit(1);
      }
      if (waitStatus.trim() !== 'Working…') {
        console.error('WAIT_UX_FAIL: unexpected status line');
        process.exit(1);
      }
      const waitTableError = waitingTableProblem(waitTable);
      if (waitTableError) {
        console.error(`WAIT_UX_FAIL: ${waitTableError}`);
        process.exit(1);
      }
      detection = await detectNextIssues(page, 0);
      await writeIssueArtifacts(outDir, 'waiting', detection, page);
      if (detection.hasIssues) {
        console.error(
          `NEXT_ISSUES_FAIL while waiting: visible Next issues badge (${detection.matchText || 'data-error=true'}; count=${detection.issueCount})`
        );
        process.exit(1);
      }
      await page.waitForFunction(
        new Function(
          'allowFixture',
          `const text = document.body && document.body.innerText; return (${analyzeSourceReady.toString()})(text, allowFixture);`,
        ),
        fixtureAnalyzeAllowed(process.env),
        { timeout: 180000 },
      );
      const html = await page.content();
      fs.writeFileSync(path.join(outDir, 'after-click.html'), html);
      await page.screenshot({ path: path.join(outDir, 'after-click.png'), fullPage: true, caret: 'initial' });
      const hasTable =
        html.includes('Financial Metrics') ||
        html.includes('data-testid="sec-source-link"');
      const readyGroups = await page.locator('th[scope="colgroup"]').count();
      fs.writeFileSync(
        path.join(outDir, 'after-click.meta.txt'),
        [
          `ticker=${ticker}`,
          `h1=${String(h1 || '').trim()}`,
          `has_table=${hasTable}`,
          `ready_group_headers=${readyGroups}`,
          `wait_status=${waitStatus.trim()}`,
        ].join('\n') + '\n'
      );
      detection = await detectNextIssues(page);
      await writeIssueArtifacts(outDir, 'after-analyze', detection, page);
      if (detection.hasIssues) {
        console.error(
          `NEXT_ISSUES_FAIL after analyze: visible Next issues badge (${detection.matchText || 'data-error=true'}; count=${detection.issueCount})`
        );
        process.exit(1);
      }
      await cdp.send('Tracing.end');
      await traceComplete;
      const observerEntries = await page.evaluate(() => window.__perfLongFrames || []);
      const browserTimings = await page.evaluate(() => {
        const nav = performance.getEntriesByType('navigation')[0] || null;
        const resources = performance.getEntriesByType('resource').map((r) => ({
          name: r.name,
          duration: r.duration,
          transferSize: r.transferSize,
        }));
        return {
          navigation: nav
            ? {
                responseStart: nav.responseStart,
                domContentLoadedEventEnd: nav.domContentLoadedEventEnd,
                loadEventEnd: nav.loadEventEnd,
              }
            : null,
          resources,
          lcpEntries: window.__perfLcpEntries || [],
        };
      });
      const webVitals = summarizeWebVitals({ ...browserTimings, observerEntries });
      const traceTag = reducedMotion ? 'trace-reduced' : 'trace';
      const traceFile = path.join(outDir, `${traceTag}.json`);
      fs.writeFileSync(traceFile, JSON.stringify({ traceEvents }));
      const summary = summarizeTrace(traceEvents);
      const budget = evaluateFrameBudget(summary, observerEntries, 200);
      const summaryFile = path.join(outDir, `${traceTag}-summary.json`);
      fs.writeFileSync(
        summaryFile,
        JSON.stringify({ reducedMotion, summary, budget, webVitals, observerEntries }, null, 2) + '\n',
      );
      const breakdownText = budget.topBreakdown.map((b) => `${b.name}:${b.ms}ms`).join(',') || 'none';
      console.log(
        `PERF_TRACE reduced_motion=${reducedMotion} longest_ms=${budget.longestMs} trace_longest_ms=${budget.traceLongestMs} observer_longest_ms=${budget.observerLongestMs} worst=${budget.worstName} breakdown=${breakdownText} trace=${traceFile}`
      );
      console.log(
        `PERF_VITALS reduced_motion=${reducedMotion} ttfb_ms=${webVitals.ttfb_ms} domContentLoaded_ms=${webVitals.domContentLoaded_ms} load_ms=${webVitals.load_ms} lcp_ms=${webVitals.lcp_ms} long_tasks=${webVitals.long_task_count} long_task_max_ms=${webVitals.long_task_max_ms} resources=${browserTimings.resources.length}`
      );
      if (!budget.passed && process.env.PERF_TRACE_NO_GATE !== '1') {
        console.error(
          `PERF_TRACE_FAIL: longest frame/task ${budget.longestMs} ms (> ${budget.thresholdMs} ms) [${budget.worstName}] breakdown=${breakdownText}`
        );
        process.exit(1);
      }
      console.log(`analyze click ticker=${ticker} has_table=${hasTable} screenshot=${path.join(outDir, 'after-click.png')}`);
    } else {
      console.log(`snapshot h1=${String(h1 || '').trim()} screenshot=${shot}`);
    }
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
