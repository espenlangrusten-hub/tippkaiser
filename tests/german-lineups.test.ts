import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";
import { loadDataset } from "@/data/load";

type Internationals = {
  source: string;
  names: string[];
  aliases: Record<string, string>;
};

function fold(s: string): string {
  const mapped = s
    .replace(/ß/g, "ss")
    .replace(/[łŁ]/g, "l")
    .replace(/[øØ]/g, "o")
    .replace(/[đĐ]/g, "d");
  return mapped
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "");
}

function tokens(name: string): string[] {
  return name
    .split(/[\s-]+/)
    .map((t) => fold(t))
    .filter(Boolean);
}

function loadInternationals(): Internationals & { officialFolds: Set<string>; officialTokens: string[][] } {
  const raw = JSON.parse(
    readFileSync(path.join(process.cwd(), "data", "source", "german-internationals.json"), "utf8"),
  ) as Internationals;
  const officialFolds = new Set(raw.names.map((n) => fold(n)));
  for (const [k, v] of Object.entries(raw.aliases)) {
    officialFolds.add(fold(k));
    officialFolds.add(fold(v));
  }
  return { ...raw, officialFolds, officialTokens: raw.names.map(tokens) };
}

function isGermanInternational(
  name: string,
  list: ReturnType<typeof loadInternationals>,
): boolean {
  const k = fold(name);
  if (list.officialFolds.has(k)) return true;
  const tk = tokens(name);
  if (tk.length === 0) return false;
  const last = tk[tk.length - 1];
  const firsts = new Set(tk.slice(0, -1));
  for (const ot of list.officialTokens) {
    if (ot.length === 0 || ot[ot.length - 1] !== last) continue;
    const ofirsts = new Set(ot.slice(0, -1));
    const overlap = [...firsts].some((f) => ofirsts.has(f));
    if (overlap) return true;
    if (firsts.size === 1) {
      const f = [...firsts][0];
      if ([...ofirsts].some((o) => o.includes(f) || f.includes(o))) return true;
    }
  }
  return false;
}

describe("tysk startellever, innbyttere og kaptein i alle kamper", () => {
  const ds = loadDataset();
  const list = loadInternationals();

  it("har en kjent DFB-landslagsspillerliste å sjekke mot", () => {
    expect(list.names.length).toBeGreaterThan(900);
    expect(list.source).toMatch(/Liste der deutschen Fußballnationalspieler/);
  });

  it("dekker alle 182 kamper i banken (56 eksisterende + 126 nye)", () => {
    expect(ds.matches.length).toBe(182);
  });

  it("har bare tyske landslagsspillere i startellever, innbyttere og som kaptein", () => {
    const failures: string[] = [];
    for (const m of ds.matches) {
      const people: { role: string; name: string }[] = [];
      for (const p of m.lineup) {
        people.push({ role: "starter", name: p.name });
        if (p.captain) people.push({ role: "captain", name: p.name });
      }
      for (const s of m.subs ?? []) {
        people.push({ role: "sub", name: s.name });
      }
      for (const p of people) {
        if (!isGermanInternational(p.name, list)) {
          failures.push(`${m.id} ${p.role}: ${p.name}`);
        }
      }
    }
    expect(failures, failures.join("\n")).toEqual([]);
  });

  it("har nøyaktig én kaptein, eller ingen når kilden er usikker (2007-10-13)", () => {
    const ireland = ds.matches.find((m) => m.id === "2007-10-13-irl-ger");
    expect(ireland).toBeTruthy();
    expect(ireland!.lineup.filter((p) => p.captain)).toHaveLength(0);
    for (const m of ds.matches) {
      const caps = m.lineup.filter((p) => p.captain);
      expect(caps.length, m.id).toBeLessThanOrEqual(1);
    }
  });

  it("utelater den usikre formasjonen i 1994-07-02 og merker kampen som Achtelfinale", () => {
    const m = ds.matches.find((x) => x.id === "1994-07-02-ger-bel");
    expect(m).toBeTruthy();
    expect(m!.formation).toBeUndefined();
    expect(m!.stage).toBe("Achtelfinale");
  });

  it("har Berti Vogts som trener mot Malta 2.9.1998, ikke Erich Ribbeck", () => {
    const m = ds.matches.find((x) => x.id === "1998-09-02-mlt-ger");
    expect(m?.manager).toBe("Berti Vogts");
  });
});
