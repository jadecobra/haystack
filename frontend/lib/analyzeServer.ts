import {
  ANALYZE_TIMEOUT_MESSAGE,
  analyzeErrorMessage,
  parseAnalyzeBody,
} from '../app/utils/analyze-error.ts';
import { parseAnalysis, type Analysis } from './analysis.ts';
import type { AnalyzeView } from './analyzeFlow.ts';
import {
  fetchAnalyzeWithRetry,
  resolveRequestId,
  type AnalyzeProxyOptions,
} from './analyzeProxy.ts';
import { backendOrigin } from './backendOrigin.ts';

export async function fetchInitialAnalyze(
  symbol: string,
  options: AnalyzeProxyOptions = {},
): Promise<AnalyzeView<Analysis>> {
  const url = `${backendOrigin()}/analyze/${encodeURIComponent(symbol)}`;
  const requestId = resolveRequestId(options.requestId);
  const result = await fetchAnalyzeWithRetry(url, { ...options, requestId });

  if (result.kind === 'timeout' || result.kind === 'unreachable') {
    return { kind: 'error', message: ANALYZE_TIMEOUT_MESSAGE };
  }

  const parsedBody = parseAnalyzeBody(result.body);
  if (!parsedBody.ok) {
    return { kind: 'error', message: ANALYZE_TIMEOUT_MESSAGE };
  }

  const raw = parsedBody.raw;
  if (result.status < 200 || result.status >= 300) {
    return { kind: 'error', message: analyzeErrorMessage({ raw, ticker: symbol }) };
  }

  const parsed = parseAnalysis(raw);
  if (!parsed || !parsed.rows.length || !parsed.years.length) {
    return { kind: 'error', message: 'Backend returned no metric table' };
  }

  const displayTicker = parsed.ticker.toUpperCase().trim() || symbol;
  return {
    kind: 'ready',
    data: { ...parsed, ticker: displayTicker },
  };
}
