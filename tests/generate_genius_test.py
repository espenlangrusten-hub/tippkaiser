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




def load_publish():
    spec = importlib.util.spec_from_file_location("publish_genius", ROOT / "scripts/publish_genius.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


P = load_publish()


class RoundThreeHonourRules(unittest.TestCase):
    """Boss QA round 3 (PR #22): Weltpokal, lost finals and lower tiers are not what the label says."""

    def parse(self, section, spells=None):
        return G.parse_honour_lines(section, "Test", spells=spells)

    def test_weltpokal_is_not_the_club_world_cup(self):
        fs = self.parse("""
* Weltpokalsieger: 2001 (FC Bayern München)
* Weltpokal (2): 1989, 1990
* Klub-Weltmeister: 1992 (FC São Paulo)
* Klub-Weltmeister: 2019
""", spells=[
            {"start": 1987, "end": 1996, "club": "AC Mailand"},
            {"start": 1992, "end": 1993, "club": "FC São Paulo"},
            {"start": 2000, "end": 2002, "club": "FC Bayern München"},
            {"start": 2015, "end": 2024, "club": "FC Liverpool"},
        ])
        by_year = {f["year"]: f for f in fs}
        for year in (2001, 1989, 1990, 1992):
            self.assertEqual(by_year[year]["honour"], "wp", year)
            self.assertEqual(by_year[year]["honour_de"], G.WP_DE)
            self.assertNotIn("Klub-Weltmeisterschaft", by_year[year]["honour_de"])
        self.assertEqual(by_year[2019]["honour"], "fcwc")
        self.assertEqual(by_year[2019]["honour_de"], "die Klub-Weltmeisterschaft")

    def test_lost_finals_are_not_titles(self):
        fs = self.parse("""
* DFB-Pokalfinale 1979 mit Hertha BSC
* 1996: Erreichen des DFB-Pokalfinales
* Pokalfinale 2001 (Niederlage)
""")
        self.assertEqual(fs, [])

    def test_lower_tiers_and_other_competitions_are_not_league_titles(self):
        fs = self.parse("""
* Meister der viertklassigen Landesliga Mittelrhein: 1975
* Italienischer Zweitligameister und Aufstieg in die Serie A: 2007
* Meister der Second Division und Aufstieg in die First Division mit Liverpool 1961/62
* 2014: Gewinn der Karibikmeisterschaft mit Jamaika
* Meister der 2. Bundesliga: 1999 (1. FC Köln)
""")
        self.assertEqual(fs, [])

    def test_afc_champions_league_has_its_own_name(self):
        fs = self.parse("* AFC-Champions-League-Sieger: 2007 (Urawa Red Diamonds)")
        self.assertEqual([(f["year"], f["honour"], f["honour_de"]) for f in fs], [(2007, "acl", "die AFC Champions League")])

    def test_cup_and_league_on_one_line_are_two_titles(self):
        fs = self.parse("* Galatasaray Istanbul: türkischer Pokalsieger 1984/85 und türkischer Meister 1986/87",
                        spells=[{"start": 1984, "end": 1988, "club": "Galatasaray Istanbul"}])
        pairs = {(f["year"], f["honour"]) for f in fs}
        self.assertEqual(pairs, {(1985, "cup"), (1987, "tr")})
        self.assertEqual({f["honour_de"] for f in fs if f["year"] == 1987}, {"die türkische Meisterschaft"})

    def test_annulled_titles_awards_and_prose_are_not_titles(self):
        fs = self.parse("""
* Bis zur Aberkennung der Meisterschaften mit Juventus Turin 2005 und 2006 war Capello der erste Trainer.
* Trainer der Saison der Serie A: 2024/25
* Conte ist der einzige Trainer, der mit drei Vereinen Meister wurde.[https://example.org/a Conte + Lukaku], 23. Mai 2025.
""")
        self.assertEqual(fs, [])
        for fact in (
            {"coach": "Fabio Capello", "honour": "seriea", "year": 2005, "club": "Juventus Turin"},
            {"coach": "Fabio Capello", "honour": "seriea", "year": 2006, "club": "Juventus Turin"},
            {"coach": "Dino Toppmöller", "honour": "sc", "year": 2017, "club": "F91 Düdelingen"},
            {"coach": "Dino Toppmöller", "honour": "sc", "year": 2019, "club": "F91 Düdelingen"},
            {"coach": "Alex Ferguson", "honour": "sc", "year": 1990, "club": "Manchester United"},
        ):
            self.assertTrue(G.is_known_bad(fact), fact)
        self.assertFalse(G.is_known_bad({"coach": "Fabio Capello", "honour": "seriea", "year": 1996, "club": "AC Mailand"}))
        self.assertFalse(G.is_known_bad({"coach": "Alex Ferguson", "honour": "sc", "year": 1993, "club": "Manchester United"}))


def fact(year, honour, club="FC Test", de="die Meisterschaft", coach="Test Trainer"):
    return {"coach": coach, "year": year, "club": club, "honour": honour, "honour_de": de, "difficulty": 2,
            "source_line": f"* {year}"}


def build(facts_, female=False, name="Test Trainer", cid="test-trainer"):
    text = " ".join(str(f["year"]) for f in facts_)
    return G.questions_from_facts(facts_, name, cid, name, name, text, text, female=female)


class RoundThreeQuestionRules(unittest.TestCase):
    def setUp(self):
        self._saved = (set(G.LIVE_KEYS), dict(G.LIVE_FACTS), set(G.EXISTING_PROMPTS))
        G.LIVE_KEYS.clear()
        G.LIVE_FACTS.clear()
        G.EXISTING_PROMPTS.clear()

    def tearDown(self):
        G.LIVE_KEYS.clear()
        G.LIVE_KEYS.update(self._saved[0])
        G.LIVE_FACTS.clear()
        G.LIVE_FACTS.update(self._saved[1])
        G.EXISTING_PROMPTS.clear()
        G.EXISTING_PROMPTS.update(self._saved[2])

    def kinds(self, qs, honour=None):
        return sorted(q["kind"] for q in qs if honour is None or q["honour"] == honour)

    def test_year_question_only_when_the_year_is_unique(self):
        qs = build([fact(2009, "league"), fact(2010, "league"), fact(2012, "cup", de="den Pokal")])
        self.assertNotIn("year", self.kinds(qs, "league"))
        self.assertIn("year", self.kinds(qs, "cup"))

    def test_year_question_is_skipped_when_the_live_bank_has_another_year(self):
        G.LIVE_FACTS[("test-trainer", "league")].append((2011, "FC Test"))
        qs = build([fact(2012, "league")])
        self.assertNotIn("year", self.kinds(qs))

    def test_same_fact_as_live_bank_is_not_asked_again_but_other_question_types_are(self):
        G.LIVE_KEYS.add(("test-trainer", 2012, "league", "who"))
        qs = build([fact(2012, "league")])
        self.assertNotIn("who", self.kinds(qs))
        self.assertIn("club", self.kinds(qs))

    def test_same_fact_in_two_source_lines_is_one_question(self):
        qs = build([fact(2025, "league", club="SSC Neapel"), fact(2025, "seriea", club="SSC Napoli", de="die italienische Meisterschaft")])
        self.assertEqual(self.kinds(qs).count("who"), 1)
        self.assertEqual(self.kinds(qs).count("club"), 1)

    def test_supercup_and_pokal_say_which_one_when_a_european_title_shares_the_year(self):
        qs = build([fact(2022, "sc", de="den Supercup"), fact(2022, "usc", de="den UEFA Super Cup"),
                    fact(1983, "cup", de="den Pokal"), fact(1983, "cwc", de="den Europapokal der Pokalsieger")])
        prompts = " | ".join(q["prompt"] for q in qs)
        self.assertIn("den nationalen Supercup", prompts)
        self.assertIn("den UEFA Super Cup", prompts)
        self.assertIn("den nationalen Pokal", prompts)
        self.assertNotIn("den Supercup?", prompts)
        self.assertNotIn("den Pokal?", prompts)

    def test_women_national_team_wording_names_the_women(self):
        qs = build([fact(1997, "euro", club="Nationalmannschaft", de="die Europameisterschaft")], female=True, name="Tina Theune")
        who = [q for q in qs if q["kind"] == "who-nt"][0]
        self.assertEqual(who["prompt"], "Welche Trainerin gewann 1997 als Nationaltrainerin die Frauen-Europameisterschaft?")

    def test_obscure_cups_are_hard_to_place(self):
        qs = build([fact(2012, "lc", de="den Ligapokal"), fact(2013, "league")])
        self.assertEqual([q["difficulty"] for q in qs if q["honour"] == "lc" and q["kind"] == "who"], [3])
        self.assertEqual([q["difficulty"] for q in qs if q["honour"] == "league" and q["kind"] == "who"], [1])

    def test_distractor_years_must_exist_under_that_name(self):
        v = P.year_is_valid
        self.assertFalse(v("cl", "die Champions League", 1992, False))
        self.assertTrue(v("ec1", "den Europapokal der Landesmeister", 1992, False))
        self.assertFalse(v("cwc", "den Europapokal der Pokalsieger", 2000, False))
        self.assertFalse(v("el", "die Europa League", 2009, False))
        self.assertFalse(v("el", "den UEFA-Pokal", 2010, False))
        self.assertFalse(v("fcwc", "die Klub-Weltmeisterschaft", 2002, False))
        self.assertFalse(v("wp", P.G.WP_DE if hasattr(P, "G") else G.WP_DE, 2005, False))
        self.assertFalse(v("wc", "die Weltmeisterschaft", 1999, False))
        self.assertTrue(v("wc", "die Frauen-Weltmeisterschaft", 1999, True))
        self.assertFalse(v("euro", "die Europameisterschaft", 1997, False))
        self.assertTrue(v("euro", "die Frauen-Europameisterschaft", 1997, True))

    def test_no_rb_leipzig_distractor_before_the_club_existed(self):
        q = {"id": "t-1", "coachId": "c", "coachName": "Test", "kind": "club", "answer": "Werder Bremen",
             "year": 1993, "honour": "league", "club": "Werder Bremen", "honour_de": "die Meisterschaft"}
        out = P.pick_distractors(q, {}, [], [], {})
        self.assertEqual(len(out), 3)
        self.assertNotIn("RB Leipzig", out)


def _bank():
    src = ROOT / "data/source"
    quiz = json.loads((src / "trenerquiz.json").read_text(encoding="utf-8"))
    reviews = {r["sourceId"]: r for r in json.loads((src / "trener-genius.json").read_text(encoding="utf-8"))}
    names = {c["id"]: c["name"] for c in json.loads((src / "trenere.json").read_text(encoding="utf-8"))}
    live_ids = set(json.loads((FIX / "live-bank-ids.json").read_text(encoding="utf-8")))
    return quiz, reviews, names, live_ids


class PublishedBankAfterBossRoundThree(unittest.TestCase):
    """The data files in this branch, checked against what Boss found in round 3."""

    @classmethod
    def setUpClass(cls):
        cls.quiz, cls.reviews, cls.names, cls.live_ids = _bank()
        cls.live = [q for q in cls.quiz if q["id"] in cls.live_ids]
        cls.new = [q for q in cls.quiz if q["id"] not in cls.live_ids]

    def test_live_bank_is_untouched_and_new_questions_exist(self):
        self.assertEqual(len(self.live), 333)
        self.assertGreater(len(self.new), 1000)

    def test_none_of_the_89_boss_round_three_items_is_in_the_new_bank(self):
        items = json.loads((FIX / "boss-runde3-ma.json").read_text(encoding="utf-8"))
        self.assertEqual(len(items), 89)
        new_pairs = {(G.fold(q["prompt"]), G.fold(q["answer"]["label"])) for q in self.new}
        for item in items:
            self.assertNotIn((G.fold(item["prompt"]), G.fold(item["answer"])), new_pairs,
                             f"{item['id']} ({item['klasse']}) is back: {item['prompt']}")

    def test_weltpokal_is_never_called_club_world_cup(self):
        for q in self.new:
            if "Klub-Weltmeisterschaft" not in q["prompt"]:
                continue
            years = [int(y) for y in __import__("re").findall(r"\b(19\d\d|20\d\d)\b", q["prompt"] + " " + q["answer"]["label"])]
            self.assertTrue(years and all(y == 2000 or y >= 2005 for y in years), q["prompt"])

    def test_no_semantic_duplicates_inside_the_new_bank_or_against_live(self):
        def key(q):
            year, _club, kind = G.parse_live_question(q, self.names.get(q["coachId"]))
            return (q["coachId"], year, G.live_group(q["prompt"]), kind)
        live_keys = {key(q) for q in self.live}
        seen = {}
        for q in self.new:
            k = key(q)
            if k[3] not in {"who", "club", "year"} or k[1] is None or k[2] == "other":
                continue
            self.assertNotIn(k, live_keys, f"already in the live bank: {q['prompt']}")
            self.assertNotIn(k, seen, f"duplicate of {seen.get(k)}: {q['prompt']}")
            seen[k] = q["prompt"]

    def test_year_questions_have_one_right_answer(self):
        import re
        titles = {}
        for q in self.quiz:
            year, club, kind = G.parse_live_question(q, self.names.get(q["coachId"]))
            if kind in {"who", "club"} and year is not None:
                club_key = "NT" if "Nationaltrainer" in q["prompt"] else G.club_key(club or "")
                titles.setdefault((q["coachId"], G.live_group(q["prompt"]), club_key), set()).add(year)
        for q in self.new:
            year, club, kind = G.parse_live_question(q, self.names.get(q["coachId"]))
            if kind != "year":
                continue
            club_key = "NT" if re.search(r"Nationaltrainer", q["prompt"]) else G.club_key(club or "")
            years = titles.get((q["coachId"], G.live_group(q["prompt"]), club_key), set())
            self.assertLessEqual(len(years), 1, f"several right answers {sorted(years)}: {q['prompt']}")

    def test_distractor_years_exist_and_leipzig_is_not_a_distractor_before_2009(self):
        import re
        for q in self.new:
            r = self.reviews.get(q["id"])
            if r is None:
                continue
            group = G.live_group(q["prompt"])
            if q["prompt"].startswith("Mit welchem"):
                year = int(re.search(r"\b(19\d\d|20\d\d)\b", q["prompt"]).group(1))
                if "RB Leipzig" in r["distractors"]:
                    self.assertGreaterEqual(year, 2009, q["prompt"])
            if not q["prompt"].startswith("In welchem Jahr"):
                continue
            female = "Nationaltrainerin" in q["prompt"]
            honour = {"ec": "cl" if int(q["answer"]["label"]) >= 1993 else "ec1", "el": "el", "usc": "usc", "cwc": "cwc",
                      "acl": "acl", "wc": "wc", "euro": "euro", "oly": "oly", "confed": "confed"}.get(group)
            if group == "world":
                honour = "wp" if "Weltpokal" in q["prompt"] else "fcwc"
            if honour is None:
                continue
            hde = "den UEFA-Pokal" if "UEFA-Pokal" in q["prompt"] else ""
            for d in r["distractors"]:
                self.assertTrue(P.year_is_valid(honour, hde, int(d), female), f"{q['prompt']} distractor {d}")


if __name__ == "__main__":
    unittest.main()
