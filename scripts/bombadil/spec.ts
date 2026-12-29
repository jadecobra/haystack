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

function isInsideHorizontalScroller(win: Window, el: Element): boolean {
  let ancestor = el.parentElement;
  while (ancestor) {
    const style = win.getComputedStyle(ancestor);
    const scrolls =
      style.overflowX === "auto" || style.overflowX === "scroll";
    if (
      scrolls &&
      ancestor.clientWidth > 0 &&
      ancestor.scrollWidth > ancestor.clientWidth + 8
    ) {
      return true;
    }
    ancestor = ancestor.parentElement;
  }
  return false;
}

const mobileClippedOverflow = extract((state) => {
  const win = state.window;
  const doc = state.document;
  if (win.innerWidth > 390) return false;
  const nodes: Array<Element | null> = [
    doc.documentElement,
    doc.body,
    ...Array.from(doc.querySelectorAll("body *")),
  ];
  for (const el of nodes) {
    if (!el) continue;
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") continue;
    const style = win.getComputedStyle(el);
    const hides = style.overflowX === "hidden" || style.overflowX === "clip";
    if (!hides && el !== doc.documentElement && el !== doc.body) continue;
    if (el.clientWidth < 8) continue;
    if (el.classList.contains("sr-only")) continue;
    if (el.scrollWidth <= el.clientWidth + 8) continue;
    if (isInsideHorizontalScroller(win, el)) continue;
    return true;
  }
  return false;
});

export const noMobileClippedOverflow = always(
  () => !mobileClippedOverflow.current,
);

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

const imageLoadState = extract((state) => {
  const images = Array.from(state.document.querySelectorAll("img")).filter(
    (img) => isVisible(state.window, img),
  );
  return {
    pending: images.some((img) => !img.complete),
    broken: images.some((img) => img.complete && img.naturalWidth === 0),
  };
});

export const noBrokenImages = always(() => {
  const s = imageLoadState.current;
  if (s.broken) return false;
  if (!s.pending) return true;
  const pathname = currentPathname.current;
  return next(
    eventually(() => {
      const curr = imageLoadState.current;
      if (curr.broken) return false;
      return currentPathname.current !== pathname || !curr.pending;
    }).within(5, "seconds"),
  );
});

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
  if (typeof action === "object" && "Custom" in action) {
    return action.Custom.name === "navigateToPath";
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

const analyzeButtonVisible = extract((state) =>
  Array.from(state.document.querySelectorAll("button")).some(
    (button) =>
      isVisible(state.window, button) &&
      (button.textContent ?? "").trim() === "Analyze",
  ),
);

const homeHasTable = extract((state) =>
  Array.from(state.document.querySelectorAll("table")).some((table) =>
    isVisible(state.window, table),
  ),
);

export const homeShowsSearchWithoutTable = onRoute(
  "/",
  () =>
    tickerInputVisible.current &&
    analyzeButtonVisible.current &&
    !homeHasTable.current,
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

const SCREEN_INDEX_IDS = ["sp500", "sp400", "sp600", "sp1500"] as const;

const screenFilterState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const loc = readLocation(win);
  const params = new URLSearchParams(loc?.search ?? "");

  const waitStatus = doc.querySelector('[data-testid="screen-wait-status"]');
  const isWaiting = waitStatus !== null && isVisible(win, waitStatus);
  const rowCount = Array.from(
    doc.querySelectorAll('[data-testid="screen-oe-yield"]'),
  ).filter((el) => isVisible(win, el)).length;

  const toggle = doc.querySelector('[data-testid="screen-index-toggle"]');
  let activeIndex: string | null = null;
  if (toggle && isVisible(win, toggle)) {
    for (const idx of SCREEN_INDEX_IDS) {
      const btn = toggle.querySelector(`[data-testid="screen-index-${idx}"]`);
      if (btn && btn.getAttribute("aria-pressed") === "true") {
        activeIndex = idx;
        break;
      }
    }
  }

  const hasIndexHeader = Array.from(doc.querySelectorAll("table thead th")).some(
    (th) => isVisible(win, th) && (th.textContent ?? "").trim() === "Index",
  );
  const debtBtn = doc.querySelector('[data-testid="screen-debt-toggle"]');
  const hasDebtToggle = debtBtn !== null && isVisible(win, debtBtn);
  const debtPressed = debtBtn?.getAttribute("aria-pressed") === "true";

  const sectorParam = params.get("sector") ?? "";
  const sicParam = params.get("sic") ?? "";

  return {
    isWaiting,
    activeIndex,
    searchIndex: params.get("index"),
    hasIndexHeader,
    hasSicFilter: doc.querySelector('[data-testid="screen-sic-filter"]') !== null,
    subFilterKey: `${sectorParam}|${sicParam}`,
    hasDebtToggle,
    debtPressed,
    debtParam: params.get("debt") === "none",
    rowCount,
  };
});

export const screenIndexTabsSyncQueryAndColumn = onRoute("/screen", () => {
  const s = screenFilterState.current;
  if (s.isWaiting || s.activeIndex === null) return true;
  const indexQueryOk =
    s.activeIndex === "sp500" && !s.hasSicFilter
      ? s.searchIndex === null || s.searchIndex === "sp500"
      : s.searchIndex === s.activeIndex;
  const indexColumnOk = s.hasIndexHeader === (s.activeIndex === "sp1500");
  return indexQueryOk && indexColumnOk;
});

export const screenDebtToggleNeverIncreasesRows = always(() => {
  if (currentPathname.current !== "/screen") return true;
  const prev = screenFilterState.current;
  if (prev.isWaiting || !prev.hasDebtToggle || prev.activeIndex === null) {
    return true;
  }
  return next(() => {
    if (currentPathname.current !== "/screen") return true;
    const curr = screenFilterState.current;
    if (curr.isWaiting || !curr.hasDebtToggle || curr.activeIndex === null) {
      return true;
    }
    if (
      curr.activeIndex !== prev.activeIndex ||
      curr.subFilterKey !== prev.subFilterKey
    ) {
      return true;
    }
    if (!prev.debtPressed && curr.debtPressed) {
      return curr.debtParam && curr.rowCount <= prev.rowCount;
    }
    if (prev.debtPressed && !curr.debtPressed) {
      return !curr.debtParam && curr.rowCount >= prev.rowCount;
    }
    return true;
  });
});

type SectorTopPair = {
  href: string;
  ticker: string;
};

const TICKER_HREF_RE = /^\/[A-Z0-9.-]+$/;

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
  const visibleTickerLinks = Array.from(
    doc.querySelectorAll('[data-testid="sector-top-ticker-link"]'),
  ).filter((el) => isVisible(win, el));
  const tickerLinkCount = visibleTickerLinks.length;
  const allTickerHrefsValid = visibleTickerLinks.every((el) => {
    const href = el.getAttribute("href");
    return href !== null && TICKER_HREF_RE.test(href);
  });
  return {
    isLoading,
    groupCount,
    pairs,
    tickerLinkCount,
    allTickerHrefsValid,
  };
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
  return (
    !s.isLoading &&
    s.groupCount === 11 &&
    s.pairs.length === 11 &&
    s.tickerLinkCount === 11 &&
    s.allTickerHrefsValid
  );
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

const clickedSectorWidenPathname = extract((state) => {
  const action = state.lastAction;
  if (!action || typeof action !== "object" || !("Click" in action)) {
    return null;
  }
  const fp = action.Click.fingerprint;
  if (
    fp.tag.toLowerCase() !== "a" ||
    fp.testId !== "sector-widen-link" ||
    !fp.href
  ) {
    return null;
  }
  const sameOrigin = resolveSameOriginPath(fp.href, state.window);
  return sameOrigin ? hrefPathname(sameOrigin) : null;
});

const tickerSectorWidenState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const sectorTable = doc.querySelector('[data-testid="sector-table"]');
  if (!sectorTable || !isVisible(win, sectorTable)) {
    return {
      hasSubIndustryOpen: false,
      hasValidWidenLink: false,
    };
  }
  const level = sectorTable.getAttribute("data-level");
  const toggle = sectorTable.querySelector('[data-testid="section-toggle"]');
  const isOpen =
    toggle !== null && toggle.getAttribute("aria-expanded") === "true";
  if (level !== "sub_industry" || !isOpen) {
    return {
      hasSubIndustryOpen: false,
      hasValidWidenLink: false,
    };
  }
  const widenLink = sectorTable.querySelector('[data-testid="sector-widen-link"]');
  const sameOrigin =
    widenLink && isVisible(win, widenLink)
      ? resolveSameOriginPath(widenLink.getAttribute("href"), win)
      : null;
  const widenPathname = sameOrigin ? hrefPathname(sameOrigin) : null;
  return {
    hasSubIndustryOpen: true,
    hasValidWidenLink:
      widenPathname !== null && widenPathname.startsWith("/sector/"),
  };
});

export const tickerSectorWidenLinkNavigatesToSector = always(() => {
  const onReadyTicker =
    tickerSegment.current !== null &&
    !isTickerLoading.current &&
    hasMetricTable.current;
  if (onReadyTicker) {
    const s = tickerSectorWidenState.current;
    if (s.hasSubIndustryOpen && !s.hasValidWidenLink) {
      return false;
    }
  }
  const target = clickedSectorWidenPathname.current;
  if (!target) return true;
  if (!target.startsWith("/sector/")) return false;
  return now(() => currentPathname.current === target).or(
    next(
      eventually(
        () => currentPathname.current === target || navInterrupted.current,
      ).within(5, "seconds"),
    ),
  );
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

const sectorDebtFilterState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const loc = readLocation(win);
  const pathname = loc?.pathname ?? null;
  const debtParam =
    new URLSearchParams(loc?.search ?? "").get("debt") === "none";

  const loading = doc.querySelector('[data-testid="sector-table-loading"]');
  const isLoading = loading !== null && isVisible(win, loading);

  const hasSectorTable = Array.from(
    doc.querySelectorAll('[data-testid="sector-table"]'),
  ).some((el) => isVisible(win, el));

  const hasDebtToggle = Array.from(
    doc.querySelectorAll('[data-testid="sector-debt-toggle"]'),
  ).some((el) => isVisible(win, el));
  const hasDebtToggleInDom =
    doc.querySelector('[data-testid="sector-debt-toggle"]') !== null;

  const hasDebtCaveat = Array.from(
    doc.querySelectorAll('[data-testid="sector-debt-caveat"]'),
  ).some((el) => isVisible(win, el));

  const debtCells = Array.from(
    doc.querySelectorAll('[data-testid="sector-de"]'),
  ).filter((el) => isVisible(win, el));
  const debtCellCount = debtCells.length;
  const allDebtFree =
    debtCellCount > 0 &&
    debtCells.every((el) => (el.textContent ?? "").trim() === "0 (no debt)");

  return {
    isInfoTechDebtNone:
      pathname === "/sector/information-technology" && debtParam,
    isFinancials: pathname === "/sector/financials",
    isLoading,
    hasSectorTable,
    hasDebtToggle,
    hasDebtToggleInDom,
    hasDebtCaveat,
    debtCellCount,
    allDebtFree,
  };
});

export const sectorInfoTechDebtNoneShowsDebtFreeRows = always(() => {
  if (!sectorDebtFilterState.current.isInfoTechDebtNone) return true;
  const ready = () => {
    const s = sectorDebtFilterState.current;
    return (
      !s.isLoading &&
      s.hasDebtToggle &&
      s.hasDebtCaveat &&
      s.debtCellCount > 0 &&
      s.allDebtFree
    );
  };
  return now(ready).or(
    next(
      eventually(
        () => !sectorDebtFilterState.current.isInfoTechDebtNone || ready(),
      ).within(5, "seconds"),
    ),
  );
});

export const sectorFinancialsOmitsDebtToggle = always(() => {
  const s = sectorDebtFilterState.current;
  if (!s.isFinancials) return true;
  if (s.hasDebtToggleInDom) return false;
  const ready = () => {
    const curr = sectorDebtFilterState.current;
    return !curr.isLoading && curr.hasSectorTable && !curr.hasDebtToggleInDom;
  };
  return now(ready).or(
    next(
      eventually(
        () => !sectorDebtFilterState.current.isFinancials || ready(),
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

function linkClicksByTestId(testId: string) {
  return clicks.filter((action) => {
    if (
      typeof action !== "object" ||
      action === null ||
      !("Click" in action)
    ) {
      return false;
    }
    const fp = action.Click.fingerprint;
    return fp.tag.toLowerCase() === "a" && fp.testId === testId;
  });
}

const sectorGroupClicks = linkClicksByTestId("sector-top-group-link");
const sectorTickerClicks = linkClicksByTestId("sector-top-ticker-link");
const sectorWidenClicks = linkClicksByTestId("sector-widen-link");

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

const isTickerLoading = extract((state) =>
  Array.from(
    state.document.querySelectorAll(
      'table[aria-busy="true"], [data-testid="analyze-wait-status"], progress.lm-spinner',
    ),
  ).some((el) => isVisible(state.window, el)),
);

const isAnyRouteWaiting = () =>
  screenState.current.isWaiting ||
  sectorsPageState.current.isLoading ||
  sectorDetailState.current.isLoading ||
  isTickerLoading.current;

const waitWhileLoading = actions(() =>
  isAnyRouteWaiting() ? [waitForSuspense()] : [],
);

const screenFilterClicks = clicks.filter((action) => {
  if (
    typeof action !== "object" ||
    action === null ||
    !("Click" in action)
  ) {
    return false;
  }
  const fp = action.Click.fingerprint;
  if (fp.tag.toLowerCase() !== "button" || !fp.testId) return false;
  return (
    fp.testId === "screen-index-sp500" ||
    fp.testId === "screen-index-sp400" ||
    fp.testId === "screen-index-sp600" ||
    fp.testId === "screen-index-sp1500" ||
    fp.testId === "screen-debt-toggle"
  );
});

const tickerRouteClicks = clicks.filter((action) => {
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
  if (
    !pathname ||
    RESERVED_PATHS.has(pathname) ||
    pathname.startsWith("/sector/")
  ) {
    return false;
  }
  const trimmed = pathname.replace(/^\/+/, "");
  return !trimmed.includes("/") && normalizeTickerSegment(trimmed) !== null;
});

const clickPeerSort = registerCustomAction(
  "clickPeerSort",
  async (doc, win, label: string) => {
    const peers = doc.querySelector('[data-testid="peers-section"]');
    if (!peers) return;
    const btn = Array.from(
      peers.querySelectorAll("table thead th button"),
    ).find((el) => (el.textContent ?? "").trim() === label) as
      | HTMLButtonElement
      | undefined;
    if (!btn) return;
    btn.scrollIntoView({ block: "center", inline: "center" });
    btn.click();
    await new Promise<void>((resolve) => win.setTimeout(resolve, 0));
  },
);

const tickerControlClicks = clicks.filter((action) => {
  if (
    typeof action !== "object" ||
    action === null ||
    !("Click" in action)
  ) {
    return false;
  }
  const fp = action.Click.fingerprint;
  if (fp.tag.toLowerCase() !== "button") return false;
  return (
    fp.testId === "sections-expand-all" ||
    fp.testId === "sections-collapse-all" ||
    fp.testId === "section-toggle"
  );
});

const peerSortActions = actions(() => {
  if (tickerSegment.current === null || isTickerLoading.current) return [];
  const sortKey = tickerInteractiveState.current.peerSortKey;
  if (sortKey === null) return [];
  return sortKey === "oe_yield"
    ? [clickPeerSort("NI margin")]
    : [clickPeerSort("OE yield")];
});

const navigateToPath = registerCustomAction(
  "navigateToPath",
  async (_doc, win, path: string) => {
    win.location.assign(path);
  },
);

const sectorInfoTechDebtNoneActions = actions(() => [
  navigateToPath("/sector/information-technology?debt=none"),
]).when(
  () =>
    !isAnyRouteWaiting() &&
    tickerSegment.current === null &&
    currentPath.current !== "/sector/information-technology?debt=none",
);

const sectorFinancialsActions = actions(() => [
  navigateToPath("/sector/financials"),
]).when(
  () =>
    !isAnyRouteWaiting() &&
    tickerSegment.current === null &&
    currentPathname.current !== "/sector/financials",
);

const tickerAaplActions = actions(() => [navigateToPath("/AAPL")]).when(
  () => !isAnyRouteWaiting() && tickerSegment.current === null,
);

const tickerUnknownActions = actions(() => [navigateToPath("/ZZZZQ")]).when(
  () => !isAnyRouteWaiting() && tickerSegment.current === null,
);

const narrowViewportAction = actions(() => [
  { SetViewport: { width: 390, height: 844 } },
]);

export const coverageActions = weighted([
  [6, defaultActions.when(() => !isAnyRouteWaiting())],
  [12, waitWhileLoading],
  [18, backtestRouteClicks],
  [14, sectorsRouteClicks],
  [8, screenRouteClicks],
  [8, screenFilterClicks.when(() => currentPathname.current === "/screen")],
  [
    6,
    tickerRouteClicks.when(
      () => currentPathname.current === "/screen" && !screenState.current.isWaiting,
    ),
  ],
  [
    30,
    tickerControlClicks.when(
      () =>
        tickerSegment.current !== null &&
        !isTickerLoading.current &&
        hasMetricTable.current,
    ),
  ],
  [16, peerSortActions],
  [4, docsAndLogoClicks],
  [4, sectorGroupClicks],
  [
    4,
    sectorTickerClicks.when(
      () =>
        currentPathname.current === "/sectors" &&
        !sectorsPageState.current.isLoading,
    ),
  ],
  [
    30,
    sectorWidenClicks.when(
      () =>
        tickerSegment.current !== null &&
        !isTickerLoading.current &&
        hasMetricTable.current,
    ),
  ],
  [8, tickerAaplActions],
  [8, tickerUnknownActions],
  [10, sectorInfoTechDebtNoneActions],
  [10, sectorFinancialsActions],
  [10, backtestYearActions],
  [2, narrowViewportAction],
  [1, scroll.when(() => currentPathname.current === "/")],
]);

const EXPECTED_NEWSLETTER_ERROR_MESSAGES = new Set([
  "Enter a valid email address.",
  "Could not save your email right now. Try again later.",
]);

function isExpectedNewsletterErrorAlert(el: Element, text: string): boolean {
  const testId = el.getAttribute("data-testid") ?? "";
  return (
    /^newsletter-error-(?:footer|ticker)$/.test(testId) &&
    EXPECTED_NEWSLETTER_ERROR_MESSAGES.has(text)
  );
}

function readVisibleAlerts(doc: Document, win: Window): string[] {
  return Array.from(doc.querySelectorAll('p[role="alert"]'))
    .filter((alert) => isVisible(win, alert))
    .map((alert) => ({
      el: alert,
      text: (alert.textContent ?? "").trim(),
    }))
    .filter(
      ({ el, text }) =>
        text.length > 0 && !isExpectedNewsletterErrorAlert(el, text),
    )
    .map(({ text }) => text);
}

function isAgedStaleSnapshotAlert(text: string): boolean {
  return /^Stale snapshot\.?$/.test(text.trim());
}

function isExpectedTickerErrorAlert(text: string): boolean {
  return /find that ticker|check the symbol|invalid ticker|annual 10-k data is not available/i.test(
    text,
  );
}

function rawTickerSegment(win: Window | null | undefined): string | null {
  const pathname = readLocation(win)?.pathname ?? null;
  if (
    !pathname ||
    RESERVED_PATHS.has(pathname) ||
    pathname.startsWith("/sector/")
  ) {
    return null;
  }
  const trimmed = pathname.replace(/^\/+/, "");
  if (!trimmed || trimmed.includes("/")) return null;
  return trimmed;
}

const hasErrorAlert = extract(
  (state) => readVisibleAlerts(state.document, state.window).length > 0,
);

const hasUnexpectedAlert = extract((state) => {
  const alerts = readVisibleAlerts(state.document, state.window);
  if (alerts.length === 0) return false;
  const pathname = readLocation(state.window)?.pathname ?? null;
  if (pathname === "/screen") {
    return alerts.some((text) => !isAgedStaleSnapshotAlert(text));
  }
  const rawSeg = rawTickerSegment(state.window);
  if (rawSeg !== null) {
    if (normalizeTickerSegment(rawSeg) === null) return false;
    return alerts.some((text) => !isExpectedTickerErrorAlert(text));
  }
  return true;
});

export const noUnexpectedAlert = always(() => !hasUnexpectedAlert.current);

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
  const trimmed = rawTickerSegment(state.window);
  if (!trimmed) return null;
  try {
    return decodeURIComponent(trimmed);
  } catch {
    return trimmed;
  }
});

const isInvalidTickerSegment = extract((state) => {
  const trimmed = rawTickerSegment(state.window);
  return trimmed !== null && normalizeTickerSegment(trimmed) === null;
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

const hasUnknownTickerAlert = extract((state) =>
  readVisibleAlerts(state.document, state.window).some((text) =>
    /find that ticker|check the symbol/i.test(text),
  ),
);

export const unknownTickerShowsAlertNotTable = onRoute(
  "/ZZZZQ",
  () =>
    !isTickerLoading.current &&
    hasUnknownTickerAlert.current &&
    !hasMetricTable.current,
);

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

const LOCKED_METRIC_COUNT = 40;

function parseLeadingPercent(text: string): number | null {
  const match = text.trim().match(/^(-?\d+(?:\.\d+)?)%/);
  if (!match) return null;
  const parsed = Number.parseFloat(match[1]);
  return Number.isFinite(parsed) ? parsed : null;
}

function isDescendingWithNullsLast(values: Array<number | null>): boolean {
  let seenNull = false;
  let prev: number | null = null;
  for (const value of values) {
    if (value === null) {
      seenNull = true;
      continue;
    }
    if (seenNull) return false;
    if (prev !== null && value > prev) return false;
    prev = value;
  }
  return true;
}

const clickedButtonTestId = extract((state) => {
  const action = state.lastAction;
  if (!action || typeof action !== "object" || !("Click" in action)) {
    return null;
  }
  const fp = action.Click.fingerprint;
  return fp.tag.toLowerCase() === "button" ? fp.testId : null;
});

const tickerInteractiveState = extract((state) => {
  const doc = state.document;
  const win = state.window;
  const loc = readLocation(win);
  const openParam = new URLSearchParams(loc?.search ?? "").get("open");

  const metricTable = Array.from(doc.querySelectorAll("table")).find((table) => {
    if (!isVisible(win, table)) return false;
    const firstHeader = table.querySelector("thead th");
    return (firstHeader?.textContent ?? "").trim() === "Metric";
  });

  const metricRowCount = metricTable
    ? Array.from(metricTable.querySelectorAll("tbody tr")).filter(
        (row) => isVisible(win, row) && row.querySelector("td") !== null,
      ).length
    : 0;

  const toggles = Array.from(
    doc.querySelectorAll('[data-testid="section-toggle"]'),
  ).filter((el) => isVisible(win, el));
  const allExpanded =
    toggles.length > 0 &&
    toggles.every((el) => el.getAttribute("aria-expanded") === "true");
  const allCollapsed =
    toggles.length > 0 &&
    toggles.every((el) => el.getAttribute("aria-expanded") === "false");

  const peersSection = doc.querySelector('[data-testid="peers-section"]');
  let peerSortKey: "oe_yield" | "ni_margin" | null = null;
  const peerOeYields: Array<number | null> = [];
  const peerNiMargins: Array<number | null> = [];

  if (peersSection && isVisible(win, peersSection)) {
    const activeSortHeader = peersSection.querySelector(
      'table thead th[aria-sort="descending"]',
    );
    const sortLabel = (activeSortHeader?.textContent ?? "").trim();
    if (sortLabel === "OE yield") peerSortKey = "oe_yield";
    else if (sortLabel === "NI margin") peerSortKey = "ni_margin";

    const peerRows = Array.from(
      peersSection.querySelectorAll('tbody tr[data-testid="peer-row"]'),
    ).filter((row) => isVisible(win, row));
    for (const row of peerRows) {
      const cells = row.querySelectorAll("td");
      const oeEl = row.querySelector('[data-testid="peer-oe-yield"]');
      const oeText = oeEl ? (oeEl.textContent ?? "") : (cells[3]?.textContent ?? "");
      const niText = cells[5]?.textContent ?? "";
      peerOeYields.push(parseLeadingPercent(oeText));
      peerNiMargins.push(parseLeadingPercent(niText));
    }
  }

  return {
    hasMetricTable: metricTable !== undefined,
    metricRowCount,
    openParam,
    allExpanded,
    allCollapsed,
    peerSortKey,
    peerOeYields,
    peerNiMargins,
  };
});

export const tickerExpandAllShows40MetricsAndSyncsQuery = always(() => {
  const seg = tickerSegment.current;
  if (seg === null || isTickerLoading.current) return true;
  if (clickedButtonTestId.current !== "sections-expand-all") return true;
  const expanded = () => {
    const s = tickerInteractiveState.current;
    return (
      s.hasMetricTable &&
      s.metricRowCount === LOCKED_METRIC_COUNT &&
      s.openParam !== null &&
      s.openParam.length > 0 &&
      s.allExpanded
    );
  };
  return now(expanded).or(
    next(
      eventually(
        () =>
          tickerSegment.current !== seg ||
          isTickerLoading.current ||
          navInterrupted.current ||
          expanded(),
      ).within(5, "seconds"),
    ),
  );
});

export const tickerCollapseAllClearsQuery = always(() => {
  const seg = tickerSegment.current;
  if (seg === null || isTickerLoading.current) return true;
  if (clickedButtonTestId.current !== "sections-collapse-all") return true;
  const collapsed = () => {
    const s = tickerInteractiveState.current;
    return (
      s.hasMetricTable &&
      s.metricRowCount === 0 &&
      s.openParam === null &&
      s.allCollapsed
    );
  };
  return now(collapsed).or(
    next(
      eventually(
        () =>
          tickerSegment.current !== seg ||
          isTickerLoading.current ||
          navInterrupted.current ||
          collapsed(),
      ).within(5, "seconds"),
    ),
  );
});

export const tickerPeerRowsSortedMonotonically = always(() => {
  if (tickerSegment.current === null || isTickerLoading.current) return true;
  const s = tickerInteractiveState.current;
  if (s.peerSortKey === null) return true;
  const values =
    s.peerSortKey === "oe_yield" ? s.peerOeYields : s.peerNiMargins;
  if (values.length <= 1) return true;
  return isDescendingWithNullsLast(values);
});
