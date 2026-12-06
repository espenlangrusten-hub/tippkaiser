import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { LEVELS, QUESTIONS_PER_LEVEL, weihnachtsDates } from "../src/lib/weihnachts-special";
import { loadWeihnachtsBank } from "../src/server/puzzles/weihnachtsSpecial";

type Prompted = { prompt?: string };

function promptsFrom(file: string): string[] {
  const raw = JSON.parse(readFileSync(path.join(process.cwd(), "data/source", file), "utf8")) as unknown;
  const out: string[] = [];
  const walk = (value: unknown) => {
    if (Array.isArray(value)) value.forEach(walk);
    else if (value && typeof value === "object") {
      const rec = value as Prompted;
      if (typeof rec.prompt === "string") out.push(rec.prompt);
      Object.values(value as Record<string, unknown>).forEach(walk);
    }
  };
  walk(raw);
  return out;
}

function norm(text: string): string {
  return text.toLocaleLowerCase("de-DE").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

describe("Weihnachts-Special question bank", () => {
  const bank = loadWeihnachtsBank();
  const expected = weihnachtsDates();

  it("covers each day from 7 to 31 December 2026 with 15 questions, five per level", () => {
    expect(bank.map((d) => d.date)).toEqual(expected);
    expect(expected).toHaveLength(25);
    expect(expected[0]).toBe("2026-12-07");
    expect(expected.at(-1)).toBe("2026-12-31");
    for (const day of bank) {
      expect(day.questions).toHaveLength(LEVELS.length * QUESTIONS_PER_LEVEL);
      for (const level of LEVELS) {
        expect(day.questions.filter((q) => q.level === level)).toHaveLength(QUESTIONS_PER_LEVEL);
      }
    }
  });

  it("has unique ids, four distinct options, the answer among them, and at least one source URL", () => {
    const ids = new Set<string>();
    for (const day of bank) {
      for (const q of day.questions) {
        expect(q.id.startsWith(`wx-${day.date}-`)).toBe(true);
        expect(ids.has(q.id)).toBe(false);
        ids.add(q.id);
        expect(q.options).toHaveLength(4);
        expect(new Set(q.options.map((o) => o.trim().toLocaleLowerCase("de-DE"))).size).toBe(4);
        expect(q.options).toContain(q.answer);
        expect(q.prompt.trim().length).toBeGreaterThan(8);
        expect(q.fact.trim().length).toBeGreaterThan(10);
        expect(q.sources.length).toBeGreaterThan(0);
        for (const source of q.sources) {
          expect(source.title.trim().length).toBeGreaterThan(1);
          expect(source.url).toMatch(/^https?:\/\//);
        }
      }
    }
    expect(ids.size).toBe(375);
  });

  it("does not repeat prompts inside the bank or against Elfmeter and Trainer-Genie", () => {
    const seen = new Map<string, string>();
    for (const day of bank) {
      for (const q of day.questions) {
        const key = norm(q.prompt);
        expect(seen.has(key), `internal duplicate: ${q.prompt} / ${seen.get(key)}`).toBe(false);
        seen.set(key, q.id);
      }
    }
    const existing = new Set(
      [...promptsFrom("straffespark.json"), ...promptsFrom("trenerquiz.json")].map(norm),
    );
    for (const day of bank) {
      for (const q of day.questions) {
        expect(existing.has(norm(q.prompt)), `pool clash: ${q.prompt}`).toBe(false);
      }
    }
  });

  it("keeps the share of items where the correct option is uniquely longest around 25%", () => {
    let unique = 0;
    let amongLongest = 0;
    let total = 0;
    for (const day of bank) {
      for (const q of day.questions) {
        total += 1;
        const lengths = q.options.map((option) => option.length);
        const longest = Math.max(...lengths);
        if (q.answer.length === longest) {
          amongLongest += 1;
          if (lengths.filter((length) => length === longest).length === 1) {
            unique += 1;
          }
        }
      }
    }
    expect(total).toBe(375);
    const share = unique / total;
    expect(share).toBeGreaterThanOrEqual(0.2);
    expect(share).toBeLessThanOrEqual(0.3);
    // Ties should be rare, so "correct is among the longest" stays close to the unique share.
    expect(amongLongest / total).toBeLessThanOrEqual(0.35);
  });

});
