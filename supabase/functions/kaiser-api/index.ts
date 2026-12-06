/**
 * Quizkaiser game API.
 *
 * The static site on GitHub Pages has no server of its own, so this function is the
 * only place that ever sees puzzle answers. Everything it returns to the browser is
 * masked (word lengths, never letters) until a round is over.
 *
 * Routes (all under /api):
 *   GET  /today?game=          today's puzzle, masked
 *   GET  /puzzle?game=&nr=     one archived puzzle by its daily number, masked
 *   GET  /archive?game=&limit= list of past puzzles
 *   GET  /suggestions?kind=player&q= global name suggestions (never puzzle answers)
 *   POST /guess                evaluate one Mangler XI guess
 *   POST /reveal               reveal answers (give up / round over) or one hint letter
 *   POST /maalloes/answer      score a single Målløs answer
 *   POST /maalloes/submit      lock in five answers, return the full board
 *   POST /events               anonymous analytics
 *   POST /contact              contact form: stored, then emailed to the admin
 *   GET  /admin/overview       schedule + runway (requires x-admin-key)
 *   GET  /admin/stats          anonymous traffic and completion figures (requires x-admin-key)
 *   POST /admin/replace        swap the puzzle on a date (requires x-admin-key)
 *   POST /admin/enable         enable/disable a puzzle (requires x-admin-key)
 *   GET  /admin/messages       contact form inbox (requires x-admin-key)
 *   POST /report/daily         the 18:00 statistics email, once a day (see daily-report-routes.ts)
 *   GET  /admin/report         that email as it reads now (requires x-admin-key)
 *   POST /admin/report/send    send it now, for testing (requires x-admin-key)
 *   GET  /admin/users?q=       registered users, newest first (requires x-admin-key)
 *   POST /admin/users/update   change a user's username, name or email (requires x-admin-key)
 *   POST /admin/users/delete   delete a user; the username must be typed back (requires x-admin-key)
 */
import { env } from "../_shared/env.ts";
import { sql } from "../_shared/db.ts";
import { cors, json, bad } from "../_shared/http.ts";
import { maskManglerXi } from "../_shared/masking.ts";
import { evaluate } from "../_shared/guess.ts";
import { osloDateKey, addDays, isValidDateKey, monthStart, monthEnd, previousMonth } from "../_shared/dates.ts";
import { normalizeName } from "../_shared/names.ts";
import { ANSWERS_PER_GAME, resolveAnswer, scoreFor, zeroAnswerId, tierThresholds, tierFor, finalTotal } from "../_shared/maalloes.ts";
import { createUser, currentUser, loginUser, logoutUser } from "../_shared/auth.ts";
import { profileRoute } from "../_shared/profile-routes.ts";
import { friendLeagueRoute } from "../_shared/friend-league-routes.ts";
import { advanceXi, xiScore, type XiHint, type XiState } from "../_shared/league.ts";
import { geniusRoute } from "../_shared/trener-genius-routes.ts";
import { weihnachtsRoute } from "../_shared/weihnachts-special-routes.ts";
import { finnRoute } from "../_shared/finn.ts";
import { gullordetRoute } from "../_shared/gullordet-routes.ts";
import { contactInbox, contactRoute } from "../_shared/contact-routes.ts";
import { adminReportPreview, adminReportSend, dailyReportRoute } from "../_shared/daily-report-routes.ts";
import { adminUserDelete, adminUsers, adminUserUpdate } from "../_shared/admin-user-routes.ts";
import type { ManglerXiPayload, MaalloesPayload, FinnSpillerenPayload } from "../_shared/types.ts";

const GAMES = ["mangler-xi", "maalloes", "finn-spilleren", "trener-genius", "gullordet", "weihnachts-special"] as const;
type Game = (typeof GAMES)[number];
const isGame = (g: string | null): g is Game => !!g && (GAMES as readonly string[]).includes(g);

type ScheduledRow = { date: string; number: number; puzzle_id: string; title: string; payload: unknown; enabled: boolean };

async function scheduled(game: Game, where: { date?: string; number?: number }) {
  const db = sql();
  const rows = where.date
    ? await db<ScheduledRow[]>`
        select s.date, s.number, case when s.game = 'finn-spilleren' then 'finn-' || md5(s.puzzle_id) else s.puzzle_id end as puzzle_id, p.title, p.payload, p.enabled
        from tippkaiser.schedule s join tippkaiser.puzzles p on p.id = s.puzzle_id
        where s.game = ${game} and s.date = ${where.date}`
    : await db<ScheduledRow[]>`
        select s.date, s.number, case when s.game = 'finn-spilleren' then 'finn-' || md5(s.puzzle_id) else s.puzzle_id end as puzzle_id, p.title, p.payload, p.enabled
        from tippkaiser.schedule s join tippkaiser.puzzles p on p.id = s.puzzle_id
        where s.game = ${game} and s.number = ${where.number!}`;
  const r = rows[0];
  if (!r || !r.enabled) return null;
  if (r.date > osloDateKey()) return null; // future puzzles are never served
  return r;
}

function present(game: Game, r: ScheduledRow) {
  const today = osloDateKey();
  const isArchive = r.date !== today;
  if (game === "mangler-xi") {
    return { game, isArchive, today, puzzle: maskManglerXi({ puzzleId: r.puzzle_id, number: r.number, date: r.date, title: r.title, payload: r.payload as ManglerXiPayload }) };
  }
  if (game === "finn-spilleren") {
    const pl = r.payload as FinnSpillerenPayload;
    return {
      game,
      isArchive,
      today,
      puzzle: { puzzleId: r.puzzle_id, number: r.number, date: r.date, title: r.title, role: pl.role, hintCount: pl.hints.length, status: pl.status },
    };
  }
  if (game === "trener-genius") return { game, isArchive, today, puzzle: { number: r.number, date: r.date, title: "Trener Genius", questionCount: 4 } };
  if (game === "gullordet") return { game, isArchive, today, puzzle: { number: r.number, date: r.date, title: "Gullordet", wordLength: 5 } };
  if (game === "weihnachts-special") return { game, isArchive, today, puzzle: { number: r.number, date: r.date, title: "Weihnachts-Special", questionCount: 15, levels: ["leicht", "mittel", "schwer"] } };
  const pl = r.payload as MaalloesPayload;
  return {
    game,
    isArchive,
    today,
    puzzle: {
      puzzleId: r.puzzle_id,
      number: r.number,
      date: r.date,
      question: pl.question,
      intro: pl.intro,
      category: pl.category,
      answerKind: pl.answerKind,
      answerCount: pl.answers.length,
      status: pl.status,
    },
  };
}

async function updateMxiProgress(userId: string, puzzleId: string, index: number | null, solved: boolean, finishNow = false, hint: XiHint = false) {
  return await sql().begin(async (tx) => {
    const initial: XiState = { attempts: Array(11).fill(0), solved: Array(11).fill(false) };
    await tx`insert into tippkaiser.game_progress (user_id,puzzle_id,game,state)
      values (${userId},${puzzleId},'mangler-xi',${sql().json(initial)}::jsonb) on conflict do nothing`;
    const [row] = await tx<{ state: XiState }[]>`select state from tippkaiser.game_progress
      where user_id=${userId} and puzzle_id=${puzzleId} for update`;
    if (!advanceXi(row.state, index, solved, finishNow, hint)) return false;
    await tx`update tippkaiser.game_progress set state=${sql().json(row.state)}::jsonb,updated_at=now()
      where user_id=${userId} and puzzle_id=${puzzleId}`;
    if (row.state.finished) {
      const score = xiScore(row.state);
      await tx`insert into tippkaiser.league_results (user_id,puzzle_id,game,date,raw_score,league_points,details)
        select ${userId},puzzle_id,game,date,${score.raw},${score.points},${sql().json(score)}::jsonb
        from tippkaiser.schedule where puzzle_id=${puzzleId} and game='mangler-xi' and date=${osloDateKey()}
        on conflict (user_id,puzzle_id) do nothing`;
    }
    return true;
  });
}

type LeagueRow = { rank: number; username: string; avatar_id: number | null; points: number; played: number; maalloes_total: number; xi_solved: number; finn_points: number };

/** One league table over a date range, ranked the one way the site ranks everywhere. */
async function leagueTable(from: string, to: string, username: string | null, limit: number) {
  const [board] = await sql()<{ rows: LeagueRow[]; me: LeagueRow | null; registered: number }[]>`
    with totals as (
      select u.username, u.avatar_id,
             sum(r.league_points)::int as points,
             count(r.id)::int as played,
             coalesce(sum(r.raw_score) filter (where r.game = 'maalloes'), 0)::int as maalloes_total,
             coalesce(sum((r.details->>'found')::int) filter (where r.game = 'mangler-xi'), 0)::int as xi_solved,
             coalesce(sum(r.raw_score) filter (where r.game = 'finn-spilleren'), 0)::int as finn_points
      from tippkaiser.users u join tippkaiser.league_results r on r.user_id = u.id
      where r.date between ${from} and ${to}
      group by u.id, u.username, u.avatar_id
    ), ranked as (
      select (row_number() over (order by points desc, played desc, maalloes_total asc, username asc))::int as rank, totals.*
      from totals
    )
    select coalesce((select jsonb_agg(to_jsonb(r) order by rank) from ranked r where rank <= ${limit}), '[]'::jsonb) as rows,
           (select to_jsonb(r) from ranked r where username = ${username}) as me,
           (select count(*)::int from tippkaiser.users) as registered`;
  return board;
}

async function payloadFor(puzzleId: string, game: Game) {
  const rows = await sql()<{ payload: unknown; game: string }[]>`
    select p.payload, p.game from tippkaiser.puzzles p
    join tippkaiser.schedule s on s.puzzle_id = p.id and s.game = p.game
    where p.id = ${puzzleId} and p.enabled and s.date <= ${osloDateKey()}`;
  if (!rows[0] || rows[0].game !== game) return null;
  return rows[0].payload;
}

async function counts(puzzleId: string) {
  const db = sql();
  const rows = await db<{ answer_id: string; count: number }[]>`
    select answer_id, count from tippkaiser.maalloes_answer_counts where puzzle_id = ${puzzleId}`;
  const stats = await db<{ respondents: number }[]>`
    select respondents from tippkaiser.puzzle_stats where puzzle_id = ${puzzleId}`;
  return { counts: new Map(rows.map((r) => [r.answer_id, Number(r.count)])), respondents: Number(stats[0]?.respondents ?? 0) };
}

async function visitorHash(req: Request, day: string) {
  const ip = req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() ?? "0.0.0.0";
  const ua = req.headers.get("user-agent") ?? "";
  const salt = env("ANALYTICS_SALT") ?? "dev-salt";
  const buf = new TextEncoder().encode(`${salt}|${day}|${ip}|${ua}`);
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, 24);
}

const adminOk = (req: Request) => {
  const key = env("ADMIN_KEY");
  return !!key && key.length >= 16 && req.headers.get("x-admin-key") === key;
};

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  const url = new URL(req.url);
  // The first path segment is the function's name: "kaiser-api" on Supabase, "api" locally.
  const route = url.pathname.replace(/^\/[^/]+/, "").replace(/\/$/, "") || "/";
  const q = url.searchParams;

  try {
    const profileResponse = await profileRoute(req, route);
    if (profileResponse) return profileResponse;

    const friendLeagueResponse = await friendLeagueRoute(req, route, q);
    if (friendLeagueResponse) return friendLeagueResponse;

    if (req.method === "POST" && route === "/auth/register") {
      const body = (await req.json().catch(() => ({}))) as { username?: string; password?: string };
      if (typeof body.username !== "string" || typeof body.password !== "string") return bad("bad request");
      const day = osloDateKey();
      const visitor = await visitorHash(req, day);
      const recent = await sql()<{ count: number }[]>`select count(*)::int as count from tippkaiser.events where visitor = ${visitor} and name = 'auth_attempt' and ts > now() - interval '15 minutes'`;
      if (Number(recent[0]?.count ?? 0) >= 12) return json({ ok: false, error: "rate-limit" }, 429);
      await sql()`insert into tippkaiser.events (day, name, visitor, props) values (${day}, 'auth_attempt', ${visitor}, '{}'::jsonb)`;
      const result = await createUser(body.username, body.password);
      return json(result, result.ok ? 200 : result.error === "taken" ? 409 : 400);
    }

    if (req.method === "POST" && route === "/auth/login") {
      const body = (await req.json().catch(() => ({}))) as { username?: string; password?: string };
      if (typeof body.username !== "string" || typeof body.password !== "string") return bad("bad request");
      const day = osloDateKey();
      const visitor = await visitorHash(req, day);
      const recent = await sql()<{ count: number }[]>`select count(*)::int as count from tippkaiser.events where visitor = ${visitor} and name = 'auth_attempt' and ts > now() - interval '15 minutes'`;
      if (Number(recent[0]?.count ?? 0) >= 12) return json({ ok: false, error: "rate-limit" }, 429);
      await sql()`insert into tippkaiser.events (day, name, visitor, props) values (${day}, 'auth_attempt', ${visitor}, '{}'::jsonb)`;
      const result = await loginUser(body.username, body.password);
      return json(result, result.ok ? 200 : 401);
    }

    if (req.method === "GET" && route === "/auth/me") {
      const user = await currentUser(req);
      return user ? json({ ok: true, user }) : json({ ok: false, error: "unauthorised" }, 401);
    }

    if (req.method === "POST" && route === "/auth/logout") {
      await logoutUser(req);
      return json({ ok: true });
    }

    if (req.method === "GET" && route === "/leaderboard") {
      // Månedens Tippetupp: the table runs from the first of the Oslo calendar month and
      // starts from nothing on the first day of the next. Nothing is stored or closed at
      // midnight - there is no scheduler to do it - so last month's winner is simply
      // read back from last month's results. League results are never rewritten after
      // the day they are played, which is what makes that reading stable.
      const to = osloDateKey();
      const from = monthStart(to);
      const last = previousMonth(to);
      const user = await currentUser(req);
      const board = await leagueTable(from, to, user?.username ?? null, 100);
      const previous = await leagueTable(last.from, last.to, null, 1);
      const top = previous.rows[0];
      return json({
        ok: true, from, to,
        month: { from, to, end: monthEnd(to) },
        // Whoever the table itself put first: a tie on points is broken exactly as it was
        // on screen all month (more days played, then lower Målløs total), so the gold
        // name never disagrees with the row that sat at number one.
        champion: top ? { month: last.from.slice(0, 7), username: top.username, points: top.points, played: top.played } : null,
        ...board,
      }, 200, { "cache-control": "private, no-store" });
    }

    if (req.method === "GET" && route === "/today") {
      const game = q.get("game");
      if (!isGame(game)) return bad("unknown game");
      const r = await scheduled(game, { date: osloDateKey() });
      if (!r) return json({ ok: true, game, today: osloDateKey(), puzzle: null }, 200, { "cache-control": "public, max-age=60" });
      return json({ ok: true, ...present(game, r) }, 200, { "cache-control": "public, max-age=60" });
    }

    if (req.method === "GET" && route === "/puzzle") {
      const game = q.get("game");
      const nr = Number(q.get("nr"));
      if (!isGame(game) || !Number.isInteger(nr) || nr < 1) return bad("bad request");
      const r = await scheduled(game, { number: nr });
      if (!r) return json({ ok: false, error: "not-found" }, 404);
      return json({ ok: true, ...present(game, r) }, 200, { "cache-control": "public, max-age=300" });
    }

    if (req.method === "GET" && route === "/suggestions") {
      const kind = q.get("kind");
      const raw = q.get("q") ?? "";
      const term = normalizeName(raw).slice(0, 40);
      if (kind !== "player" && kind !== "club") return json({ ok: true, suggestions: [] });
      // Player lookup deliberately mirrors PlayFootball's surname-first interaction:
      // one surname letter opens the global player register, then every extra letter
      // narrows it. The list is global rather than puzzle-scoped so autocomplete never
      // leaks today's valid answers.
      const minLength = kind === "player" ? 1 : 2;
      if (term.length < minLength) return json({ ok: true, suggestions: [] });
      const prefix = `${term}%`;
      const contains = `%${term}%`;
      // Clubs get the same spelling help as before. Club aliases live in jsonb rather
      // than their own table, hence the unnest and explicit normalisation.
      const suggestions = kind === "club"
        ? await sql()<{ id: string; label: string; surname?: string }[]>`
            select c.id, c.name as label
            from tippkaiser.clubs c,
                 lateral (select unnest(array[c.name, c.full_name] || array(select jsonb_array_elements_text(c.aliases))) as alias) a
            where lower(regexp_replace(translate(a.alias, 'ÆØÅæøéèêáàâóòôüúùíìî', 'AOAaoeeeaaaooouuuiii'), '[^a-zA-Z0-9 ]', '', 'g')) like ${contains}
            group by c.id, c.name
            order by min(case when lower(regexp_replace(translate(a.alias, 'ÆØÅæøéèêáàâóòôüúùíìî', 'AOAaoeeeaaaooouuuiii'), '[^a-zA-Z0-9 ]', '', 'g')) like ${prefix} then 0 else 1 end), c.name
            limit 8`
        : await sql()<{ id: string; label: string; surname: string }[]>`
            select p.id, p.display_name as label, p.surname
            from tippkaiser.player_aliases a
            join tippkaiser.players p on p.id = a.player_id
            where a.kind = 'surname' and a.normalized like ${prefix}
            group by p.id, p.display_name, p.surname
            order by min(a.normalized), p.display_name
            limit 50`;
      return json({ ok: true, suggestions }, 200, { "cache-control": "public, max-age=300" });
    }

    if (req.method === "GET" && route === "/archive") {
      const game = q.get("game");
      if (!isGame(game)) return bad("unknown game");
      const limit = Math.min(100, Math.max(1, Number(q.get("limit") ?? 40)));
      const before = q.get("before");
      const upTo = before && isValidDateKey(before) ? addDays(before, -1) : addDays(osloDateKey(), -1);
      const rows = await sql()<{ date: string; number: number; title: string; difficulty: number }[]>`
        select s.date, s.number, p.title, p.difficulty
        from tippkaiser.schedule s join tippkaiser.puzzles p on p.id = s.puzzle_id
        where s.game = ${game} and s.date <= ${upTo} and p.enabled
        order by s.date desc limit ${limit}`;
      return json({ ok: true, rows }, 200, { "cache-control": "public, max-age=300" });
    }

    if (req.method === "POST" && route === "/guess") {
      const body = await req.json().catch(() => null);
      const { puzzleId, index, guess } = (body ?? {}) as { puzzleId?: string; index?: number; guess?: string };
      if (typeof puzzleId !== "string" || typeof index !== "number" || typeof guess !== "string" || guess.length > 40) return bad("bad request");
      const payload = (await payloadFor(puzzleId, "mangler-xi")) as ManglerXiPayload | null;
      if (!payload) return json({ ok: false, error: "not-found" }, 404);
      const result = evaluate(payload, index, guess);
      const user = await currentUser(req);
      if (user && result.ok && !await updateMxiProgress(user.id, puzzleId, index, !!result.solved)) return bad("finished", 409);
      return json(result);
    }

    if (req.method === "POST" && route === "/reveal") {
      const body = await req.json().catch(() => null);
      const { puzzleId, index, hint, kind, n } = (body ?? {}) as
        { puzzleId?: string; index?: number; hint?: boolean; kind?: string; n?: number };
      if (typeof puzzleId !== "string") return bad("bad request");
      const payload = (await payloadFor(puzzleId, "mangler-xi")) as ManglerXiPayload | null;
      if (!payload) return json({ ok: false, error: "not-found" }, 404);
      // A hint request that names nobody is a bad request, not a surrender. Falling
      // through to the branch below handed back all eleven answers and, for a signed-in
      // player, closed the round - from a typo in an index.
      if (hint && (typeof index !== "number" || !payload.players[index])) return bad("bad request");
      if (hint && typeof index === "number" && payload.players[index]) {
        const player = payload.players[index];
        // One fact per request, never the list. Handing over every fact at once would
        // sell the whole sheet for the price of a single guess to anyone who opens the
        // network tab, and the guess is what the hint is supposed to cost.
        if (kind === "fact") {
          const at = typeof n === "number" && n >= 0 ? Math.floor(n) : 0;
          const fact = player.facts?.[at];
          // Nothing left to tell: no fact, and no guess spent for it.
          if (!fact) return json({ ok: true, fact: null, remaining: 0 });
          const user = await currentUser(req);
          if (user && !await updateMxiProgress(user.id, puzzleId, index, false, false, "fact")) return bad("finished", 409);
          return json({ ok: true, fact, remaining: Math.max(0, (player.facts?.length ?? 0) - at - 1) });
        }
        const user = await currentUser(req);
        if (user && !await updateMxiProgress(user.id, puzzleId, index, false, false, "letter")) return bad("finished", 409);
        return json({ ok: true, letter: player.answer[0] });
      }
      const user = await currentUser(req);
      if (user) await updateMxiProgress(user.id, puzzleId, null, false, true);
      return json({ ok: true, players: payload.players.map((p) => ({ name: p.displayName, answer: p.answer })), notes: payload.notes });
    }

    if (req.method === "POST" && route === "/maalloes/answer") {
      const body = await req.json().catch(() => null);
      const { puzzleId, text } = (body ?? {}) as { puzzleId?: string; text?: string };
      if (typeof puzzleId !== "string" || typeof text !== "string" || text.length > 80) return bad("bad request");
      const payload = (await payloadFor(puzzleId, "maalloes")) as MaalloesPayload | null;
      if (!payload) return json({ ok: false, error: "not-found" }, 404);
      // Compatibility endpoint: never disclose whether an unsubmitted answer is valid.
      return json({ ok: true, pending: true });
    }

    if (req.method === "POST" && route === "/maalloes/submit") {
      const body = await req.json().catch(() => null);
      const { puzzleId, answers } = (body ?? {}) as { puzzleId?: string; answers?: { id: string | null; text: string }[] };
      if (
        typeof puzzleId !== "string" ||
        !Array.isArray(answers) ||
        answers.length !== ANSWERS_PER_GAME ||
        answers.some((answer) => !answer || typeof answer.text !== "string" || answer.text.length > 80)
      )
        return bad("bad request");
      const payload = (await payloadFor(puzzleId, "maalloes")) as MaalloesPayload | null;
      if (!payload) return json({ ok: false, error: "not-found" }, 404);
      // Resolve the submitted text again on the server. Client-supplied ids are only
      // UI state and must not be able to poison the crowd counts.
      const seen = new Set<string>();
      const resolved = answers.map((submitted) => {
        const answer = resolveAnswer(payload, submitted.text);
        if (!answer || seen.has(answer.id)) return null;
        seen.add(answer.id);
        return answer;
      });
      const valid = resolved.filter((answer): answer is NonNullable<typeof answer> => !!answer);
      const db = sql();
      // Crowd counts are displayed for interest; the published prior fixes the score.
      const { counts: previousCounts, respondents: previousRespondents } = await counts(puzzleId);
      const board = payload.answers
        .map((a) => ({ id: a.id, label: a.label, fact: a.fact ?? null, score: scoreFor(a, zeroAnswerId(payload.answers)), count: previousCounts.get(a.id) ?? 0 }))
        .sort((x, y) => x.score - y.score || x.label.localeCompare(y.label));
      const scores = resolved.map((answer) => (answer ? (board.find((b) => b.id === answer.id)?.score ?? 100) : 100));
      const thresholds = tierThresholds(board.map((b) => b.score));
      const { total, shield, dropped } = finalTotal(scores);
      const chosen = new Set(valid.map((answer) => answer.id));
      const boardAfter = board.map((answer) => ({ ...answer, count: answer.count + (chosen.has(answer.id) ? 1 : 0) }));
      const response = { ok: true, resolved: resolved.map((a) => a ? { id: a.id, label: a.label, fact: a.fact ?? null } : null), scores, total, shield, dropped, tier: tierFor(total, thresholds), thresholds, board: boardAfter, respondents: previousRespondents + 1, explanation: payload.explanation };
      const user = await currentUser(req);
      if (req.headers.has("x-session-token") && !user) return bad("unauthorised", 401);
      const saved = await db.begin(async (tx) => {
        if (user) {
          await tx`insert into tippkaiser.game_progress(user_id,puzzle_id,game,state)
            values(${user.id},${puzzleId},'maalloes','{}'::jsonb) on conflict do nothing`;
          const [row] = await tx<{state: {final?: typeof response}}[]>`select state from tippkaiser.game_progress
            where user_id=${user.id} and puzzle_id=${puzzleId} for update`;
          if (row.state.final) return row.state.final;
          await tx`update tippkaiser.game_progress set state=${sql().json({final:response})}::jsonb,updated_at=now()
            where user_id=${user.id} and puzzle_id=${puzzleId}`;
          await tx`insert into tippkaiser.league_results(user_id,puzzle_id,game,date,raw_score,league_points,details)
            select ${user.id},puzzle_id,game,date,${total},${100-Math.round(total/5)},${sql().json({scores,shield,dropped})}::jsonb
            from tippkaiser.schedule where puzzle_id=${puzzleId} and game='maalloes' and date=${osloDateKey()}
            on conflict(user_id,puzzle_id) do nothing`;
        }
        for (const answer of valid) {
          await tx`insert into tippkaiser.maalloes_answer_counts (puzzle_id, answer_id, count) values (${puzzleId}, ${answer.id}, 1)
                   on conflict (puzzle_id, answer_id) do update set count = tippkaiser.maalloes_answer_counts.count + 1`;
        }
        await tx`insert into tippkaiser.puzzle_stats (puzzle_id, respondents, completions) values (${puzzleId}, 1, 1)
                 on conflict (puzzle_id) do update set respondents = tippkaiser.puzzle_stats.respondents + 1, completions = tippkaiser.puzzle_stats.completions + 1`;
        return response;
      });
      return json(saved);
    }

    if (req.method === "POST" && route.startsWith("/trener-genius/")) return geniusRoute(req, route.split("/").at(-1)!);
    if (req.method === "POST" && route.startsWith("/weihnachts-special/")) return weihnachtsRoute(req, route.split("/").at(-1)!);
    if (req.method === "POST" && route.startsWith("/finn-spilleren/")) return finnRoute(req, route.split("/").at(-1)!);
    if (req.method === "POST" && route.startsWith("/gullordet/")) return gullordetRoute(req, route.split("/").at(-1)!);


    if (req.method === "POST" && route === "/events") {
      const body = await req.json().catch(() => null);
      const e = (body ?? {}) as { name?: string; game?: string; puzzleId?: string; archive?: boolean; isNew?: boolean; path?: string };
      const allowed = ["page_view", "game_start", "game_complete", "game_give_up", "share", "archive_open", "second_game_click", "ad_impression"];
      if (!e.name || !allowed.includes(e.name)) return bad("bad event");
      const day = osloDateKey();
      try {
        await sql()`insert into tippkaiser.events (day, name, game, puzzle_id, visitor, is_new, archive, props)
          values (${day}, ${e.name}, ${e.game ?? null}, ${e.puzzleId ?? null}, ${await visitorHash(req, day)}, ${!!e.isNew}, ${!!e.archive}, ${sql().json({ path: e.path ?? null })}::jsonb)`;
      } catch {
        // Analytics must never break the game.
      }
      return json({ ok: true });
    }

    if (req.method === "POST" && route === "/contact") {
      return await contactRoute(req, await visitorHash(req, osloDateKey()));
    }

    if (req.method === "POST" && route === "/report/daily") return await dailyReportRoute();

    if (route.startsWith("/admin")) {
      if (!adminOk(req)) return json({ ok: false, error: "unauthorised" }, 401);
      if (req.method === "GET" && route === "/admin/messages") return await contactInbox();
      if (req.method === "GET" && route === "/admin/report") return await adminReportPreview();
      if (req.method === "POST" && route === "/admin/report/send") return await adminReportSend();
      if (req.method === "GET" && route === "/admin/users") return await adminUsers(url);
      if (req.method === "POST" && route === "/admin/users/update") return await adminUserUpdate(req);
      if (req.method === "POST" && route === "/admin/users/delete") return await adminUserDelete(req);
      const db = sql();
      const today = osloDateKey();

      if (req.method === "GET" && route === "/admin/overview") {
        const game = q.get("game");
        if (!isGame(game)) return bad("unknown game");
        const rows = await db<{ date: string; number: number; puzzle_id: string; title: string; locked: boolean; enabled: boolean; difficulty: number }[]>`
          select s.date, s.number, s.puzzle_id, p.title, s.locked, p.enabled, p.difficulty
          from tippkaiser.schedule s join tippkaiser.puzzles p on p.id = s.puzzle_id
          where s.game = ${game} and s.date >= ${addDays(today, -3)} order by s.date asc limit 60`;
        const runway = await db<{ eligible: number; scheduled_future: number; unused: number }[]>`
          select
            (select count(*) from tippkaiser.puzzles where game = ${game} and enabled and eligible) as eligible,
            (select count(*) from tippkaiser.schedule where game = ${game} and date > ${today}) as scheduled_future,
            (select count(*) from tippkaiser.puzzles p where p.game = ${game} and p.enabled and p.eligible
               and not exists (select 1 from tippkaiser.schedule s where s.puzzle_id = p.id)) as unused`;
        return json({ ok: true, today, rows, runway: runway[0] });
      }

      if (req.method === "GET" && route === "/admin/stats") {
        const requestedDays = Number(q.get("days") ?? 30);
        const days = Number.isInteger(requestedDays) ? Math.min(120, Math.max(7, requestedDays)) : 30;
        const from = addDays(today, -(days - 1));
        // Sequential on purpose: the function holds one pooled connection, so a burst
        // of concurrent queries would stall behind Supabase's transaction pooler.
        const daily = await db<{ day: string; page_views: number; visitors: number; starts: number; completes: number; new_visitors: number; xi_players: number; maalloes_players: number; finn_players: number }[]>`
          with activity as (select * from tippkaiser.events where day between ${from} and ${today} and coalesce(props->>'path','') not like '%/admin%'),
          calendar as (select to_char(d,'YYYY-MM-DD') as day from generate_series(${from}::date,${today}::date,interval '1 day') d)
          select c.day,
                 count(*) filter (where name = 'page_view')                        as page_views,
                 count(distinct visitor)                                           as visitors,
                 count(*) filter (where name = 'game_start')                       as starts,
                 count(*) filter (where name = 'game_complete')                    as completes,
                 count(distinct visitor) filter (where is_new)                     as new_visitors,
                 count(distinct visitor) filter (where name='game_start' and game='mangler-xi') as xi_players,
                 count(distinct visitor) filter (where name='game_start' and game='maalloes') as maalloes_players,
                 count(distinct visitor) filter (where name='game_start' and game='finn-spilleren') as finn_players
          from calendar c left join activity e on e.day=c.day group by c.day order by c.day desc`;
        const games = await db<{ game: string; starts: number; completes: number; give_ups: number; archive: number; player_days: number; today_players: number }[]>`
          select game,
                 count(*) filter (where name = 'game_start')                       as starts,
                 count(*) filter (where name = 'game_complete')                    as completes,
                 count(*) filter (where name = 'game_give_up')                     as give_ups,
                 count(*) filter (where archive and name = 'game_start')           as archive,
                 count(distinct (day,visitor)) filter (where name='game_start' and visitor is not null) as player_days,
                 count(distinct visitor) filter (where name='game_start' and day=${today}) as today_players
          from tippkaiser.events where game is not null and day between ${from} and ${today} and coalesce(props->>'path','') not like '%/admin%' group by game order by game`;
        const totals = await db<{ page_views: number; starts: number; completes: number; shares: number; first_day: string | null; last_day: string | null }[]>`
          select count(*) filter (where name = 'page_view')                        as page_views,
                 count(*) filter (where name = 'game_start')                       as starts,
                 count(*) filter (where name = 'game_complete')                    as completes,
                 count(*) filter (where name = 'share')                            as shares,
                 min(day) as first_day, max(day) as last_day
          from tippkaiser.events where day between ${from} and ${today} and coalesce(props->>'path','') not like '%/admin%'`;
        const visitorDays = daily.reduce((n, d) => n + Number(d.visitors), 0);
        return json({ ok: true, from, today, daily, games, visitorDays, todayVisitors: Number(daily[0]?.visitors ?? 0), totals: totals[0] });
      }

      if (req.method === "POST" && route === "/admin/replace") {
        const { game, date } = (await req.json().catch(() => ({}))) as { game?: string; date?: string };
        if (!isGame(game ?? null) || !date || !isValidDateKey(date) || date <= today) return bad("bad request");
        const cand = await db<{ id: string }[]>`
          select p.id from tippkaiser.puzzles p
          where p.game = ${game!} and p.enabled and p.eligible
            and not exists (select 1 from tippkaiser.schedule s where s.puzzle_id = p.id)
          order by p.quality desc limit 1`;
        if (!cand[0]) return json({ ok: false, error: "no-spare-puzzle" }, 409);
        await db`update tippkaiser.schedule set puzzle_id = ${cand[0].id}, locked = true where game = ${game!} and date = ${date}`;
        await db`insert into tippkaiser.admin_audit (action, details) values ('replace_scheduled', ${sql().json({ game, date, to: cand[0].id })}::jsonb)`;
        return json({ ok: true, puzzleId: cand[0].id });
      }

      if (req.method === "POST" && route === "/admin/enable") {
        const { puzzleId, enabled } = (await req.json().catch(() => ({}))) as { puzzleId?: string; enabled?: boolean };
        if (typeof puzzleId !== "string" || typeof enabled !== "boolean") return bad("bad request");
        await db`update tippkaiser.puzzles set enabled = ${enabled} where id = ${puzzleId}`;
        await db`insert into tippkaiser.admin_audit (action, details) values ('puzzle_enabled', ${sql().json({ puzzleId, enabled })}::jsonb)`;
        return json({ ok: true });
      }
    }

    return json({ ok: false, error: "not-found" }, 404);
  } catch (err) {
    console.error(err);
    return json({ ok: false, error: "server-error" }, 500);
  }
});
