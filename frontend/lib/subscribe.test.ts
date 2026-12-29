import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  INVALID_EMAIL_MESSAGE,
  RESEND_CONTACTS_URL,
  SUBSCRIBE_SUCCESS_MESSAGE,
  UPSTREAM_ERROR_MESSAGE,
  handleSubscribeRequest,
} from "./subscribe.ts";

const TEST_ENV = {
  RESEND_API_KEY: "re_test_key_placeholder",
  RESEND_SEGMENT_ID: "seg_test_123",
};

function makeRequest(body: unknown): Request {
  return new Request("http://example.invalid/api/subscribe", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

describe("POST /api/subscribe", () => {
  it("creates a Resend contact in the configured segment for a valid email", async () => {
    let seenUrl = "";
    let seenMethod = "";
    let seenAuth: string | null = null;
    let seenContentType: string | null = null;
    let seenPayload: Record<string, unknown> | null = null;

    const fetchFn: typeof fetch = async (input, init) => {
      seenUrl = String(input);
      seenMethod = init?.method ?? "";
      const headers = new Headers(init?.headers);
      seenAuth = headers.get("authorization");
      seenContentType = headers.get("content-type");
      seenPayload = JSON.parse(String(init?.body ?? "{}")) as Record<
        string,
        unknown
      >;
      return new Response(JSON.stringify({ id: "contact_1" }), { status: 201 });
    };

    const response = await handleSubscribeRequest(
      makeRequest({
        email: "  reader@example.com  ",
        company: "",
        source: "ticker",
        ticker: "AAPL",
      }),
      { env: TEST_ENV, fetchFn, logError: () => {} },
    );

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), {
      ok: true,
      message: SUBSCRIBE_SUCCESS_MESSAGE,
    });
    assert.equal(seenUrl, RESEND_CONTACTS_URL);
    assert.equal(seenMethod, "POST");
    assert.equal(seenAuth, `Bearer ${TEST_ENV.RESEND_API_KEY}`);
    assert.equal(seenContentType, "application/json");
    assert.deepEqual(seenPayload, {
      email: "reader@example.com",
      unsubscribed: false,
      segments: [{ id: TEST_ENV.RESEND_SEGMENT_ID }],
    });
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

  it("returns 200 with the same message when the contact already exists", async () => {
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
      () => new Response(JSON.stringify({ id: "contact_existing" }), { status: 200 }),
    ];

    for (const makeResponse of cases) {
      const response = await handleSubscribeRequest(
        makeRequest({ email: "existing@example.com" }),
        {
          env: TEST_ENV,
          fetchFn: async () => makeResponse(),
          logError: () => {},
        },
      );
      assert.equal(response.status, 200);
      assert.deepEqual(await response.json(), {
        ok: true,
        message: SUBSCRIBE_SUCCESS_MESSAGE,
      });
    }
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

  it("wires the Next.js route handler to POST without NEXT_PUBLIC_ env vars", () => {
    const routeSource = readFileSync(
      new URL("../app/api/subscribe/route.ts", import.meta.url),
      "utf8",
    );
    assert.match(routeSource, /export async function POST/);
    assert.match(routeSource, /handleSubscribeRequest/);
    assert.doesNotMatch(routeSource, /NEXT_PUBLIC_/);
  });
});
