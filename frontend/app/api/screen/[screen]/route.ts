import { NextRequest, NextResponse } from "next/server";
import { isScreenSlug, loadScreenPayload } from "../../../utils/screen-snapshot";

export async function GET(
  _request: NextRequest,
  context: { params: Promise<{ screen: string }> },
) {
  const { screen } = await context.params;
  if (!isScreenSlug(screen)) {
    return NextResponse.json({ error: "unknown screen" }, { status: 404 });
  }
  const payload = await loadScreenPayload(screen);
  if (payload !== null) {
    return NextResponse.json(payload);
  }
  return NextResponse.json(
    { error: "screen snapshot missing", stale: true, rows: [] },
    { status: 503 },
  );
}
