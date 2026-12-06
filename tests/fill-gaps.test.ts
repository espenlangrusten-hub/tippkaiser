import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";

const read = (...p: string[]) => readFileSync(path.join(process.cwd(), ...p), "utf8");

describe("--fill-gaps i schedule-kalenderen", () => {
  const schedule = read("scripts", "schedule.ts");
  const scheduler = read("src", "server", "puzzles", "scheduler.ts");

  it("tar --fill-gaps og --from uten å fjerne Weihnachts-Special", () => {
    expect(schedule).toMatch(/Usage:.*--fill-gaps/);
    expect(schedule).toContain("const fillGaps = args.includes(\"--fill-gaps\")");
    expect(schedule).toContain("extendSchedule(db, game, from, days, { fillGaps })");
    expect(schedule).toContain("buildWeihnachtsPuzzles");
    expect(schedule).toContain("scheduleWeihnachtsSpecial");
  });

  it("lar extendSchedule fylle manglende dager i [from, i dag] uten å slette dagens rad", () => {
    expect(scheduler).toContain("opts?: { fillGaps?: boolean }");
    expect(scheduler).toContain("iterateFrom");
    expect(scheduler).toMatch(/today's row is never deleted/);
    expect(scheduler).toContain("opts?.fillGaps && fromDate < startDate ? fromDate : startDate");
    expect(scheduler).toContain("for (let i = 0; i < days + lead; i++)");
    expect(scheduler).toContain("addDays(iterateFrom, i)");
  });

  it("kjøres ikke automatisk på push eller i Deploy, bare som valgfri input i Oppdater data", () => {
    const data = read(".github", "workflows", "data.yml");
    const deploy = read(".github", "workflows", "deploy.yml");
    expect(deploy).not.toMatch(/fill-gaps/);
    expect(data).toMatch(/inputs\.fill_gaps/);
    expect(data).toMatch(/inputs\.fill_gaps.*"true".*--fill-gaps/s);
    // Regular push/schedule runs must not pass the flag.
    expect(data).toMatch(/github\.event_name.*"workflow_dispatch"[\s\S]*fill_gaps/);
  });
});
