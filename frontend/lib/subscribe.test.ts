import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  INVALID_EMAIL_MESSAGE,
  RESEND_CONTACTS_URL,
  RESEND_EMAILS_URL,
  SUBSCRIBE_SUCCESS_MESSAGE,
  UPSTREAM_ERROR_MESSAGE,
  handleSubscribeRequest,
} from "./subscribe.ts";
import {
  WELCOME_CADENCE_NOTE,
  WELCOME_DEBT_NOTE,
  WELCOME_EMAIL_FROM,
  WELCOME_EMAIL_SUBJECT,
} from "./welcomeEmail.ts";

const TEST_ENV = {
  RESEND_API_KEY: "re_test_key_placeholder",
  RESEND_SEGMENT_ID: "seg_test_123",
};

const SNAPSHOT_FIXTURE = {
  universe: "sp500",
  count: 3,
  built_at: "2026-12-29T04:19:04+00:00",
  price_as_of: "2026-12-28",
  stale: false,
  rows: [
    {
      ticker: "DEBT",
      name: "Debt Giant Corp",
      oe_yield: 0.25,
      oe_per_share: 25,
      price: 100,
      price_as_of: "2026-12-28",
      debt_state: "positive",
      debt_to_equity: 1.5,
      no_debt: false,
      fy: 2026,
      sector: "Industrials",
    },
    {
      ticker: "FINZ",
      name: "No Debt Bank Corp",
      oe_yield: 0.22,
      oe_per_share: 22,
      price: 100,
      price_as_of: "2026-12-28",
      debt_state: "zero",
      debt_to_equity: 0,
      no_debt: true,
      fy: 2026,
      sector: "Financials",
    },
    {
      ticker: "LULU",
      name: "lululemon athletica inc.",
      oe_yield: 0.11088013333464951,
      oe_per_share: 10.66445122412659,
      price: 96.18,
      price_as_of: "2026-12-28",
      debt_state: "zero",
      debt_to_equity: 0,
      no_debt: true,
      fy: 2026,
      sector: "Consumer Discretionary",
    },
  ],
};

type RecordedCall = {
  url: string;
  method: string;
  auth: string | null;
  contentType: string | null;
  payload: Record<string, unknown>;
};

function recordCall(input: RequestInfo | URL, init?: RequestInit): RecordedCall {
  const headers = new Headers(init?.headers);
  return {
    url: String(input),
    method: init?.method ?? "",
    auth: headers.get("authorization"),
    contentType: headers.get("content-type"),
    payload: JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>,
  };
}

function makeRequest(body: unknown): Request {
  return new Request("http://example.invalid/api/subscribe", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

describe("POST /api/subscribe", () => {
  it("creates a Resend contact and sends one welcome email with the top no-debt row", async () => {
    const calls: RecordedCall[] = [];

    const fetchFn: typeof fetch = async (input, init) => {
      calls.push(recordCall(input, init));
      if (String(input) === RESEND_CONTACTS_URL) {
        return new Response(JSON.stringify({ id: "contact_1" }), { status: 201 });
      }
      return new Response(JSON.stringify({ id: "email_1" }), { status: 200 });
    };

    const response = await handleSubscribeRequest(
      makeRequest({
        email: "  reader@example.com  ",
        company: "",
        source: "ticker",
        ticker: "AAPL",
      }),
      {
        env: TEST_ENV,
        fetchFn,
        loadSnapshot: async () => SNAPSHOT_FIXTURE,
        logError: () => {},
      },
    );

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), {
      ok: true,
      message: SUBSCRIBE_SUCCESS_MESSAGE,
    });
    assert.equal(calls.length, 2);

    assert.equal(calls[0].url, RESEND_CONTACTS_URL);
    assert.equal(calls[0].method, "POST");
    assert.equal(calls[0].auth, `Bearer ${TEST_ENV.RESEND_API_KEY}`);
    assert.equal(calls[0].contentType, "application/json");
    assert.deepEqual(calls[0].payload, {
      email: "reader@example.com",
      unsubscribed: false,
      segments: [{ id: TEST_ENV.RESEND_SEGMENT_ID }],
    });

    assert.equal(calls[1].url, RESEND_EMAILS_URL);
    assert.equal(calls[1].method, "POST");
    assert.equal(calls[1].auth, `Bearer ${TEST_ENV.RESEND_API_KEY}`);
    assert.equal(calls[1].contentType, "application/json");
    assert.equal(calls[1].payload.from, WELCOME_EMAIL_FROM);
    assert.deepEqual(calls[1].payload.to, ["reader@example.com"]);
    assert.equal(calls[1].payload.subject, WELCOME_EMAIL_SUBJECT);

    const html = String(calls[1].payload.html ?? "");
    const text = String(calls[1].payload.text ?? "");
    for (const part of [html, text]) {
      assert.match(part, /LULU/);
      assert.match(part, /11\.09%/);
      assert.match(part, /https:\/\/longmuch\.com\/LULU/);
      assert.doesNotMatch(part, /DEBT/);
      assert.doesNotMatch(part, /FINZ/);
      assert.ok(part.includes(WELCOME_DEBT_NOTE));
      assert.ok(part.includes(WELCOME_CADENCE_NOTE));
    }
  });

  it("returns 400 for missing, malformed, or invalid email without calling Resend", async () => {
    let calls = 0;
    const fetchFn: typeof fetch = async () => {
      calls += 1;
      return new Response("{}", { status: 201 });
    };

    const badBodies: unknown[] = [
      {},
      null,
      ["reader@example.com"],
      { email: "" },
      { email: "not-an-email" },
      { email: "a@b" },
      { email: 123 },
    ];

    for (const body of badBodies) {
      const response = await handleSubscribeRequest(makeRequest(body), {
        env: TEST_ENV,
        fetchFn,
        logError: () => {},
      });
      assert.equal(response.status, 400);
      assert.deepEqual(await response.json(), {
        error: INVALID_EMAIL_MESSAGE,
      });
    }

    const malformed = new Request("http://example.invalid/api/subscribe", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: "{bad json",
    });
    const malformedRes = await handleSubscribeRequest(malformed, {
      env: TEST_ENV,
      fetchFn,
      logError: () => {},
    });
    assert.equal(malformedRes.status, 400);
    assert.deepEqual(await malformedRes.json(), {
      error: INVALID_EMAIL_MESSAGE,
    });
    assert.equal(calls, 0);
  });

  it("returns 200 without calling Resend when the honeypot field is filled", async () => {
    let calls = 0;
    const fetchFn: typeof fetch = async () => {
      calls += 1;
      return new Response("{}", { status: 201 });
    };

    const response = await handleSubscribeRequest(
      makeRequest({ email: "a@b.co", company: "x" }),
      { env: TEST_ENV, fetchFn, logError: () => {} },
    );

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), {
      ok: true,
      message: SUBSCRIBE_SUCCESS_MESSAGE,
    });
    assert.equal(calls, 0);
  });

  it("returns 200 with no welcome email when the contact already exists", async () => {
    const cases: Array<() => Response> = [
      () => new Response(JSON.stringify({ message: "Conflict" }), { status: 409 }),
      () =>
        new Response(
          JSON.stringify({ message: "Contact already exists in segment" }),
          { status: 422 },
        ),
      () =>
        new Response(JSON.stringify({ message: "Contact already exists" }), {
          status: 400,
        }),
    ];

    for (const makeResponse of cases) {
      const urls: string[] = [];
      const response = await handleSubscribeRequest(
        makeRequest({ email: "existing@example.com" }),
        {
          env: TEST_ENV,
          fetchFn: async (input) => {
            urls.push(String(input));
            return makeResponse();
          },
          loadSnapshot: async () => SNAPSHOT_FIXTURE,
          logError: () => {},
        },
      );
      assert.equal(response.status, 200);
      assert.deepEqual(await response.json(), {
        ok: true,
        message: SUBSCRIBE_SUCCESS_MESSAGE,
      });
      assert.deepEqual(urls, [RESEND_CONTACTS_URL]);
    }
  });

  it("sends welcome email without pick when snapshot is missing or stale", async () => {
    for (const snapshot of [null, { ...SNAPSHOT_FIXTURE, stale: true }]) {
      const calls: RecordedCall[] = [];
      const response = await handleSubscribeRequest(
        makeRequest({ email: "nopick@example.com" }),
        {
          env: TEST_ENV,
          fetchFn: async (input, init) => {
            calls.push(recordCall(input, init));
            return new Response(JSON.stringify({ id: "ok" }), {
              status: String(input) === RESEND_CONTACTS_URL ? 201 : 200,
            });
          },
          loadSnapshot: async () => snapshot,
          logError: () => {},
        },
      );

      assert.equal(response.status, 200);
      assert.equal(calls.length, 2);
      assert.equal(calls[1].url, RESEND_EMAILS_URL);
      const html = String(calls[1].payload.html ?? "");
      const text = String(calls[1].payload.text ?? "");
      for (const part of [html, text]) {
        assert.match(part, /Welcome to LongMuch/);
        assert.ok(part.includes(WELCOME_CADENCE_NOTE));
        assert.ok(!part.includes(WELCOME_DEBT_NOTE));
        assert.doesNotMatch(part, /LULU/);
      }
    }
  });

  it("returns 200 when welcome email send fails and logs only status without email or key", async () => {
    const email = "private-welcome@example.com";

    const statusLogs: string[] = [];
    const statusRes = await handleSubscribeRequest(makeRequest({ email }), {
      env: TEST_ENV,
      fetchFn: async (input) => {
        if (String(input) === RESEND_CONTACTS_URL) {
          return new Response(JSON.stringify({ id: "c1" }), { status: 201 });
        }
        return new Response(
          JSON.stringify({ message: `failed for ${email}` }),
          { status: 500 },
        );
      },
      loadSnapshot: async () => SNAPSHOT_FIXTURE,
      logError: (message) => statusLogs.push(message),
    });
    assert.equal(statusRes.status, 200);
    assert.deepEqual(await statusRes.json(), {
      ok: true,
      message: SUBSCRIBE_SUCCESS_MESSAGE,
    });
    assert.deepEqual(statusLogs, ["welcome: resend error status=500"]);
    assert.doesNotMatch(statusLogs[0], new RegExp(email));
    assert.doesNotMatch(statusLogs[0], new RegExp(TEST_ENV.RESEND_API_KEY));

    const netLogs: string[] = [];
    const netRes = await handleSubscribeRequest(makeRequest({ email }), {
      env: TEST_ENV,
      fetchFn: async (input) => {
        if (String(input) === RESEND_CONTACTS_URL) {
          return new Response(JSON.stringify({ id: "c2" }), { status: 201 });
        }
        throw new Error(`socket failed for ${email}`);
      },
      loadSnapshot: async () => SNAPSHOT_FIXTURE,
      logError: (message) => netLogs.push(message),
    });
    assert.equal(netRes.status, 200);
    assert.deepEqual(await netRes.json(), {
      ok: true,
      message: SUBSCRIBE_SUCCESS_MESSAGE,
    });
    assert.deepEqual(netLogs, ["welcome: resend error status=network"]);
    assert.doesNotMatch(netLogs[0], new RegExp(email));
  });

  it("bounds waiting for the welcome email snapshot and send with timeout", async () => {
    const email = "slow-welcome@example.com";

    const sendLogs: string[] = [];
    const sendStart = Date.now();
    const sendRes = await handleSubscribeRequest(makeRequest({ email }), {
      env: TEST_ENV,
      fetchFn: async (input) => {
        if (String(input) === RESEND_CONTACTS_URL) {
          return new Response(JSON.stringify({ id: "c3" }), { status: 201 });
        }
        return new Promise<Response>(() => {});
      },
      loadSnapshot: async () => SNAPSHOT_FIXTURE,
      welcomeTimeoutMs: 40,
      logError: (message) => sendLogs.push(message),
    });
    assert.equal(sendRes.status, 200);
    assert.ok(Date.now() - sendStart < 1_000);
    assert.deepEqual(sendLogs, ["welcome: resend error status=timeout"]);
    assert.doesNotMatch(sendLogs[0], new RegExp(email));

    const snapLogs: string[] = [];
    const snapStart = Date.now();
    const snapRes = await handleSubscribeRequest(makeRequest({ email }), {
      env: TEST_ENV,
      fetchFn: async () =>
        new Response(JSON.stringify({ id: "c4" }), { status: 201 }),
      loadSnapshot: () => new Promise<unknown>(() => {}),
      welcomeTimeoutMs: 40,
      logError: (message) => snapLogs.push(message),
    });
    assert.equal(snapRes.status, 200);
    assert.ok(Date.now() - snapStart < 1_000);
    assert.deepEqual(snapLogs, ["welcome: resend error status=timeout"]);
    assert.doesNotMatch(snapLogs[0], new RegExp(email));
  });

  it("returns 502 on Resend error and logs only the status without email or key", async () => {
    const logs: string[] = [];
    const email = "private-person@example.com";

    const response = await handleSubscribeRequest(makeRequest({ email }), {
      env: TEST_ENV,
      fetchFn: async () =>
        new Response(
          JSON.stringify({
            message: `upstream failed for ${email}`,
          }),
          { status: 500 },
        ),
      logError: (message) => logs.push(message),
    });

    assert.equal(response.status, 502);
    assert.deepEqual(await response.json(), {
      error: UPSTREAM_ERROR_MESSAGE,
    });
    assert.equal(logs.length, 1);
    assert.match(logs[0], /500/);
    assert.doesNotMatch(logs[0], new RegExp(email));
    assert.doesNotMatch(logs[0], new RegExp(TEST_ENV.RESEND_API_KEY));
  });

  it("returns 502 on network error or missing server config without logging email", async () => {
    const logs: string[] = [];
    const email = "network-fail@example.com";

    const netRes = await handleSubscribeRequest(makeRequest({ email }), {
      env: TEST_ENV,
      fetchFn: async () => {
        throw new Error(`socket failed for ${email}`);
      },
      logError: (message) => logs.push(message),
    });
    assert.equal(netRes.status, 502);
    assert.deepEqual(await netRes.json(), {
      error: UPSTREAM_ERROR_MESSAGE,
    });

    const missingEnvRes = await handleSubscribeRequest(makeRequest({ email }), {
      env: {},
      fetchFn: async () => {
        throw new Error("should not be called");
      },
      logError: (message) => logs.push(message),
    });
    assert.equal(missingEnvRes.status, 502);
    assert.deepEqual(await missingEnvRes.json(), {
      error: UPSTREAM_ERROR_MESSAGE,
    });

    assert.equal(logs.length, 2);
    for (const entry of logs) {
      assert.doesNotMatch(entry, new RegExp(email));
    }
  });

  it("wires the Next.js route handler to POST and sp500-oe-yield without NEXT_PUBLIC_ env vars", () => {
    const routeSource = readFileSync(
      new URL("../app/api/subscribe/route.ts", import.meta.url),
      "utf8",
    );
    const subscribeSource = readFileSync(
      new URL("./subscribe.ts", import.meta.url),
      "utf8",
    );
    const welcomeSource = readFileSync(
      new URL("./welcomeEmail.ts", import.meta.url),
      "utf8",
    );
    assert.match(routeSource, /export async function POST/);
    assert.match(routeSource, /handleSubscribeRequest/);
    assert.match(routeSource, /loadScreenPayload/);
    assert.match(routeSource, /sp500-oe-yield/);
    assert.doesNotMatch(routeSource, /NEXT_PUBLIC_/);
    assert.doesNotMatch(subscribeSource, /NEXT_PUBLIC_/);
    assert.doesNotMatch(welcomeSource, /NEXT_PUBLIC_/);
  });
});
