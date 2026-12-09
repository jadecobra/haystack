export const DEFAULT_BACKEND_ORIGIN = "http://127.0.0.1:8000";

/** FastAPI origin for the Next API proxies. `HAYSTACK_BACKEND_ORIGIN` is the legacy fallback. */
export function backendOrigin(
  env: Readonly<Record<string, string | undefined>> = process.env,
): string {
  return env.BACKEND_ORIGIN || env.HAYSTACK_BACKEND_ORIGIN || DEFAULT_BACKEND_ORIGIN;
}
