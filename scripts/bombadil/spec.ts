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

const hasAllDashTable = extract((state) => {
  const tables = Array.from(state.document.querySelectorAll("table"));
  return tables.some((table) => {
    if (table.getAttribute("aria-busy") === "true") return false;
    const cells = Array.from(table.querySelectorAll("td"));
    if (cells.length === 0) return false;
    return cells.every((cell) => (cell.textContent ?? "").trim() === "—");
  });
});

export const noAllDashTable = always(() => !hasAllDashTable.current);

const clickedNavTarget = extract((state) => {
  const action = state.lastAction;
  if (!action || typeof action !== "object" || !("Click" in action)) {
    return null;
  }
  const fp = action.Click.fingerprint;
  if (fp.tag.toLowerCase() !== "a" || !fp.href) {
    return null;
  }
  const origin = state.window.location.origin;
  const resolved = new URL(fp.href, origin);
  if (resolved.origin !== origin) {
    return null;
  }
  if (resolved.hash && resolved.pathname === state.window.location.pathname) {
    return null;
  }
  return resolved.pathname + resolved.search;
});

const currentPath = extract(
  (state) => state.window.location.pathname + state.window.location.search,
);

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

const currentPathname = extract((state) => state.window.location.pathname);

const homeHasTickerInput = extract(
  (state) =>
    state.document.querySelector(
      'input[placeholder="enter stock ticker e.g. AAPL"]',
    ) !== null,
);

const homeHasTable = extract(
  (state) => state.document.querySelector("table") !== null,
);

export const homeShowsSearchWithoutTable = always(() =>
  currentPathname.current === "/"
    ? homeHasTickerInput.current &&
      (!homeHasTable.current || isTickerLoading.current)
    : true,
);

const backtestHasChartAndCaveats = extract(
  (state) =>
    state.document.querySelector('[data-testid="backtest-chart"]') !== null &&
    state.document.querySelector('[data-testid="backtest-caveats"]') !== null,
);

export const backtestPageHasChartAndCaveats = always(() =>
  currentPathname.current === "/backtest"
    ? backtestHasChartAndCaveats.current
    : true,
);

const isTickerLoading = extract(
  (state) =>
    state.document.querySelector(
      'table[aria-busy="true"], [data-testid="analyze-wait-status"], progress.lm-spinner',
    ) !== null,
);

const hasErrorAlert = extract((state) => {
  const alert = state.document.querySelector('p[role="alert"]');
  return Boolean(alert && (alert.textContent ?? "").trim().length > 0);
});

const hasMetricTable = extract((state) => {
  const expandAll = state.document.querySelector(
    '[data-testid="sections-expand-all"]',
  );
  const rows = state.document.querySelectorAll("table tbody tr");
  return expandAll !== null && rows.length > 0;
});

const tickerSegment = extract((state) => {
  const pathname = state.window.location.pathname;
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
  const pathname = state.window.location.pathname;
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
  if (
    seg === null ||
    isTickerLoading.current ||
    hasMetricTable.current ||
    hasErrorAlert.current
  ) {
    return true;
  }
  return eventually(
    () =>
      tickerSegment.current !== seg ||
      isTickerLoading.current ||
      hasMetricTable.current ||
      hasErrorAlert.current,
  ).within(5, "seconds");
});

export const invalidTickerShowsErrorNotTable = always(() =>
  isInvalidTickerSegment.current && !isTickerLoading.current
    ? !hasMetricTable.current
    : true,
);
