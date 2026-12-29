import {
  WELCOME_EMAIL_FROM,
  WELCOME_EMAIL_SUBJECT,
  buildWelcomeEmail,
  pickTopNoDebtRow,
} from "./welcomeEmail.ts";

export const RESEND_CONTACTS_URL = "https://api.resend.com/contacts";
export const RESEND_EMAILS_URL = "https://api.resend.com/emails";
export const HONEYPOT_FIELD = "company";
export const SUBSCRIBE_SUCCESS_MESSAGE = "Thanks. You're on the list.";
export const INVALID_EMAIL_MESSAGE = "Enter a valid email address.";
export const UPSTREAM_ERROR_MESSAGE =
  "Could not save your email right now. Try again later.";
export const SUBSCRIBE_TIMEOUT_MS = 10_000;
export const WELCOME_TIMEOUT_MS = 5_000;
export const WELCOME_SNAPSHOT_TIMEOUT_MS = 2_500;

const EMAIL_RE = /^[^\s@]+@(?:[^\s@.]+\.)+[^\s@.]{2,}$/;
const ALREADY_EXISTS_RE = /already\s+exists/i;

export type SubscribeDeps = {
  env?: Record<string, string | undefined>;
  fetchFn?: typeof fetch;
  logError?: (message: string) => void;
  timeoutMs?: number;
  loadSnapshot?: () => Promise<unknown>;
  welcomeTimeoutMs?: number;
};

export type SubscribeResult =
  | { status: 200; body: { ok: true; message: string } }
  | { status: 400 | 502; body: { error: string } };

export function isValidEmail(raw: string): boolean {
  const email = raw.trim();
  return email.length >= 3 && email.length <= 254 && EMAIL_RE.test(email);
}

function successResult(): SubscribeResult {
  return {
    status: 200,
    body: { ok: true, message: SUBSCRIBE_SUCCESS_MESSAGE },
  };
}

function errorResult(status: 400 | 502, error: string): SubscribeResult {
  return { status, body: { error } };
}

async function isAlreadyExistsResponse(response: Response): Promise<boolean> {
  if (response.status === 409) {
    return true;
  }
  if (response.status !== 400 && response.status !== 422) {
    return false;
  }
  try {
    const raw = await response.text();
    if (!raw) {
      return false;
    }
    try {
      const parsed: unknown = JSON.parse(raw);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        const record = parsed as Record<string, unknown>;
        const message = typeof record.message === "string" ? record.message : "";
        const name = typeof record.name === "string" ? record.name : "";
        if (ALREADY_EXISTS_RE.test(message) || ALREADY_EXISTS_RE.test(name)) {
          return true;
        }
      }
    } catch {
      return ALREADY_EXISTS_RE.test(raw);
    }
    return ALREADY_EXISTS_RE.test(raw);
  } catch {
    return false;
  }
}

function raceWithAbort<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  if (signal.aborted) {
    promise.catch(() => {});
    return Promise.reject(signal.reason ?? new Error("aborted"));
  }
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => {
      reject(signal.reason ?? new Error("aborted"));
    };
    signal.addEventListener("abort", onAbort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener("abort", onAbort);
        resolve(value);
      },
      (error) => {
        signal.removeEventListener("abort", onAbort);
        reject(error);
      },
    );
  });
}

async function sendWelcomeEmail(
  email: string,
  apiKey: string,
  deps: {
    fetchFn: typeof fetch;
    logError: (message: string) => void;
    loadSnapshot?: () => Promise<unknown>;
    welcomeTimeoutMs?: number;
  },
): Promise<void> {
  const signal = AbortSignal.timeout(deps.welcomeTimeoutMs ?? WELCOME_TIMEOUT_MS);

  let rawSnapshot: unknown = null;
  if (deps.loadSnapshot) {
    try {
      rawSnapshot = await raceWithAbort(deps.loadSnapshot(), signal);
    } catch {
      if (signal.aborted) {
        deps.logError("welcome: resend error status=timeout");
        return;
      }
      rawSnapshot = null;
    }
  }

  const pick = pickTopNoDebtRow(rawSnapshot);
  const { html, text } = buildWelcomeEmail(pick);

  try {
    const emailResponse = await raceWithAbort(
      deps.fetchFn(RESEND_EMAILS_URL, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${apiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          from: WELCOME_EMAIL_FROM,
          to: [email],
          subject: WELCOME_EMAIL_SUBJECT,
          html,
          text,
        }),
        signal,
      }),
      signal,
    );
    if (!emailResponse.ok) {
      deps.logError(`welcome: resend error status=${emailResponse.status}`);
    }
  } catch {
    deps.logError(
      signal.aborted
        ? "welcome: resend error status=timeout"
        : "welcome: resend error status=network",
    );
  }
}

export async function processSubscribe(
  body: unknown,
  deps: SubscribeDeps = {},
): Promise<SubscribeResult> {
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return errorResult(400, INVALID_EMAIL_MESSAGE);
  }

  const record = body as Record<string, unknown>;
  const rawHoneypot = record[HONEYPOT_FIELD];
  if (typeof rawHoneypot === "string" && rawHoneypot.trim().length > 0) {
    return successResult();
  }

  const rawEmail = record.email;
  const email = typeof rawEmail === "string" ? rawEmail.trim() : "";
  if (!email || !isValidEmail(email)) {
    return errorResult(400, INVALID_EMAIL_MESSAGE);
  }

  const env = deps.env ?? process.env;
  const apiKey = env.RESEND_API_KEY?.trim() ?? "";
  const segmentId = env.RESEND_SEGMENT_ID?.trim() ?? "";
  const logError = deps.logError ?? console.error;
  if (!apiKey || !segmentId) {
    logError("subscribe: missing Resend server config");
    return errorResult(502, UPSTREAM_ERROR_MESSAGE);
  }

  const fetchFn = deps.fetchFn ?? fetch;
  const timeoutMs = deps.timeoutMs ?? SUBSCRIBE_TIMEOUT_MS;

  let response: Response;
  try {
    response = await fetchFn(RESEND_CONTACTS_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        email,
        unsubscribed: false,
        segments: [{ id: segmentId }],
      }),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    logError("subscribe: resend request failed");
    return errorResult(502, UPSTREAM_ERROR_MESSAGE);
  }

  if (response.ok) {
    await sendWelcomeEmail(email, apiKey, {
      fetchFn,
      logError,
      loadSnapshot: deps.loadSnapshot,
      welcomeTimeoutMs: deps.welcomeTimeoutMs,
    });
    return successResult();
  }

  if (await isAlreadyExistsResponse(response)) {
    return successResult();
  }

  logError(`subscribe: resend error status=${response.status}`);
  return errorResult(502, UPSTREAM_ERROR_MESSAGE);
}

export async function handleSubscribeRequest(
  request: Request,
  deps: SubscribeDeps = {},
): Promise<Response> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json({ error: INVALID_EMAIL_MESSAGE }, { status: 400 });
  }

  const result = await processSubscribe(body, deps);
  return Response.json(result.body, { status: result.status });
}
