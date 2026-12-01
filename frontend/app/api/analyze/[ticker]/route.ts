import { NextRequest, NextResponse } from "next/server";
import {
  buildAnalyzeProxyLog,
  fetchAnalyzeWithRetry,
  resolveRequestId,
} from "@/lib/analyzeProxy";

export const maxDuration = 60;

function backendOrigin(): string {
  return (
    process.env.BACKEND_ORIGIN ||
    process.env.HAYSTACK_BACKEND_ORIGIN ||
    "http://127.0.0.1:8000"
  );
}

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ ticker: string }> },
) {
  const requestId = resolveRequestId(request.headers.get("x-request-id"));
  const startedAt = performance.now();
  const { ticker } = await context.params;
  const symbol = (ticker || "").toUpperCase().trim();
  if (!symbol) {
    console.log(
      buildAnalyzeProxyLog({
        requestId,
        ticker: symbol,
        status: 400,
        totalMs: performance.now() - startedAt,
      }),
    );
    return NextResponse.json(
      { error: "ticker required" },
      { status: 400, headers: { "x-request-id": requestId } },
    );
  }

  const url = `${backendOrigin()}/analyze/${encodeURIComponent(symbol)}`;
  const result = await fetchAnalyzeWithRetry(url, { requestId });

  if (result.kind === "upstream") {
    console.log(
      buildAnalyzeProxyLog({
        requestId,
        ticker: symbol,
        status: result.status,
        totalMs: performance.now() - startedAt,
      }),
    );
    return new NextResponse(result.body, {
      status: result.status,
      headers: {
        "content-type": result.contentType,
        "x-request-id": requestId,
      },
    });
  }

  if (result.kind === "timeout") {
    console.log(
      buildAnalyzeProxyLog({
        requestId,
        ticker: symbol,
        status: 504,
        totalMs: performance.now() - startedAt,
      }),
    );
    return NextResponse.json(
      {
        error: "upstream timeout",
        detail: "This is taking too long. Try again.",
      },
      { status: 504, headers: { "x-request-id": requestId } },
    );
  }

  console.log(
    buildAnalyzeProxyLog({
      requestId,
      ticker: symbol,
      status: 502,
      totalMs: performance.now() - startedAt,
    }),
  );
  return NextResponse.json(
    { error: "backend unreachable", detail: result.detail },
    { status: 502, headers: { "x-request-id": requestId } },
  );
}
