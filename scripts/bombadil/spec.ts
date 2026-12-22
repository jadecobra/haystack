import { always, eventually, next, now } from "@antithesishq/bombadil";
import { extract } from "@antithesishq/bombadil/browser";
export * from "@antithesishq/bombadil/browser/defaults";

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

const clickedNavTarget = extract((state) => {
  const action = state.lastAction;
  if (!action || typeof action !== "object" || !("Click" in action)) {
    return null;
  }
  const fp = action.Click.fingerprint;
  if (fp.tag.toLowerCase() !== "a" || !fp.href) {
    return null;
  }
  const loc = readLocation(state.window);
  if (!loc) return null;
  let resolved: URL;
  try {
    resolved = new URL(fp.href, loc.origin);
  } catch {
    return null;
  }
  if (resolved.origin !== loc.origin) {
    return null;
  }
  if (resolved.hash && resolved.pathname === loc.pathname) {
    return null;
  }
  return resolved.pathname + resolved.search;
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

const homeHasTickerInput = extract(
  (state) =>
    state.document.querySelector(
      'input[placeholder="enter stock ticker e.g. AAPL"]',
    ) !== null,
);

const homeHasTable = extract((state) =>
  Array.from(state.document.querySelectorAll("table")).some((table) =>
    isVisible(state.window, table),
  ),
);

export const homeShowsSearchWithoutTable = always(() => {
  if (currentPathname.current !== "/") return true;
  return now(() => homeHasTickerInput.current && !homeHasTable.current).or(
    next(
      eventually(
        () =>
          currentPathname.current !== "/" ||
          (homeHasTickerInput.current && !homeHasTable.current),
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

export const backtestPageHasChartAndCaveats = always(() => {
  if (currentPathname.current !== "/backtest") return true;
  return now(() => backtestHasChartAndCaveats.current).or(
    next(
      eventually(
        () =>
          currentPathname.current !== "/backtest" ||
          backtestHasChartAndCaveats.current,
      ).within(5, "seconds"),
    ),
  );
});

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
  let decoded = trimmed;
  try {
    decoded = decodeURIComponent(trimmed);
  } catch {
    return true;
  }
  const normalized = decoded.toUpperCase().trim();
  return (
    !normalized ||
    normalized.length > 8 ||
    !/^[A-Z0-9]+$/.test(normalized.replace(/\./g, ""))
  );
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
  if (!isInvalidTickerSegment.current || isTickerLoading.current) return true;
  return now(() => !hasMetricTable.current).or(
    next(
      eventually(
        () =>
          currentPathname.current !== pathname ||
          isTickerLoading.current ||
          !hasMetricTable.current,
      ).within(5, "seconds"),
    ),
  );
});

export const proofFailure = always(() => false);
