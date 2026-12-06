"""Regression: player titles must not leak into Trainer-Genie coach facts."""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures/genius"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "generate_genius", ROOT / "scripts/generate_genius.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


G = load_module()


def facts(name: str):
    text = (FIX / f"{name}.wiki").read_text(encoding="utf-8")
    return G.facts_from_wikitext(text, name), G.parse_trainer_spells(text)


class HonourParserLeaks(unittest.TestCase):
    def test_klinsmann_player_titles_do_not_leak(self):
        fs, spells = facts("klinsmann")
        years = {(f["year"], f["honour"]) for f in fs}
        self.assertIn((2004, None) if False else "Deutschland", [s["club"] for s in spells])
        self.assertTrue(any(s["start"] == 2004 and s["end"] == 2006 for s in spells))
        # Player: WM 1990, EM 1996 (and runner-up 1992, bronze 1988).
        for year, honour in ((1990, "wc"), (1996, "euro"), (1992, "euro"), (1988, "oly")):
            self.assertNotIn((year, honour), years, f"player title leaked: {year} {honour}")
        self.assertFalse(any(f["year"] < 2004 for f in fs))

    def test_voss_tecklenburg_player_euros_do_not_leak(self):
        fs, spells = facts("voss-tecklenburg")
        years = {(f["year"], f["honour"]) for f in fs}
        for year in (1989, 1991, 1995, 1997):
            self.assertNotIn((year, "euro"), years, f"player euro leaked: {year}")
        self.assertNotIn((1985, "league"), years)
        self.assertIn((2009, "wcup"), years)
        self.assertIn((2010, "wcup"), years)
        duisburg = [f for f in fs if f["year"] in {2009, 2010}]
        self.assertTrue(all("Duisburg" in f["club"] for f in duisburg))
        self.assertTrue(any(s["club"] == "FCR 2001 Duisburg" for s in spells))

    def test_theune_assistant_years_do_not_leak(self):
        fs, spells = facts("theune")
        years = {(f["year"], f["honour"]) for f in fs}
        self.assertTrue(
            any(s["start"] == 1996 and s["end"] == 2005 and "Nationalmannschaft" in s["club"] for s in spells),
            spells,
        )
        for year in (1989, 1991, 1995):
            self.assertNotIn((year, "euro"), years, f"co-trainer year leaked: {year}")
        for year, honour in ((1997, "euro"), (2001, "euro"), (2005, "euro"), (2003, "wc")):
            self.assertIn((year, honour), years, f"missing head-coach title: {year} {honour}")

    def test_title_year_must_fall_in_a_coaching_spell(self):
        # Klinsmann EM 1996 as a synthetic fact must be rejected by the period filter.
        spells, _ = facts("klinsmann")[1], None
        leaked = {
            "year": 1996,
            "club": "Nationalmannschaft",
            "honour": "euro",
        }
        self.assertFalse(G.honour_year_allowed(leaked, spells))
        ok = {"year": 2006, "club": "Nationalmannschaft", "honour": "wc"}
        # 2006 is inside the DFB spell even if it was only a third place in the article.
        self.assertTrue(G.honour_year_allowed(ok, spells))



class RunnerUpAndCupWinnersCup(unittest.TestCase):
    def test_vize_meister_is_not_a_title_but_mixed_cup_lines_remain(self):
        section = """
* Bundesliga-Vize-Meister: 2002
* Champions-League-Finalist: 2002
* DFB-Pokal-Finalist: 2002
* Pokalsieger und Vizemeister 1976 mit dem Hamburger SV
* 2012: Zweiter in der Südostasienmeisterschaft mit Thailand
* Europapokalsieger der Pokalsieger (2): 1983 (FC Aberdeen), 1991 (Manchester United)
* Sieger des Europapokals der Pokalsieger: 1999 (Lazio Rom)
"""
        spells = [
            {"start": 1973, "end": 1977, "club": "Hamburger SV"},
            {"start": 2000, "end": 2002, "club": "Bayer 04 Leverkusen"},
            {"start": 1978, "end": 1986, "club": "FC Aberdeen"},
            {"start": 1986, "end": 2013, "club": "Manchester United"},
            {"start": 1997, "end": 2001, "club": "Lazio Rom"},
        ]
        facts = G.parse_honour_lines(section, "Test", spells=spells)
        pairs = {(f["year"], f["honour"]) for f in facts}
        self.assertNotIn((2002, "league"), pairs)
        self.assertNotIn((2002, "cl"), pairs)
        self.assertNotIn((2002, "cup"), pairs)
        self.assertNotIn((2012, "league"), pairs)
        self.assertIn((1976, "cup"), pairs)
        self.assertIn((1983, "cwc"), pairs)
        self.assertIn((1991, "cwc"), pairs)
        self.assertIn((1999, "cwc"), pairs)


class BossRegression(unittest.TestCase):
    def test_boss_ma_prompt_file_has_335_questions(self):
        path = FIX / "boss-ma-prompts.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 335)
        prompts = {G.fold(item["prompt"]) for item in data}
        self.assertIn(G.fold("Welcher Trainer gewann 2001 mit als Verbandsverantwortlicher den Pokal?"), prompts)
        self.assertTrue(any("Als Spieler" in item["prompt"] or "als Spieler" in item["prompt"] or "als Verbandsverantwortlicher" in item["prompt"] for item in data))

    def test_known_leaks_and_boss_prompts_are_not_emitted(self):
        # Same prompt+answer as a Boss MÅ item must not return. A generic
        # wording (e.g. 2003 WM) may be reused with the correct coach.
        ma_pairs = {
            (G.fold(item["prompt"]), G.fold(item["answer"]))
            for item in json.loads((FIX / "boss-ma-prompts.json").read_text())
        }
        leaked_prompts = {
            G.fold("Welcher Trainer gewann 1996 als Nationaltrainer die Europameisterschaft?"),
            G.fold("Welcher Trainer gewann 1990 als Nationaltrainer die Weltmeisterschaft?"),
            G.fold("Welcher Trainer gewann 1989 als Nationaltrainer die Europameisterschaft?"),
            G.fold("Welcher Trainer gewann 1991 als Nationaltrainer die Europameisterschaft?"),
            G.fold("In welchem Jahr gewann Jürgen Klinsmann als Nationaltrainer die Europameisterschaft?"),
            G.fold("Welcher Trainer gewann 1995 als Nationaltrainer die Europameisterschaft?"),
        }
        all_qs = []
        for name, coach, cid, title in (
            ("klinsmann", "Jürgen Klinsmann", "juergen-klinsmann", "Jürgen Klinsmann"),
            ("voss-tecklenburg", "Martina Voss-Tecklenburg", "martina-voss-tecklenburg", "Martina Voss-Tecklenburg"),
            ("theune", "Tina Theune", "tina-theune", "Tina Theune"),
        ):
            text = (FIX / f"{name}.wiki").read_text(encoding="utf-8")
            fs = G.facts_from_wikitext(text, coach)
            all_qs.extend(G.questions_from_facts(fs, coach, cid, title, title, text, text))
        for q in all_qs:
            folded = G.fold(q["prompt"])
            self.assertNotIn((folded, G.fold(q["answer"])), ma_pairs, f"Boss MÅ pair regenerated: {q['prompt']} / {q['answer']}")
            self.assertNotIn(folded, leaked_prompts, f"known leak regenerated: {q['prompt']}")
        # Theune head-coach titles must still become questions.
        self.assertTrue(any(q["year"] == 1997 and q["honour"] == "euro" and "Theune" in q["coachName"] for q in all_qs))
        self.assertTrue(any(q["year"] == 2003 and q["honour"] == "wc" and "Theune" in q["coachName"] for q in all_qs))
        self.assertTrue(any(q["year"] == 2009 and q["honour"] == "wcup" for q in all_qs))




if __name__ == "__main__":
    unittest.main()
