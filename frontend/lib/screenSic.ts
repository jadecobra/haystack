/** Parse `?sic=` as a 1–4 digit code. Anything else is not a filter. */
export function parseSicQuery(value: string | null): number | null {
  if (!value || !/^\d{1,4}$/.test(value)) return null;
  return Number(value);
}
