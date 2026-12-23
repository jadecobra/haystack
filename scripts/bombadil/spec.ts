import {
  always,
  eventually,
  Formula,
  next,
  now,
  weighted,
} from "@antithesishq/bombadil";
import {
  actions,
  extract,
  type Fingerprint,
  registerCustomAction,
} from "@antithesishq/bombadil/browser";
import {
  clicks,
  scroll,
} from "@antithesishq/bombadil/browser/defaults/actions";
import { normalizeTickerSegment } from "../../frontend/app/utils/ticker.ts";
import { defaultActions } from "@antithesishq/bombadil/browser/defaults";
export {
  noConsoleErrors,
  noHttpErrorCodes,
  noUncaughtExceptions,
  noUnhandledPromiseRejections,
} from "@antithesishq/bombadil/browser/defaults";

const horizontalOverflow = extract((state) => {
  const docEl = state.document.documentElement;
  return docEl ? docEl.scrollWidth > docEl.clientWidth : false;
});

export const noHorizontalOverflow = always(() => !horizontalOverflow.current);

const hasNextErrorBadge = extract(
  (state) =>
    state.document.querySelector("nextjs-portal, [data-nextjs-dialog]") !==
    null,
);

export const noNextErrorBadge = always(() => !hasNextErrorBadge.current);

function isVisible(win: Window, el: Element): boolean {
  if (el.getClientRects().length === 0) return false;
  const style = win.getComputedStyle(el);
  return style.visibility !== "hidden" && style.visibility !== "collapse";
}

const hasAllDashTable = extract((state) => {
  const tables = Array.from(state.document.querySelectorAll("table")).filter(
    (table) => isVisible(state.window, table),
  );
  return tables.some((table) => {
    if (table.getAttribute("aria-busy") === "true") return false;
    const cells = Array.from(table.querySelectorAll("td"));
    if (cells.length === 0) return false;
    return cells.every((cell) => (cell.textContent ?? "").trim() === "—");
  });
});

export const noAllDashTable = always(() => !hasAllDashTable.current);

type WindowLocation = {
  origin: string;
  pathname: string;
  search: string;
};

function readLocation(win: Window | null | undefined): WindowLocation | null {
  const loc = win?.location;
  if (!loc) return null;
  const { origin, pathname, search } = loc;
  if (!origin || origin === "null" || !pathname || !pathname.startsWith("/")) {
    return null;
  }
  return { origin, pathname, search: search ?? "" };
}

function resolveSameOriginPath(
  rawHref: string | null | undefined,
  win: Window | null | undefined,
): string | null {
  if (!rawHref) return null;
  const loc = readLocation(win);
  if (!loc) return null;
  let resolved: URL;
  try {
    resolved = new URL(rawHref, loc.origin);
  } catch {
    return null;
  }
  if (resolved.origin !== loc.origin) return null;
  if (resolved.hash && resolved.pathname === loc.pathname) return null;
  return resolved.pathname + resolved.search;
}

const clickedNavTarget = extract((state) => {
  const action = state.lastAction;
  if (!action || typeof action !== "object" || !("Click" in action)) {
    return null;
  }
  const fp = action.Click.fingerprint;
  if (fp.tag.toLowerCase() !== "a") return null;
  return resolveSameOriginPath(fp.href, state.window);
});

const currentPath = extract((state) => {
  const loc = readLocation(state.window);
  return loc ? loc.pathname + loc.search : null;
});

const navInterrupted = extract((state) => {
  const action = state.lastAction;
  if (!action) return false;
  if (action === "Back" || action === "Forward" || action === "Reload") {
    return true;
  }
  if (typeof action === "object" && "Click" in action) {
    return action.Click.fingerprint.tag.toLowerCase() === "a";
  }
  return false;
});

export const navLinksOpenOwnPage = always(() => {
  const target = clickedNavTarget.current;
  if (!target) return true;
  return now(() => currentPath.current === target).or(
    next(
      eventually(
        () => currentPath.current === target || navInterrupted.current,
      ).within(5, "seconds"),
    ),
  );
});

const RESERVED_PATHS = new Set([
  "/",
  "/docs",
  "/screen",
  "/sectors",
  "/backtest",
]);

const currentPathname = extract(
  (state) => readLocation(state.window)?.pathname ?? null,
);

function onRoute(pathname: string, predicate: () => boolean): Formula {
  return always(() => {
    if (currentPathname.current !== pathname) return true;
    return now(predicate).or(
      next(
        eventually(
          () => currentPathname.current !== pathname || predicate(),
        ).within(5, "seconds"),
      ),
    );
  });
}

const tickerInputVisible = extract((state) => {
  const input = state.document.querySelector(
    'input[placeholder="enter stock ticker e.g. AAPL"]',
  );
  return input !== null && isVisible(state.window, input);
});

const homeHasTable = extract((state) =>
  Array.from(state.document.querySelectorAll("table")).some((table) =>
    isVisible(state.window, table),
  ),
);

export const homeShowsSearchWithoutTable = onRoute(
  "/",
  () => tickerInputVisible.current && !homeHasTable.current,
);

const homeSiteNavState = extract((state) => {
  const win = state.window;
  const navLinks = Array.from(
    state.document.querySelectorAll('nav[data-testid="site-nav"] a'),
  ).filter((el) => isVisible(win, el));
  const paths = navLinks
    .map((el) => resolveSameOriginPath(el.getAttribute("href"), win))
    .filter((href): href is string => href !== null);
  return {
    hasDocs: paths.some((href) => href.split("?")[0] === "/docs"),
    hasScreen: paths.some((href) => href.split("?")[0] === "/screen"),
    hasSector: paths.some((href) => href.startsWith("/sector/")),
  };
});

export const homeExposesRequiredNavLinks = onRoute("/", () => {
  const s = homeSiteNavState.current;
  return s.hasDocs && s.hasScreen && s.hasSector;
});

const docsHasExpectedHeading = extract((state) => {
  const h1 = state.document.querySelector("h1");
  return (
    h1 !== null &&
    isVisible(state.window, h1) &&
    /How metrics are calculated/.test((h1.textContent ?? "").trim())
  );
});

export const docsPageHasExpectedHeading = onRoute(
  "/docs",
  () => docsHasExpectedHeading.current,
);

const screenState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const waitStatus = doc.querySelector('[data-testid="screen-wait-status"]');
  const siteNav = doc.querySelector('nav[data-testid="site-nav"]');
  const isWaiting = waitStatus !== null && isVisible(win, waitStatus);
  const waitingComplete = isWaiting && siteNav !== null;

  const busyTable = Array.from(
    doc.querySelectorAll('table[aria-busy="true"]'),
  ).some((el) => isVisible(win, el));

  const placeholderCells = Array.from(
    doc.querySelectorAll("table td:not(:first-child)"),
  ).filter(
    (cell) => isVisible(win, cell) && (cell.textContent ?? "").trim() === "—",
  );
  const pulseCells = placeholderCells.filter((cell) => {
    const bar = cell.querySelector(".lm-skeleton-bar");
    return bar !== null && isVisible(win, bar);
  }).length;

  const oeYieldRows = Array.from(
    doc.querySelectorAll('[data-testid="screen-oe-yield"]'),
  ).filter((el) => isVisible(win, el)).length;

  const debtPressed =
    doc
      .querySelector('[data-testid="screen-debt-toggle"]')
      ?.getAttribute("aria-pressed") === "true";
  const hasSubFilter =
    doc.querySelector(
      '[data-testid="screen-sector-filter"], [data-testid="screen-sic-filter"]',
    ) !== null;

  return {
    isWaiting,
    waitingComplete,
    hasBusySkeleton:
      busyTable && pulseCells > 0 && pulseCells >= placeholderCells.length,
    oeYieldRows,
    allowZeroFiltered: debtPressed && hasSubFilter,
  };
});

export const screenWaitingHasBusyTableAndSkeleton = always(() => {
  if (currentPathname.current !== "/screen") return true;
  const s = screenState.current;
  if (!s.waitingComplete) return true;
  return s.hasBusySkeleton;
});

export const screenPageShowsOeYieldRows = onRoute("/screen", () => {
  const s = screenState.current;
  if (s.allowZeroFiltered) return true;
  return !s.isWaiting && s.oeYieldRows >= 1;
});

type SectorTopPair = {
  href: string;
  ticker: string;
};

const sectorsPageState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const loading = doc.querySelector('[data-testid="sector-top-loading"]');
  const isLoading = loading !== null && isVisible(win, loading);
  const rows = Array.from(
    doc.querySelectorAll('[data-testid="sector-top-table"] tbody tr'),
  );
  const pairs: SectorTopPair[] = [];
  for (const row of rows) {
    const groupLink = row.querySelector('[data-testid="sector-top-group-link"]');
    const tickerLink = row.querySelector(
      '[data-testid="sector-top-ticker-link"]',
    );
    if (!groupLink || !isVisible(win, groupLink)) continue;
    const href = resolveSameOriginPath(groupLink.getAttribute("href"), win);
    if (!href || !href.startsWith("/sector/")) continue;
    const ticker = tickerLink ? (tickerLink.textContent ?? "").trim() : "";
    if (ticker) pairs.push({ href, ticker });
  }
  const groupCount = Array.from(
    doc.querySelectorAll('[data-testid="sector-top-group-link"]'),
  ).filter((el) => isVisible(win, el)).length;
  return { isLoading, groupCount, pairs };
});

const sectorDetailState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const loading = doc.querySelector('[data-testid="sector-table-loading"]');
  const isLoading = loading !== null && isVisible(win, loading);
  const firstRowLink = doc.querySelector('[data-testid="sector-row-link"]');
  const firstTicker =
    firstRowLink && isVisible(win, firstRowLink)
      ? (firstRowLink.textContent ?? "").trim()
      : null;
  const rowCount = Array.from(
    doc.querySelectorAll('[data-testid="sector-row-link"]'),
  ).filter((el) => isVisible(win, el)).length;
  return { isLoading, firstTicker, rowCount };
});

const clickedSectorTopGroupHref = extract((state) => {
  const action = state.lastAction;
  if (!action || typeof action !== "object" || !("Click" in action)) {
    return null;
  }
  const fp = action.Click.fingerprint;
  if (
    fp.tag.toLowerCase() !== "a" ||
    fp.testId !== "sector-top-group-link" ||
    !fp.href
  ) {
    return null;
  }
  return resolveSameOriginPath(fp.href, state.window);
});

export const sectorsPageHasElevenGroupLinks = onRoute("/sectors", () => {
  const s = sectorsPageState.current;
  return !s.isLoading && s.groupCount === 11 && s.pairs.length === 11;
});

export const sectorsGroupTopTickerMatches = always(() => {
  if (currentPathname.current !== "/sectors") return true;
  const pairs = sectorsPageState.current.pairs;
  if (pairs.length === 0) return true;
  const expectedByHref = new Map(pairs.map((p) => [p.href, p.ticker]));
  return next(() => {
    const target = clickedSectorTopGroupHref.current;
    if (!target) return true;
    const expectedTicker = expectedByHref.get(target);
    if (!expectedTicker) return true;
    const matches = () =>
      currentPath.current === target &&
      !sectorDetailState.current.isLoading &&
      sectorDetailState.current.firstTicker === expectedTicker;
    return now(matches).or(
      next(
        eventually(() => matches() || navInterrupted.current).within(
          5,
          "seconds",
        ),
      ),
    );
  });
});

const onSectorSlugRoute = extract((state) => {
  const pathname = readLocation(state.window)?.pathname ?? null;
  return pathname !== null && pathname.startsWith("/sector/");
});

export const sectorPageHasRows = always(() => {
  const pathname = currentPathname.current;
  if (!onSectorSlugRoute.current) return true;
  const ready = () =>
    !sectorDetailState.current.isLoading &&
    sectorDetailState.current.rowCount > 0;
  return now(ready).or(
    next(
      eventually(
        () => currentPathname.current !== pathname || ready(),
      ).within(5, "seconds"),
    ),
  );
});

const backtestHasChartAndCaveats = extract((state) => {
  const hasChart = Array.from(
    state.document.querySelectorAll('[data-testid="backtest-chart"]'),
  ).some((el) => isVisible(state.window, el));
  const hasCaveats = Array.from(
    state.document.querySelectorAll('[data-testid="backtest-caveats"]'),
  ).some((el) => isVisible(state.window, el));
  return hasChart && hasCaveats;
});

export const backtestPageHasChartAndCaveats = onRoute(
  "/backtest",
  () => backtestHasChartAndCaveats.current,
);

const backtestState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const readVisibleText = (testId: string): string | null => {
    const el = doc.querySelector(`[data-testid="${testId}"]`);
    if (!el || !isVisible(win, el)) return null;
    return (el.textContent ?? "").trim();
  };

  const portfolioEnd = readVisibleText("backtest-portfolio-end");
  const baselineEnd = readVisibleText("backtest-baseline-end");
  const spyEnd = readVisibleText("backtest-spy-end");

  const startSelect = doc.querySelector<HTMLSelectElement>(
    '[data-testid="backtest-start-year"]',
  );
  const endSelect = doc.querySelector<HTMLSelectElement>(
    '[data-testid="backtest-end-year"]',
  );
  const startOptions =
    startSelect && isVisible(win, startSelect)
      ? Array.from(startSelect.options).map((opt) => ({
          value: opt.value,
          text: (opt.textContent ?? "").trim(),
        }))
      : null;

  const hasWindowError = Array.from(
    doc.querySelectorAll('[data-testid="backtest-window-error"]'),
  ).some((el) => isVisible(win, el));

  return {
    portfolioEnd,
    baselineEnd,
    spyEnd,
    startYear: startSelect ? startSelect.value : null,
    endYear: endSelect ? endSelect.value : null,
    startOptions,
    hasWindowError,
  };
});

export const backtestPageShowsDollarEndValues = onRoute("/backtest", () => {
  const s = backtestState.current;
  return (
    s.portfolioEnd !== null &&
    s.portfolioEnd.startsWith("$") &&
    s.baselineEnd !== null &&
    s.baselineEnd.startsWith("$") &&
    s.spyEnd !== null &&
    s.spyEnd.startsWith("$")
  );
});

export const backtestPageOmits2011StartYear = onRoute("/backtest", () => {
  const opts = backtestState.current.startOptions;
  return (
    opts !== null &&
    opts.length > 0 &&
    opts.every((opt) => opt.value !== "2011" && opt.text !== "2011")
  );
});

export const backtestStartYearChangeUpdatesPortfolioEnd = always(() => {
  if (currentPathname.current !== "/backtest") return true;
  const prev = backtestState.current;
  if (
    prev.startYear === null ||
    prev.endYear === null ||
    prev.portfolioEnd === null
  ) {
    return true;
  }
  return next(() => {
    if (currentPathname.current !== "/backtest") return true;
    const curr = backtestState.current;
    if (
      curr.startYear === null ||
      curr.endYear === null ||
      curr.portfolioEnd === null
    ) {
      return true;
    }
    if (curr.endYear !== prev.endYear) return true;
    if (curr.hasWindowError) {
      return curr.portfolioEnd === prev.portfolioEnd;
    }
    if (curr.startYear !== prev.startYear) {
      return curr.portfolioEnd !== prev.portfolioEnd;
    }
    return true;
  });
});

const hasHeaderLogoOffHome = extract((state) => {
  const loc = readLocation(state.window);
  if (!loc || loc.pathname === "/") return false;
  return Array.from(
    state.document.querySelectorAll('a[href="/"] img[alt="LongMuch"]'),
  ).some((img) => {
    const link = img.closest("a");
    return link !== null && isVisible(state.window, link);
  });
});

function isHeaderLogoFingerprint(fp: Fingerprint): boolean {
  if (fp.tag.toLowerCase() !== "a") return false;
  const name = (fp.accessibleName ?? "").trim();
  return (
    (fp.textContent === null || fp.textContent.trim() === "") &&
    (name === "" || name === "LongMuch")
  );
}

const clickedHeaderLogo = extract((state) => {
  const action = state.lastAction;
  if (!action || typeof action !== "object" || !("Click" in action)) {
    return false;
  }
  const fp = action.Click.fingerprint;
  if (!isHeaderLogoFingerprint(fp)) return false;
  return resolveSameOriginPath(fp.href, state.window) === "/";
});

export const logoOffHomeNavigatesToHome = always(() => {
  if (!hasHeaderLogoOffHome.current) return true;
  return next(() => {
    if (!clickedHeaderLogo.current) return true;
    const atHomeWithInput = () =>
      currentPathname.current === "/" && tickerInputVisible.current;
    return now(atHomeWithInput).or(
      next(
        eventually(() => atHomeWithInput() || navInterrupted.current).within(
          5,
          "seconds",
        ),
      ),
    );
  });
});

const selectBacktestStartYear = registerCustomAction(
  "selectBacktestStartYear",
  async (doc, win, year: string) => {
    const select = doc.querySelector<HTMLSelectElement>(
      '[data-testid="backtest-start-year"]',
    );
    if (!select) return;
    const setter = Object.getOwnPropertyDescriptor(
      HTMLSelectElement.prototype,
      "value",
    )?.set;
    if (setter) {
      setter.call(select, year);
    } else {
      select.value = year;
    }
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await new Promise<void>((resolve) => win.setTimeout(resolve, 0));
  },
);

function hrefPathname(href: string): string {
  if (
    /^[a-z]+:/i.test(href) &&
    !/^https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?(?:\/|$)/i.test(href)
  ) {
    return "";
  }
  const withoutOrigin = href.replace(/^[a-z]+:\/\/[^/?#]+/i, "");
  const cut = withoutOrigin.search(/[?#]/);
  return cut === -1 ? withoutOrigin : withoutOrigin.slice(0, cut);
}

function linkClicksFor(paths: Set<string>, includeHeaderLogo = false) {
  return clicks.filter((action) => {
    if (
      typeof action !== "object" ||
      action === null ||
      !("Click" in action)
    ) {
      return false;
    }
    const fp = action.Click.fingerprint;
    if (fp.tag.toLowerCase() !== "a" || !fp.href) return false;
    const pathname = hrefPathname(fp.href);
    if (includeHeaderLogo && pathname === "/" && isHeaderLogoFingerprint(fp)) {
      return currentPathname.current !== "/";
    }
    return paths.has(pathname) && pathname !== currentPathname.current;
  });
}

const docsAndLogoClicks = linkClicksFor(new Set(["/docs"]), true);
const screenRouteClicks = linkClicksFor(new Set(["/screen"]));
const sectorsRouteClicks = linkClicksFor(new Set(["/sectors"]));
const backtestRouteClicks = linkClicksFor(new Set(["/backtest"]));

const sectorGroupClicks = clicks.filter((action) => {
  if (
    typeof action !== "object" ||
    action === null ||
    !("Click" in action)
  ) {
    return false;
  }
  const fp = action.Click.fingerprint;
  return (
    fp.tag.toLowerCase() === "a" && fp.testId === "sector-top-group-link"
  );
});

const backtestYearActions = actions(() => {
  if (currentPathname.current !== "/backtest") return [];
  const s = backtestState.current;
  if (!s.startOptions || s.startYear === null) return [];
  return s.startOptions
    .filter((opt) => opt.value !== s.startYear)
    .map((opt) => selectBacktestStartYear(opt.value));
});

const waitForSuspense = registerCustomAction(
  "waitForSuspense",
  async (_doc, win) => {
    await new Promise<void>((resolve) => win.setTimeout(resolve, 300));
  },
);

const isAnyRouteWaiting = () =>
  screenState.current.isWaiting ||
  sectorsPageState.current.isLoading ||
  sectorDetailState.current.isLoading;

const waitWhileLoading = actions(() =>
  isAnyRouteWaiting() ? [waitForSuspense()] : [],
);

export const coverageActions = weighted([
  [6, defaultActions.when(() => !isAnyRouteWaiting())],
  [12, waitWhileLoading],
  [18, backtestRouteClicks],
  [14, sectorsRouteClicks],
  [8, screenRouteClicks],
  [4, docsAndLogoClicks],
  [4, sectorGroupClicks],
  [10, backtestYearActions],
  [1, scroll.when(() => currentPathname.current === "/")],
]);

const isTickerLoading = extract((state) =>
  Array.from(
    state.document.querySelectorAll(
      'table[aria-busy="true"], [data-testid="analyze-wait-status"], progress.lm-spinner',
    ),
  ).some((el) => isVisible(state.window, el)),
);

const hasErrorAlert = extract((state) =>
  Array.from(state.document.querySelectorAll('p[role="alert"]')).some(
    (alert) =>
      isVisible(state.window, alert) &&
      (alert.textContent ?? "").trim().length > 0,
  ),
);

const hasMetricTable = extract((state) => {
  const expandAll = Array.from(
    state.document.querySelectorAll('[data-testid="sections-expand-all"]'),
  ).some((el) => isVisible(state.window, el));
  const rows = Array.from(
    state.document.querySelectorAll("table tbody tr"),
  ).filter((row) => isVisible(state.window, row));
  return expandAll && rows.length > 0;
});

const tickerSegment = extract((state) => {
  const loc = readLocation(state.window);
  if (!loc) return null;
  const { pathname } = loc;
  if (RESERVED_PATHS.has(pathname) || pathname.startsWith("/sector/")) {
    return null;
  }
  const trimmed = pathname.replace(/^\/+/, "");
  if (!trimmed || trimmed.includes("/")) return null;
  try {
    return decodeURIComponent(trimmed);
  } catch {
    return trimmed;
  }
});

const isInvalidTickerSegment = extract((state) => {
  const loc = readLocation(state.window);
  if (!loc) return false;
  const { pathname } = loc;
  if (RESERVED_PATHS.has(pathname) || pathname.startsWith("/sector/")) {
    return false;
  }
  const trimmed = pathname.replace(/^\/+/, "");
  if (!trimmed || trimmed.includes("/")) return false;
  return normalizeTickerSegment(trimmed) === null;
});

export const tickerPageHasTableOrError = always(() => {
  const seg = tickerSegment.current;
  if (seg === null || isTickerLoading.current) return true;
  return now(() => hasMetricTable.current || hasErrorAlert.current).or(
    next(
      eventually(
        () =>
          tickerSegment.current !== seg ||
          isTickerLoading.current ||
          hasMetricTable.current ||
          hasErrorAlert.current,
      ).within(5, "seconds"),
    ),
  );
});

export const invalidTickerShowsErrorNotTable = always(() => {
  const pathname = currentPathname.current;
  if (!isInvalidTickerSegment.current) return true;
  return now(() => !hasMetricTable.current).or(
    next(
      eventually(
        () => currentPathname.current !== pathname || !hasMetricTable.current,
      ).within(5, "seconds"),
    ),
  );
});
