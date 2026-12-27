// An abort does not stop the backend load, so a retry only adds load (#402).
export const UPSTREAM_TIMEOUT_MS = 40_000;
export const MAX_UPSTREAM_ATTEMPTS = 1;

export type AnalyzeProxyResult =
  | { kind: "upstream"; status: number; body: string; contentType: string }
  | { kind: "timeout" }
  | { kind: "unreachable"; detail: string };

export interface AnalyzeProxyOptions {
  fetchFn?: typeof fetch;
  timeoutMs?: number;
  maxAttempts?: number;
  requestId?: string;
}

export function resolveRequestId(incoming?: string | null): string {
  const trimmed = (incoming || "").trim();
  return trimmed || crypto.randomUUID();
}

export function buildAnalyzeProxyLog(entry: {
  requestId: string;
  ticker: string;
  status: number;
  totalMs: number;
}): string {
  return JSON.stringify({
    event: "analyze_proxy",
    request_id: entry.requestId,
    ticker: entry.ticker,
    status: entry.status,
    total_ms: Math.round(entry.totalMs * 10) / 10,
  });
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException &&
      (err.name === "AbortError" || err.name === "TimeoutError")) ||
    (err instanceof Error &&
      (err.name === "AbortError" || err.name === "TimeoutError"))
  );
}

export async function fetchAnalyzeWithRetry(
  url: string,
  options: AnalyzeProxyOptions = {},
): Promise<AnalyzeProxyResult> {
  const fetchFn = options.fetchFn ?? fetch;
  const timeoutMs = options.timeoutMs ?? UPSTREAM_TIMEOUT_MS;
  const maxAttempts = Math.max(1, options.maxAttempts ?? MAX_UPSTREAM_ATTEMPTS);

  const headers = options.requestId
    ? { "x-request-id": options.requestId }
    : undefined;

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      const upstream = await fetchFn(url, {
        cache: "no-store",
        headers,
        signal: AbortSignal.timeout(timeoutMs),
      });
      const body = await upstream.text();
      return {
        kind: "upstream",
        status: upstream.status,
        body,
        contentType:
          upstream.headers.get("content-type") || "application/json",
      };
    } catch (err) {
      if (isAbortError(err)) {
        if (attempt < maxAttempts) {
          continue;
        }
        return { kind: "timeout" };
      }
      const message =
        err instanceof Error ? err.message : "backend unreachable";
      return { kind: "unreachable", detail: message };
    }
  }

  return { kind: "timeout" };
}
