import { describe, expect, it } from "vitest";
import {
  LEVELS,
  MAX_DAY_POINTS,
  POINTS_PER_CORRECT,
  QUESTIONS_PER_LEVEL,
  WEIHNACHTS_END,
  WEIHNACHTS_START,
  advanceWeihnachts,
  dayComplete,
  initialWeihnachtsState,
  isWeihnachtsOpen,
  publicWeihnachtsState,
  weihnachtsDates,
  weihnachtsPoints,
  weihnachtsRoundNumber,
  weihnachtsTotal,
  type WeihnachtsPayload,
  type WeihnachtsState,
} from "../src/lib/weihnachts-special";

function payload(): WeihnachtsPayload {
  return {
    status: "verified",
    date: "2026-12-15",
    questions: LEVELS.flatMap((level) =>
      Array.from({ length: QUESTIONS_PER_LEVEL }, (_, i) => ({
        id: `secret-${level}-${i}`,
        level,
        prompt: `Frage ${level} ${i}`,
        options: ["A", "B", "C", "D"],
        answerIndex: 2,
        fact: "SECRET_FACT",
        sources: [{ title: "SECRET_SOURCE", url: "https://example.com/secret" }],
      })),
    ),
  };
}

function playLevel(state: WeihnachtsState, level: "leicht" | "mittel" | "schwer", correct: boolean[]) {
  const p = payload();
  expect(advanceWeihnachts(state, p, { action: "select", level })).toBe(true);
  correct.forEach((ok, i) => {
    expect(advanceWeihnachts(state, p, { action: "answer", level, index: i, option: ok ? 2 : 0 })).toBe(true);
    expect(advanceWeihnachts(state, p, { action: "next", level, index: i })).toBe(true);
  });
}

describe("Weihnachts-Special period", () => {
  it("is open from 7 through 31 December 2026 and hidden otherwise", () => {
    expect(isWeihnachtsOpen("2026-12-06")).toBe(false);
    expect(isWeihnachtsOpen("2026-12-07")).toBe(true);
    expect(isWeihnachtsOpen("2026-12-24")).toBe(true);
    expect(isWeihnachtsOpen("2026-12-31")).toBe(true);
    expect(isWeihnachtsOpen("2027-01-01")).toBe(false);
    expect(isWeihnachtsOpen("2025-12-24")).toBe(false);
    expect(isWeihnachtsOpen("not-a-date")).toBe(false);
    expect(weihnachtsRoundNumber("2026-12-06")).toBeNull();
    expect(weihnachtsRoundNumber("2026-12-07")).toBe(1);
    expect(weihnachtsRoundNumber("2026-12-31")).toBe(25);
    const days = weihnachtsDates();
    expect(days).toHaveLength(25);
    expect(days[0]).toBe(WEIHNACHTS_START);
    expect(days.at(-1)).toBe(WEIHNACHTS_END);
  });
});

describe("Weihnachts-Special scoring and level choice", () => {
  it("awards 4/6/10 points per correct answer and 100 for a perfect day", () => {
    const state = initialWeihnachtsState();
    playLevel(state, "leicht", [true, true, true, true, true]);
    playLevel(state, "mittel", [true, true, true, true, true]);
    playLevel(state, "schwer", [true, true, true, true, true]);
    expect(weihnachtsTotal(state)).toBe(MAX_DAY_POINTS);
    expect(weihnachtsPoints(state)).toBe(100);
    expect(dayComplete(state)).toBe(true);
  });

  it("lets a player finish one level and later play the others, without rescoring a finished level", () => {
    const state = initialWeihnachtsState();
    const p = payload();
    playLevel(state, "leicht", [true, true, false, true, false]);
    expect(weihnachtsPoints(state)).toBe(3 * POINTS_PER_CORRECT.leicht);
    expect(advanceWeihnachts(state, p, { action: "select", level: "leicht" })).toBe(true);
    expect(advanceWeihnachts(state, p, { action: "answer", level: "leicht", index: 0, option: 2 })).toBe(false);
    expect(advanceWeihnachts(state, p, { action: "hub" })).toBe(true);
    playLevel(state, "schwer", [true, false, true, true, true]);
    expect(weihnachtsPoints(state)).toBe(3 * 4 + 4 * 10);
    expect(dayComplete(state)).toBe(false);
  });

  it("rejects a mid-round jump to another level, a double answer and a stale next", () => {
    const state = initialWeihnachtsState();
    const p = payload();
    expect(advanceWeihnachts(state, p, { action: "select", level: "mittel" })).toBe(true);
    expect(advanceWeihnachts(state, p, { action: "answer", level: "mittel", index: 0, option: 9 })).toBe(false);
    expect(advanceWeihnachts(state, p, { action: "answer", level: "mittel", index: 0, option: 2 })).toBe(true);
    expect(advanceWeihnachts(state, p, { action: "answer", level: "mittel", index: 0, option: 1 })).toBe(false);
    expect(state.levels.mittel?.answers).toHaveLength(1);
    expect(advanceWeihnachts(state, p, { action: "select", level: "leicht" })).toBe(false);
    expect(advanceWeihnachts(state, p, { action: "hub" })).toBe(false);
    expect(advanceWeihnachts(state, p, { action: "next", level: "mittel", index: 0 })).toBe(true);
    expect(advanceWeihnachts(state, p, { action: "next", level: "mittel", index: 0 })).toBe(false);
    expect(advanceWeihnachts(state, p, { action: "hub" })).toBe(true);
    expect(state.current).toBeNull();
  });

  it("does not leak answers, facts, sources or internal ids on the question screen", () => {
    const state = initialWeihnachtsState();
    const p = payload();
    advanceWeihnachts(state, p, { action: "select", level: "schwer" });
    const view = JSON.stringify(publicWeihnachtsState(state, p));
    expect(view).not.toMatch(/SECRET|secret-|answerIndex/);
    expect(view).toContain("Frage schwer 0");
    expect(view).not.toContain("Frage schwer 1");
    advanceWeihnachts(state, p, { action: "answer", level: "schwer", index: 0, option: 2 });
    const revealed = publicWeihnachtsState(state, p);
    expect(revealed.reveal?.answer).toBe("C");
    expect(revealed.reveal?.fact).toBe("SECRET_FACT");
    expect(revealed.reveal?.delta).toBe(10);
  });
});
