import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { LOCKED_GROUPS } from "./locked-groups.ts";
import { openGroupsQuery, parseOpenGroups } from "./metricGroups.ts";

const ids = LOCKED_GROUPS.map((group) => group.id);

describe("parseOpenGroups", () => {
  it("opens only the first group when the param is missing", () => {
    assert.deepEqual([...parseOpenGroups(null, ids)], [ids[0]]);
  });

  it("opens nothing for an empty param", () => {
    assert.equal(parseOpenGroups("", ids).size, 0);
  });

  it("keeps known ids and drops unknown ones and whitespace", () => {
    assert.deepEqual([...parseOpenGroups(" payout,,bogus, owner_earnings", ids)].sort(), [
      "owner_earnings",
      "payout",
    ]);
  });
});

describe("openGroupsQuery round trip", () => {
  const cases: string[][] = [[], [ids[0]], ids, ["payout", "per_share"]];
  for (const open of cases) {
    it(`restores ${JSON.stringify(open)}`, () => {
      const query = openGroupsQuery(new Set(open), ids);
      assert.deepEqual([...parseOpenGroups(query, ids)].sort(), [...open].sort());
    });
  }

  it("omits the param for the default", () => {
    assert.equal(openGroupsQuery(new Set([ids[0]]), ids), null);
  });
});
