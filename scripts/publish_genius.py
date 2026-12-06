#!/usr/bin/env python3
"""Filter drafts, add curated facts, append quiz/review/coach files, write QA CSV."""
from __future__ import annotations
import csv, json, re, unicodedata, hashlib, os
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_genius import honour_group, live_group, club_years, club_country, clubs_match, is_national_team, LIVE_KEYS, LIVE_FACTS, load_existing as _load_live  # noqa: E402

ROOT = Path(os.environ.get("GENIUS_ROOT", "/workspace/einstein/quizkaiser-paafyll"))
REPO = Path(os.environ.get("GENIUS_REPO", str(ROOT / "repo"))) / "data" / "source"
QA = Path(os.environ.get("GENIUS_QA", str(ROOT / "qa")))
try:
    QA.mkdir(exist_ok=True)
except OSError:
    pass
TODAY = "2026-12-06"

DROP_COACH_IDS = {
    "nils-petersen", "hermann-gerland", "hermann-stocker", "hermann-stöcker",
    "josef-uridil",
}
JUNK_CLUB = re.compile(
    r"national$|nationalliga|regionalliga|soccer league|aufstieg in die|^bundesliga$|^dfb-pokal$|^serie a$|^premier league$"
    r"|^(schottland|england|irland|wales|frankreich|spanien|italien|deutschland|portugal|niederlande|"
    r"osterreich|österreich|schweiz|brasilien|argentinien|belgien|turkei|türkei|danemark|dänemark|"
    r"schweden|norwegen|polen|russland|ungarn|japan|china|usa|mexiko|international|englisch)$"
    r"|als spieler|als spielerin|^ab \d+",
    re.I,
)

# Boss QA 2026-12-06: none of these prompts may return in the same wrong form.
MA_PROMPTS_PATH = ROOT / "raw/genius-ma-ids.json"  # ids; prompts loaded in main()

CURATED = [
    # (coachName, coachId, year, club, honour, honour_de, de_title, en_title)
    ("Sepp Herberger", "sepp-herberger", 1954, "die deutsche Nationalmannschaft", "wc", "die Weltmeisterschaft", "Sepp Herberger", "Sepp Herberger"),
    ("Helmut Schön", "helmut-schoen", 1972, "die deutsche Nationalmannschaft", "euro", "die Europameisterschaft", "Helmut Schön", "Helmut Schön"),
    ("Helmut Schön", "helmut-schoen", 1974, "die deutsche Nationalmannschaft", "wc", "die Weltmeisterschaft", "Helmut Schön", "Helmut Schön"),
    ("Zinédine Zidane", "zinedine-zidane", 2016, "Real Madrid", "cl", "die Champions League", "Zinédine Zidane", "Zinedine Zidane"),
    ("Zinédine Zidane", "zinedine-zidane", 2017, "Real Madrid", "cl", "die Champions League", "Zinédine Zidane", "Zinedine Zidane"),
    ("Zinédine Zidane", "zinedine-zidane", 2018, "Real Madrid", "cl", "die Champions League", "Zinédine Zidane", "Zinedine Zidane"),
    ("Zinédine Zidane", "zinedine-zidane", 2017, "Real Madrid", "laliga", "die spanische Meisterschaft", "Zinédine Zidane", "Zinedine Zidane"),
    ("Zinédine Zidane", "zinedine-zidane", 2020, "Real Madrid", "laliga", "die spanische Meisterschaft", "Zinédine Zidane", "Zinedine Zidane"),
    ("Hennes Weisweiler", "hennes-weisweiler", 1970, "Borussia Mönchengladbach", "league", "die Meisterschaft", "Hennes Weisweiler", "Hennes Weisweiler"),
    ("Hennes Weisweiler", "hennes-weisweiler", 1971, "Borussia Mönchengladbach", "league", "die Meisterschaft", "Hennes Weisweiler", "Hennes Weisweiler"),
    ("Hennes Weisweiler", "hennes-weisweiler", 1975, "Borussia Mönchengladbach", "league", "die Meisterschaft", "Hennes Weisweiler", "Hennes Weisweiler"),
    ("Hennes Weisweiler", "hennes-weisweiler", 1978, "1. FC Köln", "league", "die Meisterschaft", "Hennes Weisweiler", "Hennes Weisweiler"),
    ("Hennes Weisweiler", "hennes-weisweiler", 1975, "Borussia Mönchengladbach", "el", "den UEFA-Pokal", "Hennes Weisweiler", "Hennes Weisweiler"),
]

GER_COACHES = [
    "Jürgen Klopp", "Jupp Heynckes", "Ottmar Hitzfeld", "Udo Lattek", "Felix Magath",
    "Thomas Tuchel", "Hansi Flick", "Julian Nagelsmann", "Joachim Löw", "Helmut Schön",
    "Franz Beckenbauer", "Berti Vogts", "Jupp Derwall", "Sepp Herberger", "Otto Rehhagel",
    "Christoph Daum", "Thomas Schaaf", "Armin Veh", "Lucien Favre", "Niko Kovač",
    "Edin Terzić", "Marco Rose", "Dieter Hecking",
]
CLUB_POOL = {
    "default": ["FC Bayern München", "Borussia Dortmund", "Bayer 04 Leverkusen", "RB Leipzig",
                "Borussia Mönchengladbach", "Eintracht Frankfurt", "VfB Stuttgart", "Werder Bremen",
                "1. FC Köln", "FC Schalke 04", "Hamburger SV", "VfL Wolfsburg"],
    "es": ["Real Madrid", "FC Barcelona", "Atlético Madrid", "FC Sevilla", "FC Valencia"],
    "it": ["Juventus Turin", "AC Mailand", "Inter Mailand", "AS Rom", "SSC Neapel", "Lazio Rom"],
    "en": ["Manchester United", "Manchester City", "FC Liverpool", "FC Arsenal", "Chelsea FC", "Tottenham Hotspur"],
    "fr": ["Paris Saint-Germain", "Olympique Lyon", "Olympique Marseille"],
    "nl": ["Ajax Amsterdam", "PSV Eindhoven", "Feyenoord Rotterdam"],
    "pt": ["FC Porto", "Benfica Lissabon"],
}

def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower().replace("ß", "ss")

def wiki_url(lang: str, title: str) -> str:
    return f"https://{lang}.wikipedia.org/wiki/" + quote(title.replace(" ", "_"), safe=":_()/,%")

def aliases_for(label: str, kind: str) -> list[str]:
    if kind == "year" or label.isdigit():
        return []
    parts = label.replace("die ", "").split()
    out = []
    if kind in {"who", "who-nt"} and len(parts) > 1:
        out.append(parts[-1])
    if kind == "club":
        if label.startswith("FC ") or label.startswith("AC "):
            out.append(label[3:])
        if "München" in label:
            out.append("Bayern")
    # never repeat the normalised label
    return [a for a in out if fold(a) != fold(label) and a]

def fact_ok(f: dict) -> bool:
    if f.get("year", 0) > 2025:
        return False
    club = f.get("club") or ""
    if JUNK_CLUB.search(club) or club in {"National", "International"}:
        return False
    honour = f.get("honour") or ""
    line = (f.get("source_line") or "") + " " + (f.get("prompt") or "") + " " + (f.get("fact") or "")
    fl = fold(line)
    if re.search(r"trainer des monats|manager of the month|manager of the season|trainer des jahres", fl):
        return False
    if honour == "prom" and re.search(r"2\.?\s*bundesliga|3\.?\s*liga|regionalliga", fl):
        return False
    if honour in {"cup","league"} and re.search(r"landespokal|sachsenpokal|regionalliga|youth league|junioren", fl):
        return False
    if re.search(r"als spieler(in)?\b", fl) and not re.search(r"als (chef)?trainer", fl):
        return False
    return True

FEMALE_NAMES: set = set()
WOMEN_TEAM_COACHES: set = set()   # coaches with a women's national-team title (also male ones)

def curated_questions(existing_prompts: set, existing_ids: set, counts: Counter, taken_keys: set | None = None):
    qs = []
    for name, cid, year, club, honour, hde, de, en in CURATED:
        variants = []
        nt = "nationalmannschaft" in fold(club)
        if nt:
            variants.append((1, f"Welcher Trainer gewann {year} als Nationaltrainer {hde}?", name, "Nationalteams",
                             f"{year} gewann {name} als Nationaltrainer {hde}.", "who-nt"))
            variants.append((3, f"In welchem Jahr gewann {name} als Nationaltrainer {hde}?", str(year), "Jahr",
                             f"{year} gewann {name} als Nationaltrainer {hde}.", "year"))
        else:
            variants.append((1, f"Welcher Trainer gewann {year} mit {club} {hde}?", name, "Titel",
                             f"{year} gewann {name} mit {club} {hde}.", "who"))
            variants.append((2, f"Mit welchem Verein gewann {name} {year} {hde}?", club, "Stationen",
                             f"{year} gewann {name} mit {club} {hde}.", "club"))
            variants.append((3, f"In welchem Jahr gewann {name} mit {club} {hde}?", str(year), "Jahr",
                             f"{year} gewann {name} mit {club} {hde}.", "year"))
        curated_facts = [{"honour": h2, "club": cl2, "year": y2} for n2, c2, y2, cl2, h2, *_ in CURATED if c2 == cid]
        loose = [tuple(e) for e in (_by_name(SOURCE_YEARS, name) or [])]
        if len(club_years(cid, club, honour_group(honour), curated_facts, loose)) > 1:
            variants = [v for v in variants if v[5] != "year"]  # several right answers
        for diff, prompt, answer, cat, fact, kind in variants:
            if fold(prompt) in existing_prompts:
                continue
            base_kind = "who" if kind == "who-nt" else kind
            ckey = (cid, year, honour_group(honour), base_kind)
            if taken_keys is not None and (ckey in taken_keys or (cid, year, honour_group(honour), base_kind) in LIVE_KEYS):
                continue
            existing_prompts.add(fold(prompt))
            counts[cid] += 1
            qid = f"tq-{cid}-{counts[cid]}"
            while qid in existing_ids:
                counts[cid] += 1
                qid = f"tq-{cid}-{counts[cid]}"
            existing_ids.add(qid)
            qs.append({
                "id": qid, "coachId": cid, "coachName": name, "difficulty": diff, "category": cat,
                "prompt": prompt, "answer": answer, "fact": fact,
                "era": year if year >= 1960 else None,
                "sources": [
                    {"title": f"{de} – Wikipedia", "url": wiki_url("de", de)},
                    {"title": f"{en} – Wikipedia", "url": wiki_url("en", en)},
                ],
                "two_source": True, "honour": honour, "year": year, "club": club, "kind": kind,
                "verify_subject": de, "curated": True, "honour_de": hde,
            })
    return qs

# Distractor clubs come from the same country (league) as the answer; German clubs never stand in for a foreign answer.
COUNTRY_POOLS = {
    "ger": CLUB_POOL["default"] + ["Hertha BSC", "1. FC Kaiserslautern", "Hannover 96", "1. FSV Mainz 05", "SC Freiburg"],
    "esp": CLUB_POOL["es"] + ["FC Villarreal", "Deportivo La Coruña", "Athletic Bilbao", "Real Sociedad"],
    "ita": CLUB_POOL["it"] + ["Sampdoria Genua", "AC Florenz", "FC Turin", "Atalanta Bergamo", "AC Parma"],
    "eng": CLUB_POOL["en"] + ["Newcastle United", "Aston Villa", "Everton", "Leeds United", "Nottingham Forest", "Leicester City"],
    "fra": CLUB_POOL["fr"] + ["AS Monaco", "OSC Lille", "Girondins Bordeaux", "FC Nantes", "AS Saint-Étienne"],
    "ned": CLUB_POOL["nl"] + ["AZ Alkmaar", "FC Twente", "Vitesse Arnheim", "FC Utrecht"],
    "por": CLUB_POOL["pt"] + ["Sporting Lissabon", "Sporting Braga", "Boavista Porto"],
    "tur": ["Galatasaray Istanbul", "Fenerbahçe Istanbul", "Beşiktaş Istanbul", "Trabzonspor", "Bursaspor"],
    "sco": ["Celtic Glasgow", "Glasgow Rangers", "FC Aberdeen", "Heart of Midlothian", "Dundee United"],
    "aut": ["FC Red Bull Salzburg", "FK Austria Wien", "SK Rapid Wien", "SK Sturm Graz", "LASK Linz"],
    "sui": ["FC Basel", "BSC Young Boys", "FC Zürich", "Grasshopper Club Zürich", "FC Luzern", "Servette FC"],
    "bel": ["RSC Anderlecht", "Club Brügge", "Standard Lüttich", "KRC Genk", "FC Brügge"],
    "gre": ["Olympiakos Piräus", "Panathinaikos Athen", "AEK Athen", "PAOK Saloniki", "Aris Saloniki", "Larissa FC"],
    "swe": ["IFK Göteborg", "Malmö FF", "AIK Solna", "Djurgårdens IF"],
    "nor": ["Molde FK", "Rosenborg Trondheim", "Vålerenga Oslo", "Brann Bergen"],
    "srb": ["Partizan Belgrad", "Roter Stern Belgrad", "FK Vojvodina", "FK Obilić Belgrad", "OFK Belgrad"],
    "uzb": ["Bunyodkor Taschkent", "Pakhtakor Taschkent", "Neftchi Fergana", "Lokomotiv Taschkent", "Navbahor Namangan"],
    "lux": ["F91 Düdelingen", "Jeunesse Esch", "Progrès Niederkorn", "Fola Esch", "FC Differdingen 03"],
    "chn": ["Guangzhou Evergrande", "Shanghai SIPG", "Beijing Guoan", "Shandong Luneng", "Jiangsu Suning"],
    "jpn": ["Urawa Red Diamonds", "Kashima Antlers", "Nagoya Grampus Eight", "Sanfrecce Hiroshima", "Gamba Osaka", "Yokohama F. Marinos"],
    "uae": ["Al-Ahli Dubai", "Al-Ain", "Al-Wahda Abu Dhabi", "Al-Jazira Abu Dhabi", "Al-Shabab Dubai"],
    "cyp": ["Apollon Limassol", "Anorthosis Famagusta", "APOEL Nikosia", "Omonia Nikosia"],
}
EUROPE_TOP = ["Real Madrid", "FC Barcelona", "FC Bayern München", "Manchester United", "FC Liverpool", "AC Mailand", "Inter Mailand",
              "Juventus Turin", "Ajax Amsterdam", "FC Porto", "Benfica Lissabon", "Chelsea FC", "Borussia Dortmund", "Atlético Madrid",
              "Paris Saint-Germain", "Manchester City", "FC Arsenal", "AS Rom", "Olympique Marseille", "PSV Eindhoven"]

# Clubs did not exist (as top-flight clubs) before these years: no distractors earlier than this.
CLUB_FROM = {"RB Leipzig": 2009, "FC Red Bull Salzburg": 2005, "Paris Saint-Germain": 1971, "Guangzhou Evergrande": 1993,
             "Shanghai SIPG": 2005, "Jiangsu Suning": 2000, "TSG 1899 Hoffenheim": 2008, "Manchester City": 1960}
WOMEN_CLUBS = ["1. FFC Frankfurt", "1. FFC Turbine Potsdam", "VfL Wolfsburg", "FC Bayern München", "SGS Essen", "FCR 2001 Duisburg",
               "TSV Siegen", "FFC Heike Rheine", "FC Rumeln-Kaldenhausen", "Bayer 04 Leverkusen", "FF USV Jena", "TuS Niederkirchen"]
ASIAN_CLUBS = ["Al-Hilal", "Jeonbuk Hyundai Motors", "Guangzhou Evergrande", "Kashima Antlers", "Pohang Steelers", "Al-Sadd", "Al-Ittihad", "Urawa Red Diamonds"]
WORLD_CLUBS = ["Real Madrid", "Penarol Montevideo", "FC Santos", "Inter Mailand", "Estudiantes de La Plata", "Feyenoord Rotterdam",
               "Ajax Amsterdam", "Independiente Avellaneda", "FC Bayern München", "Nottingham Forest", "Juventus Turin", "FC Porto",
               "Olimpia Asuncion", "Flamengo", "AC Mailand", "FC Liverpool", "Manchester United", "Borussia Dortmund"]
MEN_WC = {1930, 1934, 1938} | set(range(1950, 2023, 4))
MEN_EURO = set(range(1960, 2025, 4))
WOMEN_WC = set(range(1991, 2024, 4))
WOMEN_EURO = {1984, 1987, 1989, 1991, 1993, 1995, 1997, 2001, 2005, 2009, 2013, 2017, 2022, 2025}
OLY = set(range(1952, 2025, 4)) | {2021}
CONFED = {1992, 1995, 1997, 1999, 2001, 2003, 2005, 2009, 2013, 2017}
# First/last years of national supercups and league cups, by country.
SUPERCUP_YEARS = {
    "ger": lambda y: 1987 <= y <= 1996 or y >= 2010, "ita": lambda y: y >= 1988, "esp": lambda y: y >= 1982,
    "fra": lambda y: y >= 1995, "por": lambda y: y >= 1979, "ned": lambda y: y >= 1991, "eng": lambda y: y >= 1959,
    "tur": lambda y: y >= 1966, "aut": lambda y: 1986 <= y <= 2004, "sui": lambda y: y >= 1990,
}
LEAGUECUP_YEARS = {"ger": lambda y: 1997 <= y <= 2007, "eng": lambda y: y >= 1961, "fra": lambda y: y >= 1995}

def year_is_valid(honour: str, hde: str, year: int, female: bool, club: str = "") -> bool:
    """A distractor year must be a year the competition (under that name) was actually decided."""
    if year < 1950 or year > 2025:
        return False
    if honour == "cl":
        return year >= 1993
    if honour == "ec1":
        return 1956 <= year <= 1992
    if honour == "cwc":
        return 1961 <= year <= 1999
    if honour == "el":
        return 1972 <= year <= 2009 if "UEFA-Pokal" in hde else year >= 2010
    if honour == "usc":
        return year >= 1973
    if honour == "fcwc":
        return year == 2000 or year >= 2005
    if honour == "wp":
        return 1960 <= year <= 2004
    if honour == "acl":
        return year >= 2003
    if honour == "wc":
        return year in (WOMEN_WC if female else MEN_WC)
    if honour == "euro":
        return year in (WOMEN_EURO if female else MEN_EURO)
    if honour == "oly":
        return year in OLY
    if honour == "confed":
        return year in CONFED
    cc = club_country(club)
    if honour == "sc":
        return SUPERCUP_YEARS.get(cc, lambda y: y >= 1960)(year)
    if honour == "lc":
        return LEAGUECUP_YEARS.get(cc, lambda y: y >= 1960)(year)
    return True

SPELLS: dict = {}          # coach name -> head-coach jobs [{start, end, club}] from the German articles
SOURCE_YEARS: dict = {}    # coach name -> [[group, year, club]] every title year the sources list

def _by_name(d: dict, name: str):
    """Lookup that survives spelling variants («Zinédine» / «Zinedine»)."""
    if name in d:
        return d[name]
    f = fold(name)
    for k, v in d.items():
        if fold(k) == f:
            return v
    return None

def coach_active(name: str, year: int, facts_by_coach, national: bool | None = None) -> bool:
    """Was this coach a head coach in `year`? Job table first; without one, a title within two years.

    `national`: True = only national-team jobs count, False = only club jobs, None = either."""
    spells = _by_name(SPELLS, name)
    if spells:
        return any(sp["start"] <= year <= sp["end"] and (national is None or is_national_team(sp["club"]) == national) for sp in spells)
    if national:
        return False
    ys = [f["year"] for f in facts_by_coach.get(name, []) if f.get("year")]
    return any(abs(y - year) <= 2 for y in ys)

def source_group_years(coach: str, group: str) -> set:
    return {y for g, y, _c in (_by_name(SOURCE_YEARS, coach) or []) if g == group}

def pick_distractors(q, coaches_by_id, all_new, existing_quiz, facts_by_coach) -> list[str] | None:
    kind = q["kind"]
    answer = q["answer"]
    year = q.get("year")
    honour = q.get("honour")
    club = q.get("club")
    hde = q.get("honour_de") or ""
    female = bool(q.get("female")) or bool(q.get("women_comp"))   # women's competition: women's year sets
    group = honour_group(honour or "")
    used = {fold(answer)}
    out = []

    def add(name: str) -> bool:
        if not name or fold(name) in used:
            return False
        used.add(fold(name))
        out.append(name)
        return len(out) == 3

    def stable(n):
        return hashlib.sha1(f"{q['id']}:{n}".encode()).hexdigest()

    if kind in {"who", "who-nt"}:
        winners = {fold(f["coach"]) for f in facts_by_coach.get("_all", [])
                   if f.get("year") == year and f.get("honour") == honour and fold(f.get("club") or "") == fold(club or "")}
        winners.add(fold(q["coachName"]))
        # A coach with a source entry for this kind of title in this year (at this club or an unknown one) may be right.
        for cname, entries in SOURCE_YEARS.items():
            for g, y, lc in entries:
                if g == group and y == year and (lc is None or not club or clubs_match(club, lc)):
                    winners.add(fold(cname))
        # coaches who won this kind of title in another year first, then coaches who were head coach that year
        same_title = [f["coach"] for f in facts_by_coach.get("_all", [])
                      if honour_group(f.get("honour") or "") == group and f.get("year") != year]
        def female_ok(name):
            if bool(q.get("female")):                 # «Welche Trainerin»: women only
                return name in FEMALE_NAMES
            if q.get("women_comp"):                   # male coach of a women's team: coaches of women's teams
                return name in FEMALE_NAMES or name in WOMEN_TEAM_COACHES
            return name not in FEMALE_NAMES
        everyone = sorted({c["name"] for c in coaches_by_id.values()} | set(GER_COACHES) | set(same_title), key=stable)
        nat = kind == "who-nt"
        tiers = [
            [n for n in everyone if n in set(same_title) and coach_active(n, year, facts_by_coach) and female_ok(n)],
        ]
        if nat:  # a national-team question first gets national-team coaches of that year
            tiers.append([n for n in everyone if coach_active(n, year, facts_by_coach, True) and female_ok(n)])
        tiers.append([n for n in everyone if coach_active(n, year, facts_by_coach) and female_ok(n)])

        for tier in tiers:
            for n in tier:
                if fold(n) in winners:
                    continue
                if add(n) and len(out) == 3:
                    break
            if len(out) == 3:
                break
    elif kind == "club":
        banned_keys = {fold(club)}
        banned_clubs = [club]
        for f in facts_by_coach.get(q["coachName"], []):
            banned_clubs.append(f.get("club") or "")
        banned_clubs += [c for _g, _y, c in (_by_name(SOURCE_YEARS, q["coachName"]) or []) if c]
        banned_keys |= {fold(c) for c in banned_clubs}
        cc = club_country(club)
        def banned(n):
            return fold(n) in banned_keys or any(c and clubs_match(n, c) for c in banned_clubs)
        def ok_club(n):
            return not banned(n) and CLUB_FROM.get(n, 0) <= (year or 0)
        european = honour in {"fcwc", "cl", "ec1", "cwc", "el", "usc"}
        if honour == "acl":
            pools = [ASIAN_CLUBS]
        elif honour == "wp":
            pools = [WORLD_CLUBS]
        elif honour in {"wcup", "wleague"}:
            pools = [WOMEN_CLUBS]
        elif european:
            other = sorted({f["club"] for f in facts_by_coach.get("_all", [])
                            if f.get("honour") == honour and f.get("club") and "nationalmannschaft" not in fold(f["club"])})
            pools = [other, EUROPE_TOP]
        else:
            pools = [COUNTRY_POOLS.get(cc, [])]
        german_used = 0
        for pool in pools:
            for n in sorted(set(pool), key=stable):
                if not ok_club(n):
                    continue
                if cc != "ger" and club_country(n) == "ger":
                    if german_used >= (1 if european else 0):
                        continue
                before = len(out)
                done = add(n)
                if len(out) > before and club_country(n) == "ger":
                    german_used += 1
                if done:
                    break
            if len(out) == 3:
                break
    else:  # year
        y = int(answer)
        same = {f["year"] for f in facts_by_coach.get(q["coachName"], []) if honour_group(f.get("honour") or "") == group}
        same |= {ly for ly, _ in LIVE_FACTS.get((q["coachId"], group), [])}
        same |= source_group_years(q["coachName"], group)  # every year the sources list, not only the parsed ones
        same.add(y)
        cands = sorted(range(max(1950, y - 12), min(2025, y + 12) + 1), key=lambda c: (abs(c - y), c))
        for c in cands:
            if c in same or not year_is_valid(honour, hde, c, female, club or ""):
                continue
            if add(str(c)) and len(out) == 3:
                break
    return out if len(out) == 3 else None

def build_rounds(reviews, coach_of):
    """The round builder of src/server/puzzles/trenerGenius.ts: per round one easy, two medium and one hard
    question in file order, never the same coach twice in a round."""
    pool = [(r["difficulty"], coach_of[r["sourceId"]], r["sourceId"]) for r in reviews if r["sourceId"] in coach_of]
    rounds = []
    while True:
        chosen, used = [], set()
        for level in (1, 2, 2, 3):
            hit = next((i for i, (d, cid, _s) in enumerate(pool) if d == level and cid not in used), None)
            if hit is None:
                return rounds
            d, cid, sid = pool.pop(hit)
            used.add(cid)
            chosen.append(sid)
        rounds.append(chosen)

def simulate_pack(reviews, quiz_by_id):
    return len(build_rounds(reviews, {i: q["coachId"] for i, q in quiz_by_id.items()}))

COACH_GAP_ROUNDS = (6, 4, 2, 1)   # try to keep a coach out of this many following rounds, then relax
FACT_GAP_ROUNDS = 14              # the same fact (coach, kind of title, year) at least this many days apart

def plan_new_reviews(live_reviews, new_reviews, coach_of, fact_of):
    """Order the new reviews so the (unchanged) builder produces well-spread rounds.

    The builder takes the first matching entry in file order. The live reviews keep their positions (the
    81 live rounds stay byte-identical); the new ones are written round by round, so the first entry of a
    level in the remaining pool is the one planned for the next round. Planning rules, in this order:
    four different coaches per round; a coach not again within the next few rounds; the same fact (any
    question type) not within 14 rounds; coaches with the most questions left go first so no coach is
    left over to crowd the last rounds.
    """
    live_rounds = build_rounds(live_reviews, coach_of)
    consumed = {sid for r in live_rounds for sid in r}
    leftover = [r for r in live_reviews if r["sourceId"] in coach_of and r["sourceId"] not in consumed]
    pools = {1: [], 2: [], 3: []}
    for r in sorted(new_reviews, key=lambda r: hashlib.sha1(r["sourceId"].encode()).hexdigest()):
        pools[r["difficulty"]].append(r)
    remaining = Counter(coach_of[r["sourceId"]] for lvl in pools.values() for r in lvl)
    rem_level = Counter((coach_of[r["sourceId"]], lvl) for lvl, rs in pools.items() for r in rs)
    last_coach: dict = {}
    last_fact: dict = {}
    ordered = []
    n_round = 0
    while True:
        chosen, chosen_coaches, picks = [], set(), []
        left = list(leftover)
        for level in (1, 2, 2, 3):
            forced = next((r for r in left if r["difficulty"] == level and coach_of[r["sourceId"]] not in chosen_coaches), None)
            if forced is not None:   # the builder takes live leftovers first: plan around them
                left.remove(forced)
                leftover.remove(forced)
                chosen.append(forced)
                chosen_coaches.add(coach_of[forced["sourceId"]])
                n = fact_of.get(forced["sourceId"])
                if n:
                    last_fact[n] = n_round
                last_coach[coach_of[forced["sourceId"]]] = n_round
                continue
            cands = [r for r in pools[level] if coach_of[r["sourceId"]] not in chosen_coaches]
            pick = None
            for gap in COACH_GAP_ROUNDS + (0,):
                ok = [r for r in cands
                      if n_round - last_coach.get(coach_of[r["sourceId"]], -99) > gap
                      and n_round - last_fact.get(fact_of.get(r["sourceId"]), -99) >= FACT_GAP_ROUNDS]
                if ok:
                    pick = max(ok, key=lambda r: (rem_level[(coach_of[r["sourceId"]], level)], remaining[coach_of[r["sourceId"]]],
                                                  -last_coach.get(coach_of[r["sourceId"]], -99)))
                    break
            if pick is None and cands:   # no fact-safe choice left: relax the fact rule, keep the coach rule
                pick = max(cands, key=lambda r: (n_round - last_fact.get(fact_of.get(r["sourceId"]), -99) >= 3,
                                                 n_round - last_coach.get(coach_of[r["sourceId"]], -99), remaining[coach_of[r["sourceId"]]]))
            if pick is None:
                return live_reviews + ordered + [r for lvl in pools.values() for r in lvl]
            pools[level].remove(pick)
            c = coach_of[pick["sourceId"]]
            remaining[c] -= 1
            rem_level[(c, level)] -= 1
            chosen.append(pick)
            chosen_coaches.add(c)
            picks.append(pick)
            last_coach[c] = n_round
            if fact_of.get(pick["sourceId"]):
                last_fact[fact_of[pick["sourceId"]]] = n_round
        ordered.extend(picks)
        n_round += 1

def spacing_report(rounds, coach_of, fact_of, first_new: int):
    """Counts for the QA report: back-to-back coaches and facts close together among the new rounds."""
    new = rounds[first_new:]
    back_to_back = sum(1 for a, b in zip(new, new[1:]) if {coach_of[x] for x in a} & {coach_of[x] for x in b})
    last: dict = {}
    min_gap = None
    close = 0
    for i, r in enumerate(new):
        for sid in r:
            f = fact_of.get(sid)
            if not f:
                continue
            if f in last:
                gap = i - last[f]
                min_gap = gap if min_gap is None else min(min_gap, gap)
                if gap < FACT_GAP_ROUNDS:
                    close += 1
            last[f] = i
    coach_gaps = []
    lastc: dict = {}
    for i, r in enumerate(new):
        for sid in r:
            c = coach_of[sid]
            if c in lastc:
                coach_gaps.append(i - lastc[c])
            lastc[c] = i
    return {"newRounds": len(new), "roundsSharingACoachWithNext": back_to_back,
            "factRepeatsCloserThan14": close, "minFactGap": min_gap,
            "minCoachGap": min(coach_gaps) if coach_gaps else None,
            "avgCoachGap": round(sum(coach_gaps) / len(coach_gaps), 1) if coach_gaps else None}

def main():
    global MA_BAD_PROMPTS
    MA_BAD_PROMPTS = set()
    mp = ROOT / "raw/genius-ma-prompts.json"
    if mp.exists():
        import json as _json
        MA_BAD_PROMPTS = {fold(x["prompt"]) for x in _json.loads(mp.read_text())}
    _load_live()
    drafts_dir = Path(os.environ.get("GENIUS_OUT", str(ROOT / "raw/genius-drafts")))
    drafts = json.loads((drafts_dir / "questions.json").read_text())
    facts = json.loads((drafts_dir / "facts.json").read_text())
    new_coaches = json.loads((drafts_dir / "new-coaches.json").read_text())
    FEMALE_NAMES.update(f["coach"] for f in facts if f.get("female"))
    WOMEN_TEAM_COACHES.update(f["coach"] for f in facts if f.get("women"))
    for fname, target in (("spells.json", SPELLS), ("source-years.json", SOURCE_YEARS)):
        if (drafts_dir / fname).exists():
            target.update(json.loads((drafts_dir / fname).read_text()))
    quiz = json.loads((REPO / "trenerquiz.json").read_text())
    reviews = json.loads((REPO / "trener-genius.json").read_text())
    coaches = json.loads((REPO / "trenere.json").read_text())

    existing_prompts = {fold(q["prompt"]) for q in quiz}
    existing_ids = {q["id"] for q in quiz}
    counts = Counter(q["coachId"] for q in quiz)
    coaches_by_id = {c["id"]: c for c in coaches}
    orig_coach_ids = set(coaches_by_id)

    # resolve id typo for Helmut Schön
    schon_id = next((c["id"] for c in coaches if "schon" in fold(c["name"]) or "schoen" in c["id"]), "helmut-schoen")
    herberger_id = next((c["id"] for c in coaches if "herberger" in fold(c["name"])), "sepp-herberger")
    weis_id = next((c["id"] for c in coaches if "weisweiler" in fold(c["name"])), "hennes-weisweiler")
    # patch curated ids
    global CURATED
    CURATED = [(n, herberger_id if "Herberger" in n else schon_id if "Schön" in n else weis_id if "Weisweiler" in n else cid,
                y, cl, h, hd, de, en) for n, cid, y, cl, h, hd, de, en in CURATED]

    facts_by_coach = defaultdict(list)
    facts_by_coach["_all"] = []
    for f in facts:
        if fact_ok(f):
            facts_by_coach[f["coach"]].append(f)
            facts_by_coach["_all"].append(f)
    for n, cid, y, cl, h, hd, de, en in CURATED:
        f = {"coach": n, "year": y, "club": cl, "honour": h}
        facts_by_coach[n].append(f)
        facts_by_coach["_all"].append(f)

    collide = Counter()
    by_key = defaultdict(set)
    for f in facts_by_coach["_all"]:
        by_key[(f["year"], f["honour"], fold(f["club"]))].add(f["coach"])
    collide_keys = {k for k, v in by_key.items() if len(v) > 1}

    kept, dropped = [], []
    for q in drafts:
        if fold(q["prompt"]) in MA_BAD_PROMPTS:
            dropped.append((q["id"], "regression: Boss MÅ prompt"))
            continue
        if q["coachId"] in DROP_COACH_IDS or fold(q["coachName"]) in {fold(x) for x in ["Nils Petersen", "Hermann Gerland", "Hermann Stöcker", "Josef Uridil"]}:
            dropped.append((q["id"], "blacklisted coach"))
            continue
        if not fact_ok({"year": q.get("year", 0), "club": q.get("club") or ""}):
            dropped.append((q["id"], "junk club or year"))
            continue
        if q.get("kind") in {"who", "who-nt"} and (q.get("year"), q.get("honour"), fold(q.get("club") or "")) in collide_keys:
            dropped.append((q["id"], "ambiguous title (several coaches)"))
            continue
        if fold(q["prompt"]) in existing_prompts:
            dropped.append((q["id"], "duplicate prompt"))
            continue
        # give-away check
        prompt = f" {fold(q['prompt'])} "
        if f" {fold(q['answer'])} " in prompt:
            dropped.append((q["id"], "answer leaks in prompt"))
            continue
        kept.append(q)

    for q in kept:
        if q["coachId"] == "helmut-schon" and schon_id in coaches_by_id:
            q["coachId"] = schon_id

    def next_id(cid: str) -> str:
        counts[cid] += 1
        qid = f"tq-{cid}-{counts[cid]}"
        while qid in existing_ids:
            counts[cid] += 1
            qid = f"tq-{cid}-{counts[cid]}"
        existing_ids.add(qid)
        return qid

    # Drafts keep their prompts reserved, but IDs are remapped past the live bank.
    for q in kept:
        existing_prompts.add(fold(q["prompt"]))
        q["id"] = next_id(q["coachId"])

    taken_keys = {(q["coachId"], q["year"], honour_group(q["honour"]), "who" if q["kind"] == "who-nt" else q["kind"])
                  for q in kept if q.get("year")}
    curated = curated_questions(existing_prompts, existing_ids, counts, taken_keys)
    # drop curated who if already in bank
    kept.extend(curated)

    # add new coaches that are actually used
    used_ids = {q["coachId"] for q in kept}
    added_coaches = []
    for c in new_coaches:
        if c["id"] in coaches_by_id or c["id"] not in used_ids:
            continue
        if c["id"] in DROP_COACH_IDS:
            continue
        added_coaches.append(c)
        coaches.append(c)
        coaches_by_id[c["id"]] = c

    # drop questions whose coach is still unknown
    final_qs = []
    for q in kept:
        if q["coachId"] == "helmut-schon" and schon_id in coaches_by_id:
            q["coachId"] = schon_id
        if q["coachId"] not in coaches_by_id:
            dropped.append((q["id"], f"unknown coach {q['coachId']}"))
            continue
        final_qs.append(q)

    new_quiz = []
    new_rev = []
    for q in final_qs:
        dists = pick_distractors(q, coaches_by_id, final_qs, quiz, facts_by_coach)
        if not dists:
            dropped.append((q["id"], "no 3 distractors"))
            continue
        # uniqueness of 4 choices
        choices = [q["answer"], *dists]
        if len({fold(x) for x in choices}) != 4:
            dropped.append((q["id"], "duplicate choices"))
            continue
        kind = q["kind"]
        al = aliases_for(q["answer"], kind)
        # Checked by script against the articles, not read by a person: never «verified» (that means two
        # independently documented sources, DATA_STATUSES). The note on each source says so too.
        status = "single_source"
        sources = []
        for s in q["sources"]:
            sources.append({
                "url": s["url"], "title": s["title"], "kind": "web", "accessed": TODAY,
                "note": "Artikkelen nevner året og tittelen i treners seksjon. Automatisk kontroll, ikke lest av et menneske.",
            })
        needles = [str(q["year"])]
        if kind == "club":
            needles.append(q["answer"])
        elif kind in {"who", "who-nt"}:
            needles.append(q["coachName"].split()[-1])
        elif kind == "year":
            needles.append(q["answer"])
        # Tests require mustMention to contain the answer label when it is not the coach.
        if fold(q["answer"]) != fold(q["coachName"]) and q["answer"] not in needles:
            needles.append(q["answer"])
        entry = {
            "id": q["id"], "coachId": q["coachId"], "category": "trener",
            "prompt": q["prompt"],
            "answer": {"label": q["answer"], "aliases": al},
            "fact": q["fact"],
            "difficulty": q["difficulty"],
            "status": status,
            "sources": sources,
            "verify": {"subject": q.get("verify_subject") or coaches_by_id[q["coachId"]]["verify"]["subject"],
                       "mustMention": needles},
        }
        if q.get("era"):
            entry["era"] = q["era"]
        new_quiz.append(entry)
        new_rev.append({
            "sourceId": q["id"],
            "expectedAnswer": q["answer"],
            "difficulty": q["difficulty"],
            "category": q["category"],
            "distractors": dists,
            "fact": q["fact"],
            "reviewedAt": TODAY,
            "sources": [{"title": s["title"], "url": s["url"]} for s in q["sources"]],
        })

    # A coach whose questions were all dropped (no distractors) does not enter the bank.
    played = {q["coachId"] for q in new_quiz}
    added_coaches = [c for c in added_coaches if c["id"] in played]
    coaches[:] = [c for c in coaches if c["id"] in orig_coach_ids or c["id"] in played]
    live_reviews = list(reviews)
    quiz.extend(new_quiz)
    quiz_by_id = {q["id"]: q for q in quiz}
    coach_of = {i: q["coachId"] for i, q in quiz_by_id.items()}
    fact_of = {q["id"]: (q["coachId"], honour_group(q["honour"]), q["year"]) for q in final_qs if q.get("year") and q.get("honour")}
    reviews = plan_new_reviews(live_reviews, new_rev, coach_of, fact_of)
    all_rounds = build_rounds(reviews, coach_of)
    rounds = len(all_rounds)
    live_n = len(build_rounds(live_reviews, coach_of))
    print("spacing", json.dumps(spacing_report(all_rounds, coach_of, fact_of, live_n)))

    (REPO / "trenerquiz.json").write_text(json.dumps(quiz, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (REPO / "trener-genius.json").write_text(json.dumps(reviews, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (REPO / "trenere.json").write_text(json.dumps(coaches, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    with (QA / "trener-genius.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "innhold kort", "svar", "kilde1", "kilde2"])
        w.writeheader()
        for q, r in zip(new_quiz, new_rev):
            srcs = r["sources"]
            w.writerow({
                "id": q["id"],
                "innhold kort": q["prompt"][:180],
                "svar": q["answer"]["label"],
                "kilde1": srcs[0]["url"] if srcs else "",
                "kilde2": srcs[1]["url"] if len(srcs) > 1 else "",
            })

    (ROOT / "dropped" / "genius-dropped.json").write_text(
        json.dumps([{"id": i, "reason": r} for i, r in dropped], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    diffs = Counter(q["difficulty"] for q in new_quiz)
    print("added quiz", len(new_quiz), "by difficulty", dict(diffs))
    print("added reviews", len(new_rev), "new coaches", len(added_coaches))
    print("total quiz", len(quiz), "reviews", len(reviews), "coaches", len(coaches))
    print("packable rounds (all reviews)", rounds, "new rounds est", max(0, rounds - 81))
    print("dropped", len(dropped), Counter(r for _, r in dropped))
    print("new coach ids", [c["id"] for c in added_coaches])

if __name__ == "__main__":
    main()
