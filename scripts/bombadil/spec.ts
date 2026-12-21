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
    const cells = Array.from(table.querySelectorAll("td"));
    if (cells.length === 0) return false;
    return cells.every((cell) => (cell.textContent ?? "").trim() === "—");
  });
});

export const noAllDashTable = always(() =>
  hasAllDashTable.current
    ? eventually(() => !hasAllDashTable.current).within(10, "seconds")
    : true,
);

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
