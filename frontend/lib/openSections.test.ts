import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { LOCKED_GROUPS } from "./locked-groups.ts";
import { openSectionsQuery, parseOpenSections } from "./openSections.ts";

const ids = [...LOCKED_GROUPS.map((group) => group.id), "peers", "sector"];

describe("parseOpenSections", () => {
  it("opens nothing when the param is missing or empty", () => {
    assert.equal(parseOpenSections(null, ids).size, 0);
    assert.equal(parseOpenSections("", ids).size, 0);
  });

  it("keeps known ids and drops unknown ones and whitespace", () => {
    assert.deepEqual([...parseOpenSections(" payout,,bogus, peers", ids)].sort(), ["payout", "peers"]);
  });
});

describe("openSectionsQuery", () => {
  const cases: string[][] = [[ids[0]], ids, ["payout", "sector"]];
  for (const open of cases) {
    it(`round-trips ${JSON.stringify(open)}`, () => {
      const query = openSectionsQuery(new Set(open), ids);
      assert.deepEqual([...parseOpenSections(query, ids)].sort(), [...open].sort());
    });
  }

  it("omits the param when nothing is open", () => {
    assert.equal(openSectionsQuery(new Set(), ids), null);
  });
});
