import { timingSafeEqual } from "node:crypto";
import { parseSectorSnapshot, type SectorRow } from "./sectorTable.ts";
import {
  WELCOME_EMAIL_FROM,
  pickTopNoDebtRow,
  renderPickEmail,
  type WelcomeEmailContent,
} from "./welcomeEmail.ts";

export const RESEND_BROADCASTS_URL = "https://api.resend.com/broadcasts";
export const WEEKLY_EMAIL_FROM = WELCOME_EMAIL_FROM;
export const WEEKLY_EMAIL_HEADING = "This week on LongMuch";
export const WEEKLY_EMAIL_SUBJECT = "This week on LongMuch: top no-debt OE yield";
export const RESEND_UNSUBSCRIBE_URL = "{{{RESEND_UNSUBSCRIBE_URL}}}";
export const WEEKLY_TIMEOUT_MS = 10_000;

const MAX_BROADCAST_LIST_PAGES = 10;

export type WeeklyBroadcastDeps = {
  env?: Record<string, string | undefined>;
  fetchFn?: typeof fetch;
  loadSnapshot?: () => Promise<unknown>;
  now?: () => Date;
  log?: (message: string) => void;
  logError?: (message: string) => void;
  timeoutMs?: number;
};

function isoWeekUtc(date: Date): string {
  const thursday = new Date(
    Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()),
  );
  const isoDay = thursday.getUTCDay() === 0 ? 7 : thursday.getUTCDay();
  thursday.setUTCDate(thursday.getUTCDate() + 4 - isoDay);
  const weekYear = thursday.getUTCFullYear();
  const yearStart = new Date(Date.UTC(weekYear, 0, 1));
  const weekNumber = Math.ceil(
    ((thursday.getTime() - yearStart.getTime()) / 86_400_000 + 1) / 7,
  );
  return `${weekYear}-W${String(weekNumber).padStart(2, "0")}`;
}

export { isoWeekUtc };

export function isoWeekFridayUtc(date: Date): string {
  const friday = new Date(
    Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()),
  );
  const isoDay = friday.getUTCDay() === 0 ? 7 : friday.getUTCDay();
  friday.setUTCDate(friday.getUTCDate() + 5 - isoDay);
  const year = friday.getUTCFullYear();
  const month = String(friday.getUTCMonth() + 1).padStart(2, "0");
  const day = String(friday.getUTCDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function buildWeeklyBroadcastName(date: Date, isTest: boolean): string {
  const base = `LongMuch weekly ${isoWeekUtc(date)}`;
  return isTest ? `${base}-test-${date.getTime()}` : base;
}

export function buildWeeklyEmail(row: SectorRow): WelcomeEmailContent {
  return renderPickEmail(row, {
    title: WEEKLY_EMAIL_SUBJECT,
    heading: WEEKLY_EMAIL_HEADING,
    leadHtml:
      "Here is this week&#39;s top S&amp;P 500 owner-earnings yield company with no debt.",
    leadText: "This week's top no-debt OE yield:",
    footerHtml: `LongMuch sends one email a week. <a href="${RESEND_UNSUBSCRIBE_URL}" style="color:#52525b;text-decoration:underline;">Unsubscribe</a>`,
    footerText: `LongMuch sends one email a week.\nUnsubscribe: ${RESEND_UNSUBSCRIBE_URL}`,
  });
}

function isAuthorized(authHeader: string, cronSecret: string): boolean {
  if (!cronSecret) {
    return false;
  }
  const actual = Buffer.from(authHeader, "utf8");
  const expected = Buffer.from(`Bearer ${cronSecret}`, "utf8");
  if (actual.byteLength !== expected.byteLength) {
    return false;
  }
  return timingSafeEqual(actual, expected);
}

function requestErrorStatus(signal: AbortSignal): "timeout" | "network" {
  return signal.aborted ? "timeout" : "network";
}

type BroadcastListResult =
  | { ok: true; exists: boolean }
  | { ok: false };

async function checkBroadcastExists(
  broadcastName: string,
  apiKey: string,
  fetchFn: typeof fetch,
  timeoutMs: number,
  logError: (message: string) => void,
): Promise<BroadcastListResult> {
  let cursor: string | null = null;

  for (let page = 0; page < MAX_BROADCAST_LIST_PAGES; page += 1) {
    const query = cursor
      ? `limit=100&after=${encodeURIComponent(cursor)}`
      : "limit=100";
    const signal = AbortSignal.timeout(timeoutMs);

    let response: Response;
    try {
      response = await fetchFn(`${RESEND_BROADCASTS_URL}?${query}`, {
        method: "GET",
        headers: {
          Authorization: `Bearer ${apiKey}`,
        },
        signal,
      });
    } catch {
      logError(`weekly: resend list error status=${requestErrorStatus(signal)}`);
      return { ok: false };
    }

    if (!response.ok) {
      logError(`weekly: resend list error status=${response.status}`);
      return { ok: false };
    }

    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      logError("weekly: resend list error status=invalid_json");
      return { ok: false };
    }

    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      logError("weekly: resend list error status=invalid_payload");
      return { ok: false };
    }

    const record = payload as Record<string, unknown>;
    if (!Array.isArray(record.data)) {
      logError("weekly: resend list error status=invalid_payload");
      return { ok: false };
    }

    for (const item of record.data) {
      if (
        item &&
        typeof item === "object" &&
        !Array.isArray(item) &&
        (item as Record<string, unknown>).name === broadcastName
      ) {
        return { ok: true, exists: true };
      }
    }

    if (record.has_more !== true || record.data.length === 0) {
      return { ok: true, exists: false };
    }

    const lastItem = record.data[record.data.length - 1];
    const lastId =
      lastItem && typeof lastItem === "object" && !Array.isArray(lastItem)
        ? (lastItem as Record<string, unknown>).id
        : null;
    if (typeof lastId !== "string" || !lastId.trim()) {
      return { ok: true, exists: false };
    }
    cursor = lastId.trim();
  }

  return { ok: true, exists: false };
}

type CreateBroadcastResult =
  | { ok: true; id: string }
  | { ok: false };

async function createBroadcast(
  params: {
    name: string;
    segmentId: string;
    email: WelcomeEmailContent;
  },
  apiKey: string,
  fetchFn: typeof fetch,
  timeoutMs: number,
  logError: (message: string) => void,
): Promise<CreateBroadcastResult> {
  const signal = AbortSignal.timeout(timeoutMs);

  let response: Response;
  try {
    response = await fetchFn(RESEND_BROADCASTS_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        name: params.name,
        segment_id: params.segmentId,
        from: WEEKLY_EMAIL_FROM,
        subject: WEEKLY_EMAIL_SUBJECT,
        html: params.email.html,
        text: params.email.text,
      }),
      signal,
    });
  } catch {
    logError(`weekly: resend create error status=${requestErrorStatus(signal)}`);
    return { ok: false };
  }

  if (!response.ok) {
    logError(`weekly: resend create error status=${response.status}`);
    return { ok: false };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    logError("weekly: resend create error status=invalid_json");
    return { ok: false };
  }

  const id =
    payload && typeof payload === "object" && !Array.isArray(payload)
      ? (payload as Record<string, unknown>).id
      : null;
  if (typeof id !== "string" || !id.trim()) {
    logError("weekly: resend create error status=missing_id");
    return { ok: false };
  }

  return { ok: true, id: id.trim() };
}

async function sendBroadcast(
  broadcastId: string,
  apiKey: string,
  fetchFn: typeof fetch,
  timeoutMs: number,
  logError: (message: string) => void,
): Promise<boolean> {
  const signal = AbortSignal.timeout(timeoutMs);

  let response: Response;
  try {
    response = await fetchFn(
      `${RESEND_BROADCASTS_URL}/${encodeURIComponent(broadcastId)}/send`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${apiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({}),
        signal,
      },
    );
  } catch {
    logError(`weekly: resend send error status=${requestErrorStatus(signal)}`);
    return false;
  }

  if (!response.ok) {
    logError(`weekly: resend send error status=${response.status}`);
    return false;
  }

  return true;
}

export async function handleWeeklyBroadcastRequest(
  request: Request,
  deps: WeeklyBroadcastDeps = {},
): Promise<Response> {
  const env = deps.env ?? process.env;
  const cronSecret = env.CRON_SECRET?.trim() ?? "";
  const authHeader = request.headers.get("authorization") ?? "";

  if (!isAuthorized(authHeader, cronSecret)) {
    return Response.json({ error: "Unauthorized" }, { status: 401 });
  }

  const rawSegment = new URL(request.url).searchParams.get("segment");
  if (rawSegment !== null && rawSegment !== "" && rawSegment !== "test") {
    return Response.json({ error: "Invalid segment." }, { status: 400 });
  }
  const isTest = rawSegment === "test";

  const log = deps.log ?? console.log;
  const logError = deps.logError ?? console.error;
  const apiKey = env.RESEND_API_KEY?.trim() ?? "";
  const segmentId = (
    isTest ? env.RESEND_TEST_SEGMENT_ID : env.RESEND_SEGMENT_ID
  )?.trim() ?? "";

  if (!apiKey || !segmentId) {
    logError("weekly: missing Resend server config");
    return Response.json(
      { error: "Missing Resend server configuration." },
      { status: 502 },
    );
  }

  let rawSnapshot: unknown = null;
  if (deps.loadSnapshot) {
    try {
      rawSnapshot = await deps.loadSnapshot();
    } catch {
      rawSnapshot = null;
    }
  }

  const snap = parseSectorSnapshot(rawSnapshot);
  const pick = pickTopNoDebtRow(rawSnapshot);
  if (!pick) {
    log("weekly: skipped: no pick");
    return Response.json({ ok: true, skipped: "no pick" }, { status: 200 });
  }

  const currentNow = (deps.now ?? (() => new Date()))();
  const expectedFriday = isoWeekFridayUtc(currentNow);
  const snapshotPriceAsOf = snap?.priceAsOf?.trim() || pick.price_as_of?.trim() || "";
  if (snapshotPriceAsOf !== expectedFriday) {
    log(`weekly: stale snapshot price_as_of=${snapshotPriceAsOf || "unknown"}`);
  }

  const broadcastName = buildWeeklyBroadcastName(currentNow, isTest);
  const fetchFn = deps.fetchFn ?? fetch;
  const timeoutMs = deps.timeoutMs ?? WEEKLY_TIMEOUT_MS;

  const listResult = await checkBroadcastExists(
    broadcastName,
    apiKey,
    fetchFn,
    timeoutMs,
    logError,
  );
  if (!listResult.ok) {
    return Response.json(
      { error: "Failed to list Resend broadcasts." },
      { status: 502 },
    );
  }
  if (listResult.exists) {
    log(`weekly: skipped: already sent name=${broadcastName}`);
    return Response.json(
      { ok: true, skipped: "already sent", name: broadcastName },
      { status: 200 },
    );
  }

  const email = buildWeeklyEmail(pick);
  const createResult = await createBroadcast(
    { name: broadcastName, segmentId, email },
    apiKey,
    fetchFn,
    timeoutMs,
    logError,
  );
  if (!createResult.ok) {
    return Response.json(
      { error: "Failed to create Resend broadcast." },
      { status: 502 },
    );
  }

  const sent = await sendBroadcast(
    createResult.id,
    apiKey,
    fetchFn,
    timeoutMs,
    logError,
  );
  if (!sent) {
    return Response.json(
      { error: "Failed to send Resend broadcast." },
      { status: 502 },
    );
  }

  return Response.json(
    {
      ok: true,
      sent: true,
      id: createResult.id,
      name: broadcastName,
      ticker: pick.ticker,
    },
    { status: 200 },
  );
}
