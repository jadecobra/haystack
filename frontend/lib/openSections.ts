export const OPEN_SECTIONS_PARAM = "open";

/** Sections open on the analyze page, read from `?open=` (#314). All start closed. */
export function parseOpenSections(
  raw: string | null | undefined,
  ids: readonly string[],
): Set<string> {
  const wanted = new Set((raw ?? "").split(",").map((part) => part.trim()));
  return new Set(ids.filter((id) => wanted.has(id)));
}

/** The `?open=` value for `open`, or null when nothing is open. */
export function openSectionsQuery(
  open: ReadonlySet<string>,
  ids: readonly string[],
): string | null {
  const listed = ids.filter((id) => open.has(id));
  return listed.length > 0 ? listed.join(",") : null;
}
