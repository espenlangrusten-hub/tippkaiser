// GENERATED FILE – do not edit. Source: src/lib/<name>. Run `npm run sync:shared`.
/** Shared Weihnachts-Special rules. Payloads stay on the server; publicState is an allowlist. */
import { daysBetween, isValidDateKey } from "./dates.ts";

export const WEIHNACHTS_START = "2026-12-07";
export const WEIHNACHTS_END = "2026-12-31";
export const WEIHNACHTS_YEAR = 2026;
export const QUESTIONS_PER_LEVEL = 5;
export const LEVELS = ["leicht", "mittel", "schwer"] as const;
export type WeihnachtsLevel = (typeof LEVELS)[number];

/** League points per correct answer. All three levels together cap at 100. */
export const POINTS_PER_CORRECT: Record<WeihnachtsLevel, number> = {
  leicht: 4,
  mittel: 6,
  schwer: 10,
};

export const MAX_LEVEL_POINTS: Record<WeihnachtsLevel, number> = {
  leicht: POINTS_PER_CORRECT.leicht * QUESTIONS_PER_LEVEL,
  mittel: POINTS_PER_CORRECT.mittel * QUESTIONS_PER_LEVEL,
  schwer: POINTS_PER_CORRECT.schwer * QUESTIONS_PER_LEVEL,
};

export const MAX_DAY_POINTS =
  MAX_LEVEL_POINTS.leicht + MAX_LEVEL_POINTS.mittel + MAX_LEVEL_POINTS.schwer;

export const LEVEL_LABEL: Record<WeihnachtsLevel, string> = {
  leicht: "Leicht",
  mittel: "Mittel",
  schwer: "Schwer",
};

export type WeihnachtsSource = { title: string; url: string };
export type WeihnachtsQuestion = {
  id: string;
  level: WeihnachtsLevel;
  prompt: string;
  options: string[];
  answerIndex: number;
  fact: string;
  sources: WeihnachtsSource[];
};

export type WeihnachtsPayload = {
  status: string;
  date: string;
  questions: WeihnachtsQuestion[];
};

export type WeihnachtsAnswer = { option: number; correct: boolean; delta: number };
export type WeihnachtsLevelState = {
  index: number;
  phase: "question" | "reveal" | "done";
  answers: WeihnachtsAnswer[];
};
export type WeihnachtsState = {
  current: WeihnachtsLevel | null;
  levels: Partial<Record<WeihnachtsLevel, WeihnachtsLevelState>>;
};

export type WeihnachtsAction =
  | { action: "select"; level: WeihnachtsLevel }
  | { action: "hub" }
  | { action: "answer"; level: WeihnachtsLevel; index: number; option: number }
  | { action: "next"; level: WeihnachtsLevel; index: number };

export const initialWeihnachtsState = (): WeihnachtsState => ({ current: null, levels: {} });

export function isWeihnachtsOpen(dateKey: string): boolean {
  return isValidDateKey(dateKey) && dateKey >= WEIHNACHTS_START && dateKey <= WEIHNACHTS_END;
}

/** 1 on 7 December, 25 on 31 December; null outside the window. */
export function weihnachtsRoundNumber(dateKey: string): number | null {
  if (!isWeihnachtsOpen(dateKey)) return null;
  return daysBetween(WEIHNACHTS_START, dateKey) + 1;
}

export function weihnachtsDates(): string[] {
  const out: string[] = [];
  const days = daysBetween(WEIHNACHTS_START, WEIHNACHTS_END) + 1;
  for (let i = 0; i < days; i++) {
    const [y, m, d] = WEIHNACHTS_START.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d + i));
    out.push(dt.toISOString().slice(0, 10));
  }
  return out;
}

export function questionsForLevel(payload: WeihnachtsPayload, level: WeihnachtsLevel): WeihnachtsQuestion[] {
  return payload.questions.filter((q) => q.level === level);
}

export function levelPoints(state: WeihnachtsLevelState | undefined): number {
  return state?.answers.reduce((sum, a) => sum + a.delta, 0) ?? 0;
}

export function weihnachtsTotal(state: WeihnachtsState): number {
  return LEVELS.reduce((sum, level) => sum + levelPoints(state.levels[level]), 0);
}

export function weihnachtsPoints(state: WeihnachtsState): number {
  return Math.min(MAX_DAY_POINTS, Math.max(0, weihnachtsTotal(state)));
}

export function levelComplete(state: WeihnachtsState, level: WeihnachtsLevel): boolean {
  const row = state.levels[level];
  return !!row && row.phase === "done" && row.answers.length === QUESTIONS_PER_LEVEL;
}

export function dayComplete(state: WeihnachtsState): boolean {
  return LEVELS.every((level) => levelComplete(state, level));
}

function emptyLevel(): WeihnachtsLevelState {
  return { index: 0, phase: "question", answers: [] };
}

export function advanceWeihnachts(state: WeihnachtsState, payload: WeihnachtsPayload, input: WeihnachtsAction): boolean {
  if (payload.questions.length !== LEVELS.length * QUESTIONS_PER_LEVEL) return false;
  for (const level of LEVELS) {
    if (questionsForLevel(payload, level).length !== QUESTIONS_PER_LEVEL) return false;
  }

  if (input.action === "hub") {
    if (state.current === null) return false;
    const row = state.levels[state.current];
    // A reveal must be confirmed with "next" first, so the current answer cannot be skipped.
    // Between questions (phase "question") the player may return to the level hub and resume later.
    if (row && row.phase === "reveal") return false;
    state.current = null;
    return true;
  }

  if (input.action === "select") {
    if (state.current !== null && state.current !== input.level) {
      const open = state.levels[state.current];
      if (open && open.phase !== "done" && open.answers.length > 0) return false;
    }
    if (levelComplete(state, input.level)) {
      state.current = input.level;
      return true;
    }
    if (!state.levels[input.level]) state.levels[input.level] = emptyLevel();
    state.current = input.level;
    return true;
  }

  const row = state.levels[input.level];
  if (!row || state.current !== input.level || input.index !== row.index) return false;
  const bank = questionsForLevel(payload, input.level);
  const q = bank[row.index];
  if (!q) return false;

  if (input.action === "next") {
    if (row.phase !== "reveal") return false;
    if (row.index === QUESTIONS_PER_LEVEL - 1) {
      row.phase = "done";
      state.current = null;
    } else {
      row.index++;
      row.phase = "question";
    }
    return true;
  }

  if (input.action !== "answer" || row.phase !== "question") return false;
  if (!Number.isInteger(input.option) || input.option < 0 || input.option >= q.options.length) return false;
  const correct = input.option === q.answerIndex;
  row.answers.push({
    option: input.option,
    correct,
    delta: correct ? POINTS_PER_CORRECT[input.level] : 0,
  });
  row.phase = "reveal";
  return true;
}

export function publicWeihnachtsState(state: WeihnachtsState, payload: WeihnachtsPayload) {
  const total = weihnachtsTotal(state);
  const points = weihnachtsPoints(state);
  const levels = Object.fromEntries(
    LEVELS.map((level) => {
      const row = state.levels[level];
      const done = levelComplete(state, level);
      return [
        level,
        {
          label: LEVEL_LABEL[level],
          pointsEach: POINTS_PER_CORRECT[level],
          maxPoints: MAX_LEVEL_POINTS[level],
          status: done ? "done" : row && (row.answers.length > 0 || state.current === level) ? "in_progress" : "open",
          answered: row?.answers.length ?? 0,
          correct: row?.answers.filter((a) => a.correct).length ?? 0,
          points: levelPoints(row),
        },
      ];
    }),
  ) as Record<WeihnachtsLevel, {
    label: string;
    pointsEach: number;
    maxPoints: number;
    status: "open" | "in_progress" | "done";
    answered: number;
    correct: number;
    points: number;
  }>;

  const currentLevel = state.current;
  const row = currentLevel ? state.levels[currentLevel] : undefined;
  const bank = currentLevel ? questionsForLevel(payload, currentLevel) : [];
  const q = currentLevel && row ? bank[row.index] : undefined;
  const revealed = !!row && row.phase !== "question";

  return {
    current: currentLevel,
    phase: row?.phase ?? "hub",
    index: row?.index ?? 0,
    total,
    points,
    complete: dayComplete(state),
    levels,
    question:
      currentLevel && q && row && row.phase !== "done"
        ? { level: currentLevel, prompt: q.prompt, options: q.options, category: LEVEL_LABEL[currentLevel] }
        : null,
    currentAnswers: (row?.answers ?? []).map((a) => ({ correct: a.correct, delta: a.delta, option: a.option })),
    reveal:
      currentLevel && q && revealed
        ? {
            answerIndex: q.answerIndex,
            option: row!.answers[row!.index]?.option ?? null,
            answer: q.options[q.answerIndex],
            fact: q.fact,
            sources: q.sources,
            delta: row!.answers[row!.index]?.delta ?? 0,
            correct: row!.answers[row!.index]?.correct ?? false,
          }
        : null,
    recap: LEVELS.flatMap((level) => {
      const levelState = state.levels[level];
      if (!levelComplete(state, level) || !levelState) return [];
      return questionsForLevel(payload, level).map((item, i) => ({
        level,
        prompt: item.prompt,
        answer: item.options[item.answerIndex],
        fact: item.fact,
        ...levelState.answers[i],
      }));
    }),
  };
}

export type WeihnachtsPublic = ReturnType<typeof publicWeihnachtsState>;
export type WeihnachtsResponse = WeihnachtsPublic & {
  ok: true;
  attemptId: string;
  date: string;
  number: number;
  ranked: boolean;
  userId: string | null;
  open: boolean;
};
