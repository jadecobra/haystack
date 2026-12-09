/** FastAPI origin for server-side fetches. HAYSTACK_BACKEND_ORIGIN is the legacy name. */
export function backendOrigin(): string {
  return (
    process.env.BACKEND_ORIGIN ||
    process.env.HAYSTACK_BACKEND_ORIGIN ||
    "http://127.0.0.1:8000"
  );
}
