import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

describe("drizzle journal", () => {
  it("records each migration with a strictly increasing when, so drizzle will apply them in order", () => {
    const journal = JSON.parse(readFileSync("drizzle/meta/_journal.json", "utf8")) as {
      entries: { tag: string; when: number }[];
    };
    const entries = journal.entries;
    expect(entries.length).toBeGreaterThan(0);
    for (let i = 1; i < entries.length; i++) {
      const prev = entries[i - 1]!;
      const cur = entries[i]!;
      expect(
        cur.when,
        `${cur.tag} when must be later than ${prev.tag} (drizzle skips migrations with when <= last applied created_at)`,
      ).toBeGreaterThan(prev.when);
    }
  });
});
