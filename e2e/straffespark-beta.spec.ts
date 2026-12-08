import { test, expect } from "@playwright/test";

test("daily Elfmeter plays exactly five questions and restarts the same daily round", async ({ page }) => {
  await page.goto("/straffespark/");
  // The badge reads "Runde des Tages", but "Weihnachtsrunde" from 7 to 31 December (useWeihnachtsSeason).
  await expect(page.getByText(/^(Runde des Tages|Weihnachtsrunde)$/)).toBeVisible();
  await expect(page.getByText(/Dieselbe Frage kommt frühestens nach 100 Tagen wieder/)).toBeVisible();

  const prompts: string[] = [];
  for (let i = 0; i < 5; i++) {
    await expect(page.getByText(new RegExp(`Frage ${i + 1} von 5`))).toBeVisible();
    const prompt = ((await page.getByRole("heading", { level: 2 }).textContent()) ?? "").trim();
    expect(prompt.length).toBeGreaterThan(0);
    prompts.push(prompt);

    await expect(page.getByLabel("Deine Antwort")).toHaveCount(1);
    await page.getByRole("button", { name: "Überspringen" }).click();
    await expect(page.getByText("Verschossen!", { exact: true })).toBeVisible();
    await expect(page.getByText("Richtige Antwort:", { exact: false })).toBeVisible();
    await page.getByRole("button", { name: i === 4 ? "Ergebnis ansehen" : "Nächste Frage" }).click();
  }

  expect(new Set(prompts).size).toBe(5);
  await expect(page.getByRole("heading", { name: "Du hast 0 von 5 verwandelt!" })).toBeVisible();

  await page.getByRole("button", { name: "Runde des Tages noch einmal spielen" }).click();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(prompts[0]);
});

test("home presents Elfmeter as a daily game after Finde den Spieler", async ({ page }) => {
  await page.goto("/");
  // From 7 to 31 December the Christmas banner (an h2 "Weihnachts-Special" in its own link) sits in the
  // same region, above the grid. It is not one of the six daily game cards, so it is left out here and the
  // test holds on every date.
  const region = page.getByRole("region", { name: "Spiele des Tages" });
  const cards = (await region.getByRole("heading", { level: 2 }).allTextContents()).filter((s) => !s.startsWith("Weihnachts-Special"));
  expect(cards).toHaveLength(6);
  // Six cards of one size: no card is stretched across the row.
  const widths = await region.getByRole("link").filter({ has: page.getByRole("heading", { level: 2 }) }).filter({ hasNotText: "Weihnachts-Special" }).evaluateAll((links) => links.map((l) => Math.round(l.getBoundingClientRect().width)));
  expect(widths).toHaveLength(6);
  expect(Math.max(...widths) - Math.min(...widths)).toBeLessThanOrEqual(1);
  expect(cards.findIndex((s) => s.includes("Finde den Spieler"))).toBeGreaterThanOrEqual(0);
  expect(cards.findIndex((s) => s.includes("Elfmeter"))).toBeGreaterThan(cards.findIndex((s) => s.includes("Finde den Spieler")));
  expect(cards.some((s) => s.includes("Goldwort"))).toBe(true);
  await expect(page.getByRole("link", { name: "Elfmeter spielen, die 5 des Tages", exact: true })).toHaveAttribute("href", /\/straffespark\//);
  await expect(page.getByText("Fünf neue Fragen jeden Tag.", { exact: true })).toBeVisible();
});
