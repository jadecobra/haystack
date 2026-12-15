export const OPEN_GROUPS_PARAM = "open";

/** Groups open on the analyze table, read from `?open=` (#314). */
export function parseOpenGroups(
  raw: string | null | undefined,
  ids: readonly string[],
): Set<string> {
  if (raw == null) return new Set(ids.slice(0, 1));
  const wanted = new Set(raw.split(",").map((part) => part.trim()));
  return new Set(ids.filter((id) => wanted.has(id)));
}

/** The `?open=` value for `open`, or null when it equals the default. */
export function openGroupsQuery(
  open: ReadonlySet<string>,
  ids: readonly string[],
): string | null {
  const listed = ids.filter((id) => open.has(id));
  const isDefault = listed.length === 1 && listed[0] === ids[0];
  return isDefault ? null : listed.join(",");
}
