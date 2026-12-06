"""Regression: player titles must not leak into Trainer-Genie coach facts."""
from __future__ import annotations

import importlib.util
import json
import re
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
        qs = build([fact(2012, "lc", de="den Ligapokal"), fact(2013, "league", club="FC Bayern München"),
                    fact(2014, "league", club="FC Red Bull Salzburg")])
        self.assertEqual([q["difficulty"] for q in qs if q["honour"] == "lc" and q["kind"] == "who"], [3])
        by_year = {q["year"]: q["difficulty"] for q in qs if q["honour"] == "league" and q["kind"] == "who"}
        self.assertEqual(by_year[2013], 1)   # a league title in a big-five league stays easy
        self.assertEqual(by_year[2014], 2)   # a title elsewhere is moved up one level (Boss round 4, BØR 5)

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


# ---------------------------------------------------------------------------------------------------------------
# Boss QA round 4 (PR #22, fbc2348): a distractor year that is also a true year, and the bare «Supercup».
# ---------------------------------------------------------------------------------------------------------------

def _fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class RoundFourSourceYears(unittest.TestCase):
    """Every year the sources list counts, not only the facts the strict parser could place."""

    def test_both_years_are_read_when_a_season_link_hides_the_second(self):
        de = """
[[FC Schalke 04]]:
* [[DFB-Pokal]] (2): [[DFB-Pokal 2000/01|2001]], [[DFB-Pokal 2001/02|2002]]
"""
        got = {(g, y) for g, y, _c in G.loose_honour_entries(de, "de")}
        self.assertEqual(got, {("cup", 2001), ("cup", 2002)})

    def test_boundary_year_keeps_its_club_and_the_alle_note_is_read(self):
        section = """
; Portugal
<small>(alle FC Porto)</small>
* [[Primeira Liga|Meister]] (2): [[Primeira Liga 2002/03|2003]], [[Primeira Liga 2003/04|2004]]
"""
        spells = [{"start": 2002, "end": 2004, "club": "FC Porto"}, {"start": 2004, "end": 2007, "club": "FC Chelsea"}]
        fs = G.parse_honour_lines(section, "José Mourinho", spells=spells)
        self.assertEqual({(f["year"], f["club"]) for f in fs if f["honour"] == "league"},
                         {(2003, "FC Porto"), (2004, "FC Porto")})

    def test_year_where_the_coach_changed_club_goes_to_the_club_named_on_the_line(self):
        spells = [{"start": 2003, "end": 2007, "club": "FC Zürich"}, {"start": 2007, "end": 2009, "club": "Hertha BSC"}]
        fs = G.parse_honour_lines("* 2007: Schweizer Meister (FC Zürich)", "Lucien Favre", spells=spells)
        self.assertEqual([(f["year"], f["club"]) for f in fs], [(2007, "FC Zürich")])

    def test_english_article_adds_the_year_the_german_one_lacks(self):
        en = """
===Manager===
'''Guangzhou Evergrande'''
*[[Chinese Super League]]: 2015, 2016, 2017
*[[Chinese FA Cup]]: 2016
'''Individual'''
*Chinese Super League Manager of the Year: 2015
===Player===
'''Servette'''
*[[Nationalliga A]]: 1985
"""
        got = {(g, y) for g, y, _c in G.loose_honour_entries(G.en_honours_section("== Honours ==" + en), "en")}
        self.assertEqual({y for g, y in got if g == "league"}, {2015, 2016, 2017})
        self.assertNotIn(("league", 1985), got)

    def test_assistant_jobs_are_not_head_coach_spells_and_assistant_titles_are_not_titles(self):
        wiki = """| trainer_tabelle =
{{Team-Station|1986–1990|[[Deutsche Fußballnationalmannschaft|Deutschland]] (Assistent)}}
{{Team-Station|1965–1970|[[Deutsche Fußballnationalmannschaft|Deutschland]] (Assistenz)}}
{{Team-Station|1985–1990|[[Real Madrid Castilla]]}}
{{Team-Station|1990–1993|[[FC Test]]}}
}}"""
        self.assertEqual([s["club"] for s in G.parse_trainer_spells(wiki)], ["FC Test"])
        fs = G.parse_honour_lines("* Weltmeister: 1990 (als Co-Trainer)", "Test")
        self.assertEqual(fs, [])

    def test_national_team_job_is_not_junk_so_the_title_stays(self):
        spells = [{"start": 2006, "end": 2021, "club": "Deutschland"}]
        fs = G.parse_honour_lines("* [[Fußball-Weltmeisterschaft|Weltmeister]]: [[Fußball-Weltmeisterschaft 2014|2014]]", "Joachim Löw", spells=spells)
        self.assertEqual([(f["year"], f["honour"], f["club"]) for f in fs], [(2014, "wc", "Nationalmannschaft")])


class RoundFourQuestionRules(unittest.TestCase):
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

    def questions(self, facts_, loose=()):
        text = " ".join(str(f["year"]) for f in facts_)
        return G.questions_from_facts(facts_, "Test Trainer", "test-trainer", "Test Trainer", "Test Trainer", text, text, loose=loose)

    def kinds(self, qs):
        return {q["kind"] for q in qs}

    def test_year_question_is_dropped_when_the_sources_list_a_second_year_the_bank_does_not_have(self):
        f = fact(2001, "cup", club="FC Schalke 04", de="den DFB-Pokal")
        self.assertIn("year", self.kinds(self.questions([f])))
        loose = [("cup", 2001, "FC Schalke 04"), ("cup", 2002, "FC Schalke 04")]
        self.assertNotIn("year", self.kinds(self.questions([f], loose)))

    def test_a_source_year_without_a_club_counts_for_every_club(self):
        f = fact(2016, "league", club="Guangzhou Evergrande")
        self.assertNotIn("year", self.kinds(self.questions([f], [("league", 2016, None), ("league", 2017, None)])))

    def test_a_title_with_another_club_does_not_block_the_year_question(self):
        f = fact(2004, "league", club="FC Porto")
        loose = [("league", 2004, "FC Porto"), ("league", 2010, "Inter Mailand")]
        self.assertIn("year", self.kinds(self.questions([f, fact(2010, "league", club="Inter Mailand")], loose)))

    def test_national_supercups_always_carry_their_nationality(self):
        cases = [("AC Mailand", 2004, "den italienischen Supercup"), ("Real Madrid", 2001, "den spanischen Supercup"),
                 ("FC Bayern München", 2016, "den deutschen Supercup"),
                 ("Nottingham Forest", 1978, "den englischen Supercup (Charity Shield)"),
                 ("Chelsea FC", 2009, "den englischen Supercup (Community Shield)")]
        for club, year, label in cases:
            qs = self.questions([fact(year, "sc", club=club, de="den Supercup")])
            prompts = [q["prompt"] for q in qs]
            self.assertTrue(prompts)
            for p in prompts:
                self.assertIn(label, p)
                self.assertNotRegex(p, r"den Supercup\b")
            self.assertTrue(all(q["honour_de"] == label for q in qs), club)

    def test_unknown_country_falls_back_to_the_national_label_never_the_bare_word(self):
        qs = self.questions([fact(2010, "sc", club="FC Unbekannt", de="den Supercup")])
        for q in qs:
            self.assertIn("den nationalen Supercup", q["prompt"])

    def test_edition_year_is_not_mixed_with_calendar_year(self):
        qs = self.questions([fact(2020, "fcwc", club="FC Bayern München", de="die Klub-Weltmeisterschaft")])
        for q in qs:
            self.assertIn("Ausgabe" if q["kind"] == "year" else "Ausgabe 2020", q["prompt"])
        self.assertTrue(any("Februar 2021" in q["prompt"] for q in qs))
        year_q = [q for q in qs if q["kind"] == "year"]
        self.assertTrue(year_q and "Ausgabejahr" in year_q[0]["prompt"])
        tk = self.questions([fact(2025, "sc", club="Fenerbahçe Istanbul", de="den Supercup")])
        self.assertTrue(all("Ausgabe 2025" in q["prompt"] and "Januar 2026" in q["prompt"] for q in tk if q["kind"] != "year"))

    def test_other_competitions_have_no_edition_note(self):
        qs = self.questions([fact(2019, "fcwc", club="FC Liverpool", de="die Klub-Weltmeisterschaft")])
        self.assertFalse(any("Ausgabe" in q["prompt"] for q in qs))

    def test_obscure_league_titles_are_one_level_up_but_champions_league_stays_easy(self):
        qs = self.questions([fact(2004, "cl", club="FC Porto", de="die Champions League"),
                             fact(2012, "league", club="Dinamo Zagreb"),
                             fact(2013, "league", club="Borussia Dortmund")])
        who = {(q["honour"], q["year"]): q["difficulty"] for q in qs if q["kind"] == "who"}
        self.assertEqual(who[("cl", 2004)], 1)
        self.assertEqual(who[("league", 2012)], 2)
        self.assertEqual(who[("league", 2013)], 1)

    def test_women_titles_use_the_women_wording(self):
        f = fact(2005, "euro", club="Nationalmannschaft", de="die Europameisterschaft")
        f["women"] = True
        qs = G.questions_from_facts([f], "Tina Theune", "tina-theune", "Tina Theune", "Tina Theune", "2005", "2005", female=True)
        self.assertTrue(qs)
        for q in qs:
            self.assertIn("Frauen-Europameisterschaft", q["prompt"])
        self.assertTrue(all(q.get("women_comp") for q in qs))


class RoundFourDistractors(unittest.TestCase):
    """Distractor years are never a true year (all years of the sources), coaches are in office, clubs from one country."""

    @classmethod
    def setUpClass(cls):
        cls.source_years = _fixture("source-years.json")
        cls.spells = _fixture("spells.json")
        cls.boss = _fixture("boss-runde4-ma.json")

    def setUp(self):
        self._saved = (dict(P.SOURCE_YEARS), dict(P.SPELLS))
        P.SOURCE_YEARS.clear()
        P.SOURCE_YEARS.update(self.source_years)
        P.SPELLS.clear()
        P.SPELLS.update(self.spells)

    def tearDown(self):
        P.SOURCE_YEARS.clear()
        P.SOURCE_YEARS.update(self._saved[0])
        P.SPELLS.clear()
        P.SPELLS.update(self._saved[1])

    def test_fixture_matches_the_nine_boss_items(self):
        self.assertEqual(len(self.boss), 9)
        self.assertEqual({b["klasse"] for b in self.boss}, {"a", "b"})
        for b in self.boss:
            years = {y for g, y, _c in P._by_name(P.SOURCE_YEARS, b["coach"]) if g == b["group"]}
            self.assertTrue(set(b["true_years"]) <= years, (b["id"], sorted(years)))

    def test_distractor_picker_never_returns_another_true_year(self):
        for b in self.boss:
            year = int(b["answer"])
            club = {"tq-huub-stevens-7": "FC Schalke 04", "tq-lucien-favre-6": "FC Zürich", "tq-jose-mourinho-20": "FC Porto",
                    "tq-jose-mourinho-53": "Inter Mailand", "tq-luiz-felipe-scolari-3": "Guangzhou Evergrande"}.get(b["id"], "AC Mailand")
            honour = {"cup": "cup", "league": "league", "sc": "sc"}[b["group"]]
            q = {"id": b["id"], "coachId": b["id"], "coachName": b["coach"], "kind": "year", "answer": b["answer"], "year": year,
                 "honour": honour, "club": club, "honour_de": "die Meisterschaft"}
            out = P.pick_distractors(q, {}, [], [], {})
            self.assertIsNotNone(out, b["id"])
            true = P.source_group_years(b["coach"], b["group"])
            for d in out:
                self.assertNotIn(int(d), true, f"{b['id']}: distractor {d} is a true year {sorted(true)}")

    def test_no_distractor_year_in_the_published_bank_is_a_true_year(self):
        quiz, reviews, names, live_ids = _bank()
        checked = 0
        for q in quiz:
            if q["id"] in live_ids or not q["prompt"].startswith(("In welchem Jahr", "In welchem Ausgabejahr")):
                continue
            r = reviews.get(q["id"])
            if r is None:
                continue
            true = P.source_group_years(names[q["coachId"]], G.live_group(q["prompt"]))
            if not true:
                continue
            checked += 1
            for d in r["distractors"]:
                self.assertNotIn(int(d), true - {int(q["answer"]["label"])}, f"{q['id']}: {q['prompt']} -> {d}")
        self.assertGreater(checked, 100)

    def test_year_questions_in_the_published_bank_have_exactly_one_true_year_in_the_sources(self):
        quiz, _reviews, names, live_ids = _bank()
        for q in quiz:
            if q["id"] in live_ids or not q["prompt"].startswith(("In welchem Jahr", "In welchem Ausgabejahr")):
                continue
            if re.search(r"Nationaltrainer", q["prompt"]):
                continue
            entries = P._by_name(P.SOURCE_YEARS, names[q["coachId"]]) or []
            group = G.live_group(q["prompt"])
            _y, club, _k = G.parse_live_question(q, names[q["coachId"]])
            mine = {y for g, y, c in entries if g == group and (c is None or not club or G.clubs_match(club, c))}
            self.assertLessEqual(len(mine), 1, f"{q['id']}: {q['prompt']} {sorted(mine)}")

    def test_the_nine_boss_items_are_gone_or_clean(self):
        quiz, reviews, _names, _live = _bank()
        by_pair = {}
        for q in quiz:
            by_pair.setdefault((G.fold(q["prompt"]), G.fold(q["answer"]["label"])), q)
        for b in self.boss:
            hit = by_pair.get((G.fold(b["prompt"]), G.fold(b["answer"])))
            if hit is None:
                continue
            self.assertNotEqual(b["klasse"], "b", f"{b['id']} is back with the bare «Supercup»")
            self.assertTrue(set(map(int, reviews[hit["id"]]["distractors"])).isdisjoint(b["true_years"]), b["id"])

    def test_no_bare_supercup_in_the_new_bank(self):
        quiz, _r, _n, live_ids = _bank()
        for q in quiz:
            if q["id"] in live_ids or "Supercup" not in q["prompt"] and "Super Cup" not in q["prompt"]:
                continue
            if "UEFA Super Cup" in q["prompt"]:
                continue
            self.assertNotRegex(q["prompt"], r"\b(den|die|der) (Supercup|Super Cup)\b", q["prompt"])

    def test_who_distractors_were_head_coaches_in_that_year(self):
        quiz, reviews, names, live_ids = _bank()
        checked = 0
        for q in quiz:
            if q["id"] in live_ids or not q["prompt"].startswith(("Welcher Trainer", "Welche Trainerin")):
                continue
            m = re.search(r"\b(19\d\d|20\d\d)\b", q["prompt"])
            if not m:
                continue
            year = int(m.group(1))
            national = bool(re.search(r"Nationaltrainer", q["prompt"]))
            for d in reviews[q["id"]]["distractors"]:
                if P._by_name(P.SPELLS, d):
                    checked += 1
                    self.assertTrue(P.coach_active(d, year, {}), f"{q['id']}: {d} in {year}: {q['prompt']}")
        self.assertGreater(checked, 500)

    def test_mourinho_is_not_a_distractor_for_robson_at_porto_in_1994(self):
        self.assertFalse(P.coach_active("José Mourinho", 1994, {}))
        quiz, reviews, names, _live = _bank()
        for q in quiz:
            if "1994" in q["prompt"] and "Porto" in q["prompt"] and q["prompt"].startswith("Welcher Trainer"):
                self.assertNotIn("José Mourinho", reviews[q["id"]]["distractors"], q["prompt"])

    def test_new_status_is_never_verified_for_auto_checked_entries(self):
        quiz, _r, _n, live_ids = _bank()
        for q in quiz:
            if q["id"] not in live_ids:
                self.assertNotEqual(q["status"], "verified", q["id"])
                self.assertEqual(q["status"], "single_source", q["id"])


class RoundFourSpacing(unittest.TestCase):
    """The shuffle before the round builder: coach spacing, fact spacing, live rounds byte-identical, runway."""

    def synthetic(self, coaches=30, per_coach=8):
        reviews, coach_of, fact_of = [], {}, {}
        for c in range(coaches):
            for k in range(per_coach):
                sid = f"q-{c}-{k}"
                level = (1, 2, 2, 3)[k % 4] if k < 4 else (2, 2, 3, 2)[k % 4]
                reviews.append({"sourceId": sid, "difficulty": level, "distractors": ["a", "b", "c"]})
                coach_of[sid] = f"coach-{c}"
                fact_of[sid] = (f"coach-{c}", "league", 2000 + k // 2)   # two question types per fact
        return reviews, coach_of, fact_of

    def test_new_rounds_do_not_repeat_a_coach_back_to_back_and_keep_facts_apart(self):
        reviews, coach_of, fact_of = self.synthetic()
        live = [r for r in reviews if r["sourceId"] in {"q-0-0", "q-1-1", "q-2-2", "q-3-3"}]   # exactly one live round
        new = [r for r in reviews if r not in live]
        n_live = len(P.build_rounds(live, coach_of))
        self.assertGreaterEqual(n_live, 1)
        planned = P.plan_new_reviews(live, new, coach_of, fact_of)
        self.assertEqual(planned[:len(live)], live)
        self.assertEqual(sorted(r["sourceId"] for r in planned), sorted(r["sourceId"] for r in reviews))
        rep = P.spacing_report(P.build_rounds(planned, coach_of), coach_of, fact_of, n_live)
        plain = P.spacing_report(P.build_rounds(live + new, coach_of), coach_of, fact_of, n_live)
        self.assertEqual(rep["roundsSharingACoachWithNext"], 0, rep)
        self.assertGreaterEqual(rep["minCoachGap"], 2, rep)
        self.assertLess(rep["factRepeatsCloserThan14"], plain["factRepeatsCloserThan14"] or 1, (rep, plain))
        self.assertGreater(plain["roundsSharingACoachWithNext"], 0, "the unplanned order should be the bad one")

    def test_live_rounds_do_not_change_whatever_the_new_order_is(self):
        reviews, coach_of, fact_of = self.synthetic(coaches=12)
        live, new = reviews[:40], reviews[40:]
        before = P.build_rounds(live, coach_of)
        after = P.build_rounds(P.plan_new_reviews(live, new, coach_of, fact_of), coach_of)
        self.assertEqual(after[:len(before)], before)

    def test_published_bank_keeps_the_81_live_rounds_and_spreads_the_new_ones(self):
        quiz, reviews, _names, live_ids = _bank()
        order = json.loads((src_path() / "trener-genius.json").read_text(encoding="utf-8"))
        coach_of = {q["id"]: q["coachId"] for q in quiz}
        live_reviews = [r for r in order if r["sourceId"] in live_ids]
        # live entries come first and are the same objects as before (checked against origin/main when it is there)
        self.assertEqual(order[:len(live_reviews)], live_reviews)
        main = _main_file("trener-genius.json")
        if main is not None:
            self.assertEqual(order[:len(main)], main, "the live reviews changed")
            main_q = _main_file("trenerquiz.json")
            self.assertEqual(quiz[:len(main_q)], main_q, "the live questions changed")
            main_rounds = P.build_rounds(main, {q["id"]: q["coachId"] for q in main_q})
            self.assertEqual(len(main_rounds), 81)
            self.assertEqual(P.build_rounds(order, coach_of)[:81], main_rounds)
        fact_of = {q["id"]: (q["coachId"], G.honour_group(q.get("honour", "")) if q.get("honour") else None, None) for q in quiz}
        rounds = P.build_rounds(order, coach_of)
        new = rounds[81:]
        self.assertGreaterEqual(len(new), 186, "the runway no longer reaches 30.6.2027 (27.12.2026 + 186 rounds)")
        for a, b in zip(new, new[1:]):
            self.assertFalse({coach_of[x] for x in a} & {coach_of[x] for x in b}, "same coach in two consecutive new rounds")
        # the same fact (coach, kind of title, year) at least 14 rounds apart
        last = {}
        for i, r in enumerate(new):
            for sid in r:
                q = next(x for x in quiz if x["id"] == sid) if False else None
        by_id = {q["id"]: q for q in quiz}
        for i, r in enumerate(new):
            for sid in r:
                key = _fact_key(by_id[sid])
                if key is None:
                    continue
                if key in last:
                    self.assertGreaterEqual(i - last[key], 14, f"{key} again after {i - last[key]} rounds")
                last[key] = i




class RoundFiveSourceYearConflicts(unittest.TestCase):
    """Boss QA round 5: a German honour year that is the year the coach left is not the title year."""

    def test_scolari_bunyodkor_is_rewritten_from_2010_to_2009(self):
        de = [("league", 2010, "Bunyodkor Taschkent")]
        en = [("league", 2009, "Bunyodkor")]
        spells = [
            {"start": 2009, "end": 2010, "club": "Bunyodkor Taschkent"},
            {"start": 2010, "end": 2012, "club": "Palmeiras São Paulo"},
        ]
        rewrites = G.reconcile_source_years(de, en, spells)
        self.assertEqual(rewrites, [("league", 2010, 2009, "Bunyodkor Taschkent")])
        loose = G.apply_year_rewrites_loose(de + en, rewrites)
        years = {y for g, y, _c in loose if g == "league"}
        self.assertEqual(years, {2009})
        facts = G.apply_year_rewrites_facts(
            [fact(2010, "league", club="Bunyodkor Taschkent")], rewrites
        )
        self.assertEqual([f["year"] for f in facts], [2009])

    def test_year_question_uses_2009_and_2010_is_not_a_true_year(self):
        G.LIVE_KEYS.clear(); G.LIVE_FACTS.clear(); G.EXISTING_PROMPTS.clear()
        rewrites = [("league", 2010, 2009, "Bunyodkor Taschkent")]
        facts_ = G.apply_year_rewrites_facts([fact(2010, "league", club="Bunyodkor Taschkent")], rewrites)
        loose = G.apply_year_rewrites_loose(
            [("league", 2010, "Bunyodkor Taschkent"), ("league", 2009, "Bunyodkor")], rewrites
        )
        qs = G.questions_from_facts(
            facts_, "Luiz Felipe Scolari", "luiz-felipe-scolari",
            "Luiz Felipe Scolari", "Luiz Felipe Scolari",
            "Im Juni 2009 wurde Scolari Trainer. Usbekischer Meister: 2010.",
            "Uzbek League: 2009",
            loose=loose,
        )
        years = {q["year"] for q in qs}
        self.assertEqual(years, {2009})
        self.assertTrue(any(q["kind"] == "who" and "2009" in q["prompt"] and "Bunyodkor" in q["prompt"] for q in qs))
        self.assertFalse(any("2010" in q["prompt"] for q in qs))
        # a unique year is askable; 2010 is not a second true year
        self.assertTrue(any(q["kind"] == "year" and q["answer"] == "2009" for q in qs))

    def test_mancini_edition_year_is_not_rewritten(self):
        de = [("euro", 2021, None)]
        en = [("euro", 2020, "Italy")]
        spells = [{"start": 2018, "end": 2023, "club": "Italien"}]
        self.assertEqual(G.reconcile_source_years(de, en, spells), [])

    def test_agreed_years_and_extra_source_years_are_left_alone(self):
        # Guangzhou 2017 is only in the English source; that is not a conflict, it is an extra year.
        de = [("league", 2015, "Guangzhou Evergrande"), ("league", 2016, "Guangzhou Evergrande")]
        en = [("league", 2015, "Guangzhou Evergrande"), ("league", 2016, "Guangzhou Evergrande"),
              ("league", 2017, "Guangzhou Evergrande")]
        spells = [{"start": 2015, "end": 2017, "club": "Guangzhou Evergrande"}]
        self.assertEqual(G.reconcile_source_years(de, en, spells), [])

    def test_title_in_a_departure_year_is_kept_when_both_sources_agree(self):
        # Mourinho left Inter in 2010 after winning the league; de and en both say 2010.
        de = [("league", 2009, "Inter Mailand"), ("league", 2010, "Inter Mailand")]
        en = [("league", 2009, "Inter"), ("league", 2010, "Inter")]
        spells = [
            {"start": 2008, "end": 2010, "club": "Inter Mailand"},
            {"start": 2010, "end": 2013, "club": "Real Madrid"},
        ]
        self.assertEqual(G.reconcile_source_years(de, en, spells), [])


    def test_published_bank_has_scolari_bunyodkor_in_2009_not_2010(self):
        quiz, reviews, _names, live_ids = _bank()
        hits = [q for q in quiz if q["id"] not in live_ids and q["coachId"] == "luiz-felipe-scolari"
                and "Bunyodkor" in q["prompt"]]
        self.assertTrue(hits, "the 2009 title should still be asked")
        for q in hits:
            self.assertIn("2009", q["prompt"], q["prompt"])
            self.assertNotIn("2010", q["prompt"], q["prompt"])
            if q["prompt"].startswith(("In welchem Jahr", "In welchem Ausgabejahr")):
                true = {2009}
                for d in reviews[q["id"]]["distractors"]:
                    self.assertNotIn(int(d), true, q["id"])
        # the two Boss prompts from round 5 must be gone
        gone = {G.fold("Welcher Trainer gewann 2010 mit Bunyodkor Taschkent die Meisterschaft?"),
                G.fold("Mit welchem Verein gewann Luiz Felipe Scolari 2010 die Meisterschaft?")}
        self.assertTrue(gone.isdisjoint({G.fold(q["prompt"]) for q in quiz}))


def src_path():
    return ROOT / "data/source"


def _main_file(name):
    """The file as on origin/main, or None when this checkout has no such ref (the unit tests must not need git)."""
    import subprocess
    try:
        out = subprocess.run(["git", "show", f"origin/main:data/source/{name}"], cwd=ROOT, capture_output=True, check=True, timeout=20)
        return json.loads(out.stdout.decode("utf-8"))
    except Exception:
        return None


def _fact_key(q):
    year, _club, kind = G.parse_live_question(q, None)
    if kind not in {"who", "club", "year"} or year is None:
        return None
    group = G.live_group(q["prompt"])
    if group == "other":
        return None
    return (q["coachId"], group, year)
