/**
 * Generate puzzles from the database and extend the daily schedule.
 * Usage: tsx scripts/schedule.ts [--days 400] [--from YYYY-MM-DD] [--fill-gaps]
 */
import { buildGeniusPuzzles } from "../src/server/puzzles/trenerGenius";
import { eq, sql } from "drizzle-orm";
import { getDbHandle, schema as s } from "../src/server/db";
import { buildManglerXiPuzzles } from "../src/server/puzzles/manglerXi";
import { buildMaalloesPuzzles } from "../src/server/puzzles/maalloes";
import { buildFinnSpillerenPuzzles } from "../src/server/puzzles/finnSpilleren";
import { buildGullordetPuzzles } from "../src/server/puzzles/gullordet";
import { buildWeihnachtsPuzzles, scheduleWeihnachtsSpecial } from "../src/server/puzzles/weihnachtsSpecial";
import { extendSchedule, runwayFor } from "../src/server/puzzles/scheduler";
import { osloDateKey } from "../src/lib/dates";

const args = process.argv.slice(2);
const days = Number(args[args.indexOf("--days") + 1] || 400);
const from = args.includes("--from") ? args[args.indexOf("--from") + 1] : osloDateKey();
const fillGaps = args.includes("--fill-gaps");

const step = (msg: string) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${msg}`);

const handle = await getDbHandle();
const db = handle.db;
// A published round is the same puzzle and answers for everyone, even after a
// source correction or a new import. Apply those changes to future rounds only.
const published = new Set((await db.select({ id: s.schedule.puzzleId }).from(s.schedule)
  .where(sql`${s.schedule.date} <= ${osloDateKey()}`)).map((r) => r.id));

step("Reading matches and lineups…");
const mxi = await buildManglerXiPuzzles(db);
step(`Built ${mxi.length} Mangler XI puzzles. Reading club and honours data…`);
const mal = await buildMaalloesPuzzles(db);
const finn = await buildFinnSpillerenPuzzles(db);
const genius = buildGeniusPuzzles();
const gull = await buildGullordetPuzzles(db);
const weih = buildWeihnachtsPuzzles();
step(`Built ${genius.length} reviewed Trener Genius rounds, ${gull.length} Gullordet rounds and ${weih.length} Weihnachts-Special days.`);
step(`Built ${mal.length} Målløs and ${finn.length} Finn spilleren puzzles. Writing…`);
// Written 200 at a time: one statement per puzzle took over ten minutes once Trener
// Genius joined the pool, and pushed the data job past its timeout.
const rows = [...mxi, ...mal, ...finn, ...genius, ...gull, ...weih]
  .filter((p) => !published.has(p.id))
  .map((p) => ({ id: p.id, game: p.game, kind: p.kind, title: p.title, payload: p.payload as unknown as Record<string, unknown>, difficulty: p.difficulty, quality: p.quality, era: p.era, tags: p.tags, fingerprint: p.fingerprint, sourceRef: p.sourceRef }));
let upserts = 0;
for (let i = 0; i < rows.length; i += 200) {
  const batch = rows.slice(i, i + 200);
  await db
    .insert(s.puzzles)
    .values(batch)
    .onConflictDoUpdate({
      target: s.puzzles.id,
      set: {
        eligible: true,
        title: sql`excluded.title`,
        payload: sql`excluded.payload`,
        difficulty: sql`excluded.difficulty`,
        quality: sql`excluded.quality`,
        era: sql`excluded.era`,
        tags: sql`excluded.tags`,
        fingerprint: sql`excluded.fingerprint`,
        sourceRef: sql`excluded.source_ref`,
      },
    });
  upserts += batch.length;
  step(`  …${upserts} puzzles written`);
}

// Keep the private word → puzzle link outside puzzles.payload so the answer cannot
// leak through /today, /archive or the static client bundle.
const gullLinks = gull.map((p) => ({ puzzleId: p.id, wordId: Number(p.sourceRef) }));
for (let i = 0; i < gullLinks.length; i += 500) {
  await db
    .insert(s.gullordetPuzzleWords)
    .values(gullLinks.slice(i, i + 500))
    .onConflictDoUpdate({
      target: s.gullordetPuzzleWords.puzzleId,
      set: { wordId: sql`excluded.word_id` },
    });
}
// Puzzles whose source disappeared are disabled (never deleted: schedule history references them).
const known = new Set([...mxi, ...mal, ...finn, ...genius, ...gull, ...weih].map((p) => p.id).concat([...published]));
const existing = await db.select({ id: s.puzzles.id }).from(s.puzzles);
for (const e of existing) if (!known.has(e.id)) await db.update(s.puzzles).set({ eligible: false }).where(eq(s.puzzles.id, e.id));

console.log(`Puzzles: ${mxi.length} Mangler XI, ${mal.length} Målløs, ${finn.length} Finn spilleren, ${genius.length} Trener Genius, ${gull.length} Gullordet, ${weih.length} Weihnachts-Special (${upserts} upserted).`);
step("Scheduling days…");
for (const game of ["mangler-xi", "maalloes", "finn-spilleren", "trener-genius", "gullordet"] as const) {
  const r = await extendSchedule(db, game, from, days, { fillGaps });
  const runway = await runwayFor(db, game, osloDateKey());
  console.log(`${game}: +${r.added} scheduled from ${from}${r.exhaustedAt ? ` (exhausted at ${r.exhaustedAt})` : ""}; runway ${runway.remainingDays} days (${runway.eligiblePuzzles} eligible, ${runway.belowPolicy} below policy).`);
}
const weihSchedule = await scheduleWeihnachtsSpecial(db);
console.log(`weihnachts-special: ${weihSchedule.upserted} puzzles pinned to 7.–31.12.2026 (${weihSchedule.scheduled} schedule rows).`);
void sql;
await handle.close();
