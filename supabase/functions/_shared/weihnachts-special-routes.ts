import { sql } from "./db.ts";
import { currentUser } from "./auth.ts";
import { bad, json } from "./http.ts";
import { osloDateKey } from "./dates.ts";
import {
  advanceWeihnachts,
  dayComplete,
  initialWeihnachtsState,
  isWeihnachtsOpen,
  publicWeihnachtsState,
  weihnachtsPoints,
  weihnachtsTotal,
  type WeihnachtsLevel,
  type WeihnachtsPayload,
  type WeihnachtsState,
} from "./weihnachts-special.ts";

type Attempt = { id: string; puzzle_id: string; user_id: string | null; state: WeihnachtsState };
type Round = { id: string; date: string; number: number; payload: WeihnachtsPayload };
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const LEVELS = new Set(["leicht", "mittel", "schwer"]);
const isLevel = (value: unknown): value is WeihnachtsLevel => typeof value === "string" && LEVELS.has(value);

const response = (attempt: Attempt, round: Round) =>
  json({
    ok: true,
    open: true,
    attemptId: attempt.id,
    userId: attempt.user_id,
    date: round.date,
    number: round.number,
    ranked: !!attempt.user_id && round.date === osloDateKey(),
    ...publicWeihnachtsState(attempt.state, round.payload),
  });

export async function weihnachtsRoute(req: Request, action: string) {
  if (!["start", "select", "answer", "next", "hub"].includes(action)) return bad("bad request");
  const body = await req.json().catch(() => null);
  if (!body || typeof body !== "object") return bad("bad request");
  const user = await currentUser(req);
  if (req.headers.has("x-session-token") && !user) return bad("unauthorised", 401);
  const today = osloDateKey();
  if (!isWeihnachtsOpen(today)) return bad("closed", 404);
  if (action === "start") {
    const [round] = await sql()<Round[]>`select p.id,p.payload,s.date,s.number
      from tippkaiser.puzzles p join tippkaiser.schedule s on s.puzzle_id=p.id
      where s.game='weihnachts-special' and p.game='weihnachts-special' and p.enabled and s.date=${today}`;
    if (!round) return bad("no-round", 404);
    const resume = typeof body.attemptId === "string" && uuid.test(body.attemptId) ? body.attemptId : null;
    const existing = resume
      ? await sql()<Attempt[]>`select * from tippkaiser.weihnachts_attempts
        where id=${resume} and puzzle_id=${round.id} and user_id is not distinct from ${user?.id ?? null}`
      : [];
    let attempt = existing[0];
    if (!attempt) {
      const inserted = await sql()<Attempt[]>`insert into tippkaiser.weihnachts_attempts(id,puzzle_id,user_id,state)
        values(${crypto.randomUUID()},${round.id},${user?.id ?? null},${sql().json(initialWeihnachtsState())}::jsonb)
        on conflict(user_id,puzzle_id) do update set user_id=excluded.user_id returning *`;
      attempt = inserted[0];
    }
    return response(attempt, round);
  }
  if (typeof body.attemptId !== "string" || !uuid.test(body.attemptId)) return bad("bad request");
  if (action === "select" && !isLevel(body.level)) return bad("bad request");
  if ((action === "answer" || action === "next") && (!isLevel(body.level) || !Number.isInteger(body.index))) return bad("bad request");
  if (action === "answer" && !Number.isInteger(body.option)) return bad("bad request");
  return await sql().begin(async (tx) => {
    const [attempt] = await tx<Attempt[]>`select * from tippkaiser.weihnachts_attempts where id=${body.attemptId} for update`;
    if (!attempt || attempt.user_id !== (user?.id ?? null)) return bad("not-found", 404);
    const [round] = await tx<Round[]>`select p.id,p.payload,s.date,s.number from tippkaiser.puzzles p
      join tippkaiser.schedule s on s.puzzle_id=p.id where p.id=${attempt.puzzle_id}
      and p.game='weihnachts-special' and p.enabled and s.date<=${today}`;
    if (!round) return bad("not-found", 404);
    if (round.date !== today) return bad("day-changed", 409);
    const input =
      action === "hub" ? { action: "hub" as const }
      : action === "select" ? { action: "select" as const, level: body.level as WeihnachtsLevel }
      : action === "next" ? { action: "next" as const, level: body.level as WeihnachtsLevel, index: body.index as number }
      : { action: "answer" as const, level: body.level as WeihnachtsLevel, index: body.index as number, option: body.option as number };
    const changed = advanceWeihnachts(attempt.state, round.payload, input);
    if (changed) {
      await tx`update tippkaiser.weihnachts_attempts set state=${sql().json(attempt.state)}::jsonb where id=${attempt.id}`;
      if (attempt.user_id && (action === "next" || dayComplete(attempt.state))) {
        await tx`insert into tippkaiser.league_results(user_id,puzzle_id,game,date,raw_score,league_points,details)
          values(${attempt.user_id},${round.id},'weihnachts-special',${round.date},${weihnachtsTotal(attempt.state)},${weihnachtsPoints(attempt.state)},${sql().json({ levels: attempt.state.levels })}::jsonb)
          on conflict(user_id,puzzle_id) do update set raw_score=excluded.raw_score, league_points=excluded.league_points, details=excluded.details`;
      }
    }
    return response(attempt, round);
  });
}
