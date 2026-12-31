import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { WELCOME_DEBT_NOTE, WELCOME_EMAIL_FROM } from "./welcomeEmail.ts";
import {
  RESEND_BROADCASTS_URL,
  RESEND_UNSUBSCRIBE_URL,
  WEEKLY_EMAIL_HEADING,
  WEEKLY_EMAIL_SUBJECT,
  buildWeeklyEmail,
  handleWeeklyBroadcastRequest,
  isoWeekFridayUtc,
  isoWeekUtc,
} from "./weeklyBroadcast.ts";

const TEST_ENV = {
  CRON_SECRET: "cron_secret_placeholder_value_0123456789",
  RESEND_API_KEY: "re_test_key_placeholder",
  RESEND_SEGMENT_ID: "seg_prod_placeholder",
  RESEND_TEST_SEGMENT_ID: "seg_test_placeholder",
};

const FRIDAY_NOW = new Date("2027-01-08T23:00:00.000Z");

const LULU_ROW = {
  ticker: "LULU",
  name: "lululemon athletica inc.",
  oe_yield: 0.11088013333464951,
  oe_per_share: 10.66445122412659,
  price: 96.18,
  price_as_of: "2027-01-08",
  debt_state: "zero",
  debt_to_equity: 0,
  no_debt: true,
  fy: 2026,
  sector: "Consumer Discretionary",
  sub_industry: "Apparel, Accessories & Luxury Goods",
};

function makeSnapshot(rows: unknown[], extra: Record<string, unknown> = {}) {
  return {
    universe: "sp500",
    count: rows.length,
    built_at: "2027-01-08T22:20:00+00:00",
    price_as_of: "2027-01-08",
    stale: false,
    rows,
    ...extra,
  };
}

type RecordedCall = {
  url: string;
  method: string;
  auth: string | null;
  contentType: string | null;
  payload: Record<string, unknown> | null;
};

function recordCall(input: RequestInfo | URL, init?: RequestInit): RecordedCall {
  const headers = new Headers(init?.headers);
  const rawBody = init?.body ? String(init.body) : "";
  return {
    url: String(input),
    method: init?.method ?? "GET",
    auth: headers.get("authorization"),
    contentType: headers.get("content-type"),
    payload: rawBody ? (JSON.parse(rawBody) as Record<string, unknown>) : null,
  };
}

function makeRequest(
  path = "/api/newsletter/weekly",
  authHeader?: string,
): Request {
  const headers = new Headers();
  if (authHeader !== undefined) {
    headers.set("authorization", authHeader);
  }
  return new Request(`http://example.invalid${path}`, {
    method: "GET",
    headers,
  });
}

function assertNoSecretsLogged(logs: string[]) {
  const secrets = [
    TEST_ENV.CRON_SECRET,
    TEST_ENV.RESEND_API_KEY,
    TEST_ENV.RESEND_SEGMENT_ID,
    TEST_ENV.RESEND_TEST_SEGMENT_ID,
    "reader@example.com",
  ];
  for (const line of logs) {
    for (const secret of secrets) {
      assert.equal(line.includes(secret), false, `log leaked secret value`);
    }
  }
}

describe("ISO week helpers", () => {
  it("computes ISO week and Friday date in UTC across year boundary", () => {
    assert.equal(isoWeekUtc(new Date("2027-01-01T23:00:00Z")), "2026-W53");
    assert.equal(isoWeekFridayUtc(new Date("2027-01-01T23:00:00Z")), "2027-01-01");
    assert.equal(isoWeekUtc(FRIDAY_NOW), "2027-W01");
    assert.equal(isoWeekFridayUtc(FRIDAY_NOW), "2027-01-08");
  });
});

describe("GET /api/newsletter/weekly", () => {
  it("returns 401 with no snapshot load or Resend calls when CRON_SECRET auth fails", async () => {
    let fetchCalls = 0;
    let snapshotCalls = 0;
    const logs: string[] = [];

    const cases: Array<{ auth?: string; env: Record<string, string | undefined> }> = [
      { auth: undefined, env: TEST_ENV },
      { auth: "Bearer wrong_secret", env: TEST_ENV },
      { auth: `Basic ${TEST_ENV.CRON_SECRET}`, env: TEST_ENV },
      { auth: `Bearer ${TEST_ENV.CRON_SECRET}`, env: { ...TEST_ENV, CRON_SECRET: "" } },
    ];

    for (const item of cases) {
      const response = await handleWeeklyBroadcastRequest(
        makeRequest("/api/newsletter/weekly", item.auth),
        {
          env: item.env,
          fetchFn: async () => {
            fetchCalls += 1;
            return new Response("{}", { status: 200 });
          },
          loadSnapshot: async () => {
            snapshotCalls += 1;
            return makeSnapshot([LULU_ROW]);
          },
          now: () => FRIDAY_NOW,
          log: (message) => logs.push(message),
          logError: (message) => logs.push(message),
        },
      );
      assert.equal(response.status, 401);
      assert.deepEqual(await response.json(), { error: "Unauthorized" });
    }

    assert.equal(fetchCalls, 0);
    assert.equal(snapshotCalls, 0);
    assertNoSecretsLogged(logs);
  });

  it("lists, creates, and sends one weekly broadcast with unsubscribe link on first run", async () => {
    const calls: RecordedCall[] = [];
    const logs: string[] = [];

    const fetchFn: typeof fetch = async (input, init) => {
      const call = recordCall(input, init);
      calls.push(call);
      if (call.method === "GET") {
        return new Response(
          JSON.stringify({ object: "list", has_more: false, data: [] }),
          { status: 200 },
        );
      }
      if (call.url === RESEND_BROADCASTS_URL) {
        return new Response(
          JSON.stringify({ object: "broadcast", id: "bc_123" }),
          { status: 201 },
        );
      }
      return new Response(JSON.stringify({ id: "bc_123" }), { status: 200 });
    };

    const response = await handleWeeklyBroadcastRequest(
      makeRequest("/api/newsletter/weekly", `Bearer ${TEST_ENV.CRON_SECRET}`),
      {
        env: TEST_ENV,
        fetchFn,
        loadSnapshot: async () =>
          makeSnapshot([
            {
              ...LULU_ROW,
              ticker: "DEBT",
              oe_yield: 0.25,
              debt_state: "positive",
              no_debt: false,
            },
            {
              ...LULU_ROW,
              ticker: "BANK",
              oe_yield: 0.22,
              sector: "Financials",
            },
            LULU_ROW,
          ]),
        now: () => FRIDAY_NOW,
        log: (message) => logs.push(message),
        logError: (message) => logs.push(message),
      },
    );

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), {
      ok: true,
      sent: true,
      id: "bc_123",
      name: "LongMuch weekly 2027-W01",
      ticker: "LULU",
    });

    assert.equal(calls.length, 3);
    assert.equal(calls[0].method, "GET");
    assert.equal(calls[0].url, `${RESEND_BROADCASTS_URL}?limit=100`);
    assert.equal(calls[0].auth, `Bearer ${TEST_ENV.RESEND_API_KEY}`);

    assert.equal(calls[1].method, "POST");
    assert.equal(calls[1].url, RESEND_BROADCASTS_URL);
    assert.equal(calls[1].auth, `Bearer ${TEST_ENV.RESEND_API_KEY}`);
    assert.equal(calls[1].contentType, "application/json");
    assert.equal(calls[1].payload?.name, "LongMuch weekly 2027-W01");
    assert.equal(calls[1].payload?.segment_id, TEST_ENV.RESEND_SEGMENT_ID);
    assert.equal(calls[1].payload?.from, WELCOME_EMAIL_FROM);
    assert.equal(calls[1].payload?.subject, WEEKLY_EMAIL_SUBJECT);
    assert.equal(calls[1].payload?.send, undefined);

    const html = String(calls[1].payload?.html ?? "");
    const text = String(calls[1].payload?.text ?? "");
    const expectedHeadings = [
      "Price is what I pay",
      "What am I actually buying?",
      "How much is a dollar of LULU worth?",
      "How does LULU stack up against its top",
      "Year-end market price vs. Owner Earnings per share valuation",
      "Value is what I get",
    ];
    for (const part of [html, text]) {
      assert.ok(part.includes(WEEKLY_EMAIL_HEADING));
      for (const heading of expectedHeadings) {
        assert.ok(part.includes(heading), `missing heading: ${heading}`);
      }
      assert.match(part, /LULU/);
      assert.match(part, /lululemon athletica inc\./);
      assert.match(part, /11\.09%/);
      assert.match(part, /\$10\.66/);
      assert.match(part, /\$96\.18/);
      assert.match(part, /https:\/\/longmuch\.com\/LULU/);
      assert.match(
        part,
        /30-year Treasury yield.*2027-01-08|2027-01-08.*30-year Treasury yield/,
      );
      assert.match(part, /as of 2027-01-08/);
      assert.ok(part.includes(WELCOME_DEBT_NOTE));
      assert.ok(part.includes(RESEND_UNSUBSCRIBE_URL));
      assert.match(part, /Unsubscribe/);
    }
    assert.ok(html.includes(`href="${RESEND_UNSUBSCRIBE_URL}"`));
    assert.doesNotMatch(html, /<svg\b/i);
    assert.doesNotMatch(html, /<img\b/i);
    assert.match(html, /<table\b/i);

    assert.equal(calls[2].method, "POST");
    assert.equal(calls[2].url, `${RESEND_BROADCASTS_URL}/bc_123/send`);
    assert.equal(calls[2].auth, `Bearer ${TEST_ENV.RESEND_API_KEY}`);

    assert.equal(
      logs.some((line) => line.includes("stale snapshot")),
      false,
    );
    assertNoSecretsLogged(logs);
  });

  it("skips create and send when this week's broadcast already exists, including across pagination", async () => {
    const cases = [
      async () =>
        new Response(
          JSON.stringify({
            object: "list",
            has_more: false,
            data: [{ id: "bc_1", name: "LongMuch weekly 2027-W01" }],
          }),
          { status: 200 },
        ),
      async (url: string) => {
        if (!url.includes("after=")) {
          return new Response(
            JSON.stringify({
              object: "list",
              has_more: true,
              data: [{ id: "bc_0", name: "LongMuch weekly 2026-W53" }],
            }),
            { status: 200 },
          );
        }
        assert.ok(url.includes("after=bc_0"));
        return new Response(
          JSON.stringify({
            object: "list",
            has_more: false,
            data: [{ id: "bc_1", name: "LongMuch weekly 2027-W01" }],
          }),
          { status: 200 },
        );
      },
    ];

    for (let i = 0; i < cases.length; i += 1) {
      const calls: RecordedCall[] = [];
      const logs: string[] = [];
      const response = await handleWeeklyBroadcastRequest(
        makeRequest("/api/newsletter/weekly", `Bearer ${TEST_ENV.CRON_SECRET}`),
        {
          env: TEST_ENV,
          fetchFn: async (input, init) => {
            calls.push(recordCall(input, init));
            return cases[i](String(input));
          },
          loadSnapshot: async () => makeSnapshot([LULU_ROW]),
          now: () => FRIDAY_NOW,
          log: (message) => logs.push(message),
        },
      );

      assert.equal(response.status, 200);
      assert.deepEqual(await response.json(), {
        ok: true,
        skipped: "already sent",
        name: "LongMuch weekly 2027-W01",
      });
      assert.equal(calls.length, i === 0 ? 1 : 2);
      assert.ok(calls.every((call) => call.method === "GET"));
      assert.deepEqual(logs, [
        "weekly: skipped: already sent name=LongMuch weekly 2027-W01",
      ]);
    }
  });

  it("returns 200 skipped: no pick without calling Resend when snapshot has no qualifying row", async () => {
    const snapshots = [
      null,
      makeSnapshot([LULU_ROW], { stale: true }),
      makeSnapshot([
        { ...LULU_ROW, debt_state: "positive", no_debt: false },
        { ...LULU_ROW, ticker: "FIN", sector: "Financials" },
        { ...LULU_ROW, ticker: "NOY", oe_yield: null },
      ]),
    ];

    for (const snapshot of snapshots) {
      let fetchCalls = 0;
      const logs: string[] = [];
      const response = await handleWeeklyBroadcastRequest(
        makeRequest("/api/newsletter/weekly", `Bearer ${TEST_ENV.CRON_SECRET}`),
        {
          env: TEST_ENV,
          fetchFn: async () => {
            fetchCalls += 1;
            return new Response("{}", { status: 200 });
          },
          loadSnapshot: async () => snapshot,
          now: () => FRIDAY_NOW,
          log: (message) => logs.push(message),
        },
      );
      assert.equal(response.status, 200);
      assert.deepEqual(await response.json(), { ok: true, skipped: "no pick" });
      assert.equal(fetchCalls, 0);
      assert.deepEqual(logs, ["weekly: skipped: no pick"]);
    }
  });

  it("still sends and logs stale snapshot price_as_of when it is not that Friday", async () => {
    const cases = [
      {
        snapshot: makeSnapshot([{ ...LULU_ROW, price_as_of: "2027-01-07" }], {
          price_as_of: "2027-01-07",
        }),
        expectedLog: "weekly: stale snapshot price_as_of=2027-01-07",
      },
      {
        snapshot: makeSnapshot([{ ...LULU_ROW, price_as_of: null }], {
          price_as_of: null,
        }),
        expectedLog: "weekly: stale snapshot price_as_of=unknown",
      },
    ];

    for (const item of cases) {
      const calls: RecordedCall[] = [];
      const logs: string[] = [];

      const response = await handleWeeklyBroadcastRequest(
        makeRequest("/api/newsletter/weekly", `Bearer ${TEST_ENV.CRON_SECRET}`),
        {
          env: TEST_ENV,
          fetchFn: async (input, init) => {
            const call = recordCall(input, init);
            calls.push(call);
            if (call.method === "GET") {
              return new Response(
                JSON.stringify({ object: "list", has_more: false, data: [] }),
                { status: 200 },
              );
            }
            return new Response(JSON.stringify({ id: "bc_stale" }), {
              status: 200,
            });
          },
          loadSnapshot: async () => item.snapshot,
          now: () => FRIDAY_NOW,
          log: (message) => logs.push(message),
        },
      );

      assert.equal(response.status, 200);
      assert.deepEqual(await response.json(), {
        ok: true,
        sent: true,
        id: "bc_stale",
        name: "LongMuch weekly 2027-W01",
        ticker: "LULU",
      });
      assert.equal(calls.length, 3);
      assert.deepEqual(logs, [item.expectedLog]);
    }
  });

  it("uses RESEND_TEST_SEGMENT_ID and timestamp suffix for ?segment=test even after weekly send", async () => {
    const calls: RecordedCall[] = [];

    const response = await handleWeeklyBroadcastRequest(
      makeRequest(
        "/api/newsletter/weekly?segment=test",
        `Bearer ${TEST_ENV.CRON_SECRET}`,
      ),
      {
        env: TEST_ENV,
        fetchFn: async (input, init) => {
          const call = recordCall(input, init);
          calls.push(call);
          if (call.method === "GET") {
            return new Response(
              JSON.stringify({
                object: "list",
                has_more: false,
                data: [{ id: "bc_prod", name: "LongMuch weekly 2027-W01" }],
              }),
              { status: 200 },
            );
          }
          return new Response(JSON.stringify({ id: "bc_test" }), { status: 201 });
        },
        loadSnapshot: async () => makeSnapshot([LULU_ROW]),
        now: () => FRIDAY_NOW,
        log: () => {},
      },
    );

    assert.equal(response.status, 200);
    const body = (await response.json()) as Record<string, unknown>;
    assert.equal(body.ok, true);
    assert.equal(body.sent, true);
    assert.equal(body.id, "bc_test");
    assert.equal(
      body.name,
      `LongMuch weekly 2027-W01-test-${FRIDAY_NOW.getTime()}`,
    );

    assert.equal(calls.length, 3);
    assert.equal(calls[1].payload?.segment_id, TEST_ENV.RESEND_TEST_SEGMENT_ID);
    assert.equal(
      calls[1].payload?.name,
      `LongMuch weekly 2027-W01-test-${FRIDAY_NOW.getTime()}`,
    );
  });

  it("rejects unknown segment values with 400 and no Resend calls", async () => {
    let fetchCalls = 0;
    const response = await handleWeeklyBroadcastRequest(
      makeRequest(
        "/api/newsletter/weekly?segment=other",
        `Bearer ${TEST_ENV.CRON_SECRET}`,
      ),
      {
        env: TEST_ENV,
        fetchFn: async () => {
          fetchCalls += 1;
          return new Response("{}", { status: 200 });
        },
        loadSnapshot: async () => makeSnapshot([LULU_ROW]),
        now: () => FRIDAY_NOW,
      },
    );

    assert.equal(response.status, 400);
    assert.equal(fetchCalls, 0);
  });

  it("returns 502 on Resend or config errors without logging secrets or emails", async () => {
    const scenarios: Array<{
      name: string;
      env: Record<string, string | undefined>;
      fetchFn: typeof fetch;
    }> = [
      {
        name: "missing env",
        env: { CRON_SECRET: TEST_ENV.CRON_SECRET },
        fetchFn: async () => {
          throw new Error("must not call fetch");
        },
      },
      {
        name: "list 500",
        env: TEST_ENV,
        fetchFn: async () =>
          new Response(
            JSON.stringify({ message: "reader@example.com failed" }),
            { status: 500 },
          ),
      },
      {
        name: "create 500",
        env: TEST_ENV,
        fetchFn: async (_input, init) => {
          if ((init?.method ?? "GET") === "GET") {
            return new Response(
              JSON.stringify({ object: "list", has_more: false, data: [] }),
              { status: 200 },
            );
          }
          return new Response(
            JSON.stringify({
              message: `${TEST_ENV.RESEND_API_KEY} reader@example.com`,
            }),
            { status: 500 },
          );
        },
      },
      {
        name: "send 500",
        env: TEST_ENV,
        fetchFn: async (input, init) => {
          if ((init?.method ?? "GET") === "GET") {
            return new Response(
              JSON.stringify({ object: "list", has_more: false, data: [] }),
              { status: 200 },
            );
          }
          if (String(input) === RESEND_BROADCASTS_URL) {
            return new Response(JSON.stringify({ id: "bc_err" }), {
              status: 201,
            });
          }
          return new Response(
            JSON.stringify({ message: "reader@example.com failed" }),
            { status: 500 },
          );
        },
      },
      {
        name: "network throw",
        env: TEST_ENV,
        fetchFn: async () => {
          throw new Error(
            `socket failed for reader@example.com key=${TEST_ENV.RESEND_API_KEY}`,
          );
        },
      },
    ];

    for (const scenario of scenarios) {
      const logs: string[] = [];
      const response = await handleWeeklyBroadcastRequest(
        makeRequest("/api/newsletter/weekly", `Bearer ${TEST_ENV.CRON_SECRET}`),
        {
          env: scenario.env,
          fetchFn: scenario.fetchFn,
          loadSnapshot: async () => makeSnapshot([LULU_ROW]),
          now: () => FRIDAY_NOW,
          log: (message) => logs.push(message),
          logError: (message) => logs.push(message),
        },
      );
      assert.equal(response.status, 502, scenario.name);
      assert.ok(logs.length >= 1, scenario.name);
      assertNoSecretsLogged(logs);
    }
  });

  it("escapes dynamic HTML fields and matches 30-year Treasury yield date to priceAsOf", () => {
    const email = buildWeeklyEmail(
      {
        ...LULU_ROW,
        ticker: "LULU",
        name: '<script>alert("x")</script> & Co.',
        sector: "Consumer Discretionary",
        sub_industry: 'Apparel <b>"Luxury"</b>',
        price_as_of: "2027-01-08",
      },
      {
        priceAsOf: "2027-01-08",
        treasuryPct: 4.5,
        peers: [
          {
            ...LULU_ROW,
            ticker: "PEER",
            name: '<img src=x onerror=alert(1)>',
            debt_state: "positive",
            debt_to_equity: 0.75,
            no_debt: false,
          },
        ],
      },
    );

    assert.doesNotMatch(email.html, /<script\b/i);
    assert.doesNotMatch(email.html, /<img\b/i);
    assert.doesNotMatch(email.html, /<svg\b/i);
    assert.ok(email.html.includes("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; Co."));
    assert.ok(email.html.includes("&lt;img src=x onerror=alert(1)&gt;"));
    assert.ok(email.html.includes("As of 2027-01-08"));
    assert.ok(email.html.includes("4.50%"));
    assert.ok(
      email.text.includes("30-year Treasury yield as of 2027-01-08: 4.50%"),
    );
    assert.match(email.html, /href="https:\/\/longmuch\.com\/LULU"/);
    assert.match(
      email.text,
      /Check the full numbers: https:\/\/longmuch\.com\/LULU(?:\s|$)/,
    );
    assert.ok(email.html.includes(RESEND_UNSUBSCRIBE_URL));
    assert.ok(email.text.includes(RESEND_UNSUBSCRIBE_URL));
  });

  it("wires the Next.js route and vercel.json cron without NEXT_PUBLIC_ secrets", () => {
    const routeSource = readFileSync(
      new URL("../app/api/newsletter/weekly/route.ts", import.meta.url),
      "utf8",
    );
    const libSource = readFileSync(
      new URL("./weeklyBroadcast.ts", import.meta.url),
      "utf8",
    );
    const vercelConfig = JSON.parse(
      readFileSync(new URL("../vercel.json", import.meta.url), "utf8"),
    ) as {
      git?: { deploymentEnabled?: { main?: boolean } };
      crons?: Array<{ path?: string; schedule?: string }>;
    };

    assert.match(routeSource, /export async function GET/);
    assert.match(routeSource, /handleWeeklyBroadcastRequest/);
    assert.match(routeSource, /loadScreenPayload\("sp500-oe-yield"\)/);
    assert.doesNotMatch(routeSource, /NEXT_PUBLIC_/);
    assert.doesNotMatch(libSource, /NEXT_PUBLIC_/);
    assert.equal(vercelConfig.git?.deploymentEnabled?.main, false);
    assert.deepEqual(vercelConfig.crons, [
      { path: "/api/newsletter/weekly", schedule: "0 23 * * 5" },
    ]);
  });
});
