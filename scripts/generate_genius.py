#!/usr/bin/env python3
"""Extract stable coaching honours from de/en Wikipedia and draft Genius questions."""
from __future__ import annotations
import json, re, subprocess, unicodedata, hashlib, os
from collections import defaultdict, Counter
from pathlib import Path

ROOT = Path(os.environ.get("GENIUS_ROOT", "/workspace/einstein/quizkaiser-paafyll"))
REPO = Path(os.environ.get("GENIUS_REPO", str(ROOT / "repo")))
WIKI = Path(os.environ.get("GENIUS_WIKI", str(ROOT / "raw/coach-wiki")))
OUT = Path(os.environ.get("GENIUS_OUT", str(ROOT / "raw/genius-drafts")))
try:
    OUT.mkdir(parents=True, exist_ok=True)
except OSError:  # read-only checkout (CI): the unit tests never write drafts
    pass
TODAY = "2026-12-06"
MA_PROMPTS_CANDIDATES = [
    ROOT / "raw/genius-ma-prompts.json",
    Path(__file__).resolve().parent.parent / "tests/fixtures/genius/boss-ma-prompts.json",
]

def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("ß", "ss")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s

def plain_wiki(s: str) -> str:
    s = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\{\{[^}]*\}\}", " ", s)
    s = re.sub(r"'''?|</?[^>]+>", "", s)
    s = re.sub(r"&nbsp;", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower().replace("ß", "ss")

def heading_sections(text: str):
    parts = re.split(r"^(={2,})\s*(.*?)\s*\1[^\n]*$", text, flags=re.M)
    out = [("preamble", 0, parts[0])]
    i = 1
    while i + 2 < len(parts):
        level = len(parts[i])
        title = plain_wiki(parts[i + 1])
        body = parts[i + 2]
        out.append((title, level, body))
        i += 3
    return out

def _is_coach_role_heading(tl: str) -> bool:
    tl = fold(tl)
    if re.search(r"als spieler|as a player|player career", tl) and not re.search(r"als (chef)?trainer|als nationaltrainer", tl):
        return False
    return bool(re.search(
        r"als (chef)?trainer(in)?|als nationaltrainer|titel als trainer|erfolge als trainer|"
        r"titel und auszeichnungen als (chef)?trainer|erfolge \(als trainer|honours? as (a )?manager|"
        r"managerial honours|as (a )?manager|as (head )?coach",
        tl,
    )) and not re.search(r"karriere|laufbahn|werdegang|anfange|anfänge", tl)

def _is_player_heading(tl: str) -> bool:
    tl = fold(tl)
    if _is_coach_role_heading(tl):
        return False
    if re.search(r"als spieler|spielerkarriere|karriere als spieler|player career|erfolge \(als spieler|sektionsleiter", tl):
        return True
    return bool(re.search(r"spieler|player", tl) and not re.search(r"trainer|manager|coach", tl))

def _is_coach_honour_heading(tl: str, in_honours: bool) -> bool:
    if _is_player_heading(tl):
        return False
    if _is_coach_role_heading(tl):
        return True
    if re.fullmatch(r"erfolge|honours?( and awards)?|titel", tl):
        return True
    if in_honours and re.fullmatch(r"trainer|cheftrainer|manager|coach|vereine?|nationalmannschaft|international", tl):
        return True
    return False

def _section_with_children(secs, i: int) -> str:
    """Include a heading's body and descendants, but never a player-role subsection.

    If the heading has an explicit «Als Trainer» child, only that child (and its
    descendants) is kept — a parent «Erfolge» must not inherit «Als Spieler».
    """
    _title, level, body = secs[i]
    coach_parts: list[str] = []
    other_parts: list[str] = []
    j = i + 1
    while j < len(secs) and secs[j][1] > level:
        st = fold(secs[j][0])
        st_level = secs[j][1]
        if _is_player_heading(st):
            j += 1
            while j < len(secs) and secs[j][1] > st_level:
                j += 1
            continue
        if _is_coach_role_heading(st):
            coach_parts.append(_section_with_children(secs, j))
            j += 1
            while j < len(secs) and secs[j][1] > st_level:
                j += 1
            continue
        other_parts.append(secs[j][2])
        j += 1
    if coach_parts:
        return "\n".join(coach_parts)
    return "\n".join([body, *other_parts])

def trainer_honours_section(wikitext: str) -> str:
    secs = heading_sections(wikitext)
    captured = []
    in_honours = False
    i = 0
    while i < len(secs):
        title, level, body = secs[i]
        tl = fold(title)
        if level <= 2 and _is_player_heading(tl):
            in_honours = False
        elif level <= 2 and re.search(r"erfolg|auszeichnung|honour|titel", tl):
            in_honours = True
        elif level <= 2:
            in_honours = False
        if _is_coach_honour_heading(tl, in_honours):
            # Never inherit a subsection of "Titel als Spieler".
            player_anc = False
            lvl = level
            for k in range(i - 1, -1, -1):
                if secs[k][1] < lvl:
                    if _is_player_heading(fold(secs[k][0])):
                        player_anc = True
                        break
                    lvl = secs[k][1]
                    if lvl <= 2:
                        break
            if not player_anc:
                captured.append(_section_with_children(secs, i))
            j = i + 1
            while j < len(secs) and secs[j][1] > level:
                j += 1
            i = j
            continue
        i += 1
    if captured:
        return keep_coach_role_blocks("\n".join(captured))
    buf, take = [], False
    for title, level, body in secs:
        tl = fold(title)
        if level == 2 and re.search(r"trainerkarriere|karriere als trainer|managerial career|management career|coaching career", tl):
            take = True
            buf.append(body)
            continue
        if take and level == 2 and re.search(r"erfolg|auszeichnung|honour", tl):
            buf.append(body)
            continue
        if take and level == 2:
            break
        if take:
            buf.append(body)
    return keep_coach_role_blocks("\n".join(buf))


def strip_non_head_coach_clauses(text: str) -> str:
    """Drop parenthetical/italic years credited as player or assistant, not head coach.

    «1990 (als Co-Trainer)»: the parenthesis belongs to the year before it, so that year goes too."""
    text = re.sub(
        r"(?:(?:\[\[[^\]|]*\|)?(?:19|20)\d{2}(?:/\d{2,4})?(?:\]\])?[\s,]*(?:und\s+)?)+"
        r"\(\s*(?:als co-?trainer(?:in)?|als assistent(?:in)?|als spieler(?:in)?|als verbandsverantwortliche[rn]?)[^()]*\)",
        " ",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\([^()]*(?:als co-?trainer(?:in)?|als spieler(?:in)?|als verbandsverantwortliche[rn]?)[^()]*\)",
        " ",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"''[^']*(?:als co-?trainer(?:in)?|als spieler(?:in)?)[^']*''",
        " ",
        text,
        flags=re.I,
    )
    return text

def keep_coach_role_blocks(text: str) -> str:
    """When a single honour section lists «als Spielerin» then «als Trainerin», keep only the latter."""
    parts = re.split(r"(?m)(?=^;\s*als\s+)", text)
    if len(parts) <= 1:
        return strip_non_head_coach_clauses(text)
    kept: list[str] = []
    saw_role = False
    for part in parts:
        head = fold(part.split("\n", 1)[0])
        if re.search(r"^;\s*als\s+", fold(part.lstrip())[:40] if False else head) or re.match(r";\s*als\s+", part.strip(), re.I):
            saw_role = True
            if re.search(r"als spieler|als co-?trainer", head) and not re.search(r"als (chef)?trainer|als nationaltrainer", head):
                continue
            if re.search(r"als (chef)?trainer|als nationaltrainer", head):
                kept.append(part)
            continue
        kept.append(part)
    if saw_role and any(re.search(r"als (chef)?trainer|als nationaltrainer", fold(p.split(chr(10), 1)[0])) for p in kept if p.strip().startswith(";")):
        # drop a preamble only when a trainer block was kept; keep trainer blocks
        kept = [p for p in kept if not (p.strip() and not p.strip().startswith(";") and saw_role)] or kept
        trainer_only = [p for p in kept if re.search(r"als (chef)?trainer|als nationaltrainer", fold(p.split("\n", 1)[0]))]
        if trainer_only:
            kept = trainer_only
    return strip_non_head_coach_clauses("\n".join(kept))

def parse_year_span(raw: str) -> tuple[int, int] | None:
    s = plain_wiki(raw)
    s = s.replace("–", "-").replace("—", "-").replace("−", "-")
    s = re.sub(r"\s+", "", s)
    m = re.match(r"(?:seit)?(\d{4})(?:-(\d{2}|\d{4})?)?$", s, re.I)
    if not m:
        if re.fullmatch(r"(\d{4})-", s):
            start = int(s[:4])
            return start, 2026
        return None
    start = int(m.group(1))
    end_raw = m.group(2)
    if s.endswith("-") or (s.lower().startswith("seit") and end_raw is None):
        end = 2026
    elif end_raw is None:
        end = start
    elif len(end_raw) == 2:
        end = int(str(start)[:2] + end_raw)
        if end < start:
            end += 100
    else:
        end = int(end_raw)
    if start < 1924:
        return None
    end = min(max(end, start), 2026)
    return start, end

TEAM_STATION_RE = re.compile(
    r"\{\{\s*Team-Station\s*\|\s*([^}|]+)\s*\|(\[\[(?:[^\]|]+\|)?[^\]]+\]\]|[^}|]+)",
    re.I,
)

def parse_trainer_spells(wikitext: str) -> list[dict]:
    """Head-coach jobs: years and club/national team, primarily from trainer_tabelle."""
    spells: list[dict] = []
    m = re.search(r"\|\s*trainer_tabelle\s*=(.*?)(?:\n\s*\|\s*\w|\n\}\})", wikitext, re.S | re.I)
    block = m.group(1) if m else ""
    for sm in TEAM_STATION_RE.finditer(block):
        end_cell = block.find("}}", sm.end())
        cell = fold(sm.group(2) + (block[sm.end():end_cell] if end_cell != -1 else ""))
        # Assistant, youth and amateur jobs are not head-coach jobs (Osieck was Beckenbauer's assistant in 1990).
        if re.search(r"assisten[tz]|co-?trainer|jugend|\bu[-\s]?\d{2}\b|amateure|junioren|nachwuchs|interpreter|scout|castilla|\bii\b|\bam\.|zweite mannschaft|reserves|katalon", cell):
            continue
        span = parse_year_span(sm.group(1))
        club = normalize_club(sm.group(2)) or plain_wiki(sm.group(2)).strip()
        if not span or not club or is_junk_club(club):
            # National teams are in COUNTRIES_NOT_CLUBS / junk; still keep them as spells.
            if not span:
                continue
            club = plain_wiki(sm.group(2)).strip()
            if not club:
                continue
        spells.append({"start": span[0], "end": span[1], "club": club})
    if not spells:
        lead = plain_wiki(wikitext[:8000])
        for sm in re.finditer(
            r"[Vv]on\s+(19\d{2}|20\d{2})\s+bis\s+(19\d{2}|20\d{2})\s+war\s+s[ie]\w*\s+"
            r"(?:die\s+)?(?:erste\s+)?(?:Bundes-?trainer(?:in)?|Nationaltrainer(?:in)?|Cheftrainer(?:in)?)\s+"
            r"(?:der|des|von|beim|bei|f[uü]r)\s+([^\.\n]{3,90})",
            lead,
        ):
            club = normalize_club(sm.group(3)) or sm.group(3)
            club = re.split(r",", club or "")[0].strip()
            if club:
                spells.append({"start": int(sm.group(1)), "end": int(sm.group(2)), "club": club})
    return spells

def country_key(club: str) -> str | None:
    f = fold(club)
    mapping = [
        ("vereinigten staaten", "usa"), ("united states", "usa"),
        ("sudkorea", "kor"), ("südkorea", "kor"),
        ("deutschland", "ger"), ("deutsche", "ger"), ("germany", "ger"),
        ("schweiz", "sui"), ("switzerland", "sui"),
        ("frankreich", "fra"), ("france", "fra"),
        ("england", "eng"), ("italien", "ita"), ("italy", "ita"),
        ("spanien", "esp"), ("spain", "esp"),
        ("niederlande", "ned"), ("nederland", "ned"),
        ("osterreich", "aut"), ("österreich", "aut"),
        ("norwegen", "nor"), ("schweden", "swe"),
        ("danemark", "den"), ("dänemark", "den"),
        ("portugal", "por"), ("brasilien", "bra"), ("argentinien", "arg"),
        ("japan", "jpn"), ("mexiko", "mex"),
    ]
    for needle, key in mapping:
        if needle in f:
            return key
    if re.search(r"\busa\b", f):
        return "usa"
    if "nationalmannschaft" in f or f == "nationalmannschaft":
        return "nt-unspecified"
    return None

def is_national_team(club: str) -> bool:
    f = fold(club)
    if "nationalmannschaft" in f or "national team" in f or "nationalelf" in f:
        return True
    # Bare country names in the trainer table (e.g. «Deutschland», «USA», «Schweiz»).
    return country_key(club) is not None and not re.search(r"\b(fc|sv|sc|vfb|vfl|borussia|united|city|club|academy)\b", f)

def clubs_match(fact_club: str, spell_club: str) -> bool:
    if club_key(fact_club) == club_key(spell_club):
        return True
    a, b = normalize_club(fact_club), normalize_club(spell_club)
    if a and b and fold(a) == fold(b):
        return True
    fa, sa = country_key(fact_club), country_key(spell_club)
    if fa and sa and (fa == sa or fa == "nt-unspecified" or sa == "nt-unspecified"):
        if is_national_team(fact_club) or is_national_team(spell_club) or fact_club == "Nationalmannschaft":
            return True
    # Loose club overlap: «Bayern München» vs «FC Bayern München»
    fa_tok = set(re.findall(r"[a-z0-9]{4,}", club_key(fact_club)))
    sa_tok = set(re.findall(r"[a-z0-9]{4,}", club_key(spell_club)))
    stop = {"fussball", "football", "verein", "club", "calcio"}
    fa_tok -= stop
    sa_tok -= stop
    if fa_tok and sa_tok and (fa_tok <= sa_tok or sa_tok <= fa_tok):
        return True
    return False

def honour_year_allowed(fact: dict, spells: list[dict]) -> bool:
    """A title year must fall inside a head-coach job at that club or national team."""
    if not spells:
        return True
    year, club, honour = fact["year"], fact["club"], fact["honour"]
    national = honour in {"wc", "euro", "confed", "oly"}
    for sp in spells:
        if not (sp["start"] <= year <= sp["end"]):
            continue
        if national:
            if is_national_team(sp["club"]) and (
                club == "Nationalmannschaft" or is_national_team(club) or clubs_match(club, sp["club"])
            ):
                return True
        elif clubs_match(club, sp["club"]):
            return True
    return False

def facts_from_wikitext(wikitext: str, coach: str) -> list[dict]:
    section = trainer_honours_section(wikitext)
    spells = parse_trainer_spells(wikitext)
    return parse_honour_lines(section, coach, spells=spells)

WP_DE = "den Weltpokal (Interkontinental-Pokal)"

NON_TOP_TIER_RX = (
    r"viert?klassig|dritt?klassig|zweitklassig|zweitliga|second division|serie b\b|landesliga|oberliga|"
    r"regionalliga|verbandsliga|amateur|2\.\s*bundesliga|zweite[nr]? bundesliga|2\.\s*liga|zweite liga|"
    r"karibik|caribbean|gold cup"
)

# Facts the source articles list but that Boss QA found to be wrong or contested.
# (coach, honour, years or None, club needle or None, reason)
KNOWN_BAD_FACTS = [
    ("Dino Toppmöller", "sc", None, None, "Luxembourg Supercup 2017 and 2019 were lost finals (Boss QA runde 3)"),
    ("Alex Ferguson", "sc", {1990}, None, "Charity Shield 1990 was shared with Liverpool"),
    ("Fabio Capello", "seriea", {2005, 2006}, "juventus", "Juventus titles annulled (Calciopoli)"),
]

def is_known_bad(f: dict) -> bool:
    for coach, honour, years, needle, _why in KNOWN_BAD_FACTS:
        if fold(f["coach"]) != fold(coach) or f["honour"] != honour:
            continue
        if years is not None and f["year"] not in years:
            continue
        if needle and needle not in fold(f["club"]):
            continue
        return True
    return False

HONOUR_PATTERNS = [
    (r"afc[-\s]?champions[-\s]?league|asiatische[rn]? champions[-\s]?league", "acl", "die AFC Champions League", 2),
    (r"champions[-\s]?league[-\s]sieg(?:er|erin)|\bchampions-league-sieger", "cl", "die Champions League", 1),
    (r"europapokal der landesmeister", "ec1", "den Europapokal der Landesmeister", 2),
    (r"europapokalsieger der pokalsieger|europapokals? der pokalsieger|cup.?winners.?[-\s]?cup", "cwc", "den Europapokal der Pokalsieger", 2),
    (r"uefa[-\s]?cup[-\s]sieg|europa[-\s]?league[-\s]sieg", "el", "die Europa League", 2),
    (r"uefa[-\s]?super[-\s]?cup", "usc", "den UEFA Super Cup", 2),
    (r"weltpokal|interkontinental|intercontinental", "wp", WP_DE, 2),
    (r"klub[-\s]?weltmeister|fifa-klub-weltmeister", "fcwc", "die Klub-Weltmeisterschaft", 2),
    (r"(?<!vize)(?<!vize-)europameister(?!schaft der)", "euro", "die Europameisterschaft", 1),
    (r"(?<!vize)(?<!vize-)weltmeister(?!schaft der vereine|schaft der frauen, nur als spieler)", "wc", "die Weltmeisterschaft", 1),
    (r"confed(?:erations)?[-\s]?cup", "confed", "den Confederations Cup", 2),
    (r"olympia(?:sieg|gold)|olympischen spielen", "oly", "olympisches Gold", 2),
    (r"premier league", "pl", "die Premier League", 1),
    (r"la liga|spanischer meister", "laliga", "die spanische Meisterschaft", 1),
    (r"serie a|italienischer meister", "seriea", "die italienische Meisterschaft", 1),
    (r"t[üu]rkischer meister", "tr", "die türkische Meisterschaft", 2),
    (r"schottischer meister", "sco", "die schottische Meisterschaft", 2),
    (r"portugiesischer meister", "por", "die portugiesische Meisterschaft", 2),
    (r"belgischer meister", "bel", "die belgische Meisterschaft", 2),
    (r"griechischer meister", "gre", "die griechische Meisterschaft", 2),
    (r"ligue 1|franz[oö]sischer meister", "l1", "die französische Meisterschaft", 2),
    (r"eredivisie|niederl[aä]ndischer meister", "erediv", "die niederländische Meisterschaft", 2),
    (r"[öo]sterreichischer meister", "at", "die österreichische Meisterschaft", 2),
    (r"schweizer meister", "ch", "die Schweizer Meisterschaft", 3),
    (r"ddr-meister", "ddr", "die DDR-Meisterschaft", 2),
    (r"dfb-pokal der frauen|frauenpokal", "wcup", "den DFB-Pokal der Frauen", 2),
    (r"frauen-bundesliga|meister der frauen", "wleague", "die Frauen-Bundesliga", 2),
    (r"coppa italia|coppa-italia", "coppa", "die Coppa Italia", 2),
    (r"fa cup", "facup", "den FA Cup", 2),
    (r"ligapokal", "lc", "den Ligapokal", 3),
    (r"supercupsieger|supercup|community shield|dfl-supercup|supercopa", "sc", "den Supercup", 3),
    (r"fdgb-pokal", "fdgb", "den FDGB-Pokal", 3),
    (r"aufstieg in die bundesliga(?!\w)", "prom", "den Aufstieg in die Bundesliga", 3),
    (r"dfb-pokal(?! der junioren)|dfl-pokal", "cup", "den DFB-Pokal", 2),
    (r"t[üu]rkischer pokalsieger", "cup", "den türkischen Pokal", 2),
    (r"schottischer pokalsieger", "cup", "den schottischen Pokal", 2),
    (r"coupe de france|fran[zç]osischer pokalsieger", "cup", "den französischen Pokal", 2),
    (r"copa del rey", "cup", "die Copa del Rey", 2),
    (r"ta[cç]a de portugal|portugiesischer pokalsieger", "cup", "den portugiesischen Pokal", 2),
    (r"knvb-?beker|niederl[aä]ndischer pokalsieger", "cup", "den niederländischen Pokal", 2),
    (r"\b(pokalsieger|pokalsieg)\b", "cup", "den Pokal", 2),
    (r"\bmeister\b|meisterschaft|deutscher meister", "league", "die Meisterschaft", 1),
]

CLUB_ALIASES = {
    "borussia dortmund": "Borussia Dortmund", "bvb": "Borussia Dortmund",
    "fc liverpool": "FC Liverpool", "liverpool": "FC Liverpool",
    "fc bayern munchen": "FC Bayern München", "fc bayern": "FC Bayern München",
    "bayern munchen": "FC Bayern München", "bayern": "FC Bayern München",
    "1. fsv mainz 05": "1. FSV Mainz 05", "mainz 05": "1. FSV Mainz 05",
    "borussia monchengladbach": "Borussia Mönchengladbach", "monchengladbach": "Borussia Mönchengladbach",
    "bayer 04 leverkusen": "Bayer 04 Leverkusen", "bayer leverkusen": "Bayer 04 Leverkusen",
    "leverkusen": "Bayer 04 Leverkusen", "rb leipzig": "RB Leipzig",
    "eintracht frankfurt": "Eintracht Frankfurt", "hamburger sv": "Hamburger SV", "hsv": "Hamburger SV",
    "fc schalke 04": "FC Schalke 04", "schalke 04": "FC Schalke 04", "schalke": "FC Schalke 04",
    "vfb stuttgart": "VfB Stuttgart", "werder bremen": "Werder Bremen",
    "1. fc koln": "1. FC Köln", "1. fc kaiserslautern": "1. FC Kaiserslautern",
    "1. fc nurnberg": "1. FC Nürnberg", "hertha bsc": "Hertha BSC",
    "vfl wolfsburg": "VfL Wolfsburg", "tsg 1899 hoffenheim": "TSG 1899 Hoffenheim",
    "sc freiburg": "SC Freiburg", "real madrid": "Real Madrid", "fc barcelona": "FC Barcelona",
    "barcelona": "FC Barcelona", "juventus": "Juventus Turin", "juventus turin": "Juventus Turin",
    "ac mailand": "AC Mailand", "ac milan": "AC Mailand", "inter mailand": "Inter Mailand",
    "internazionale": "Inter Mailand", "as rom": "AS Rom", "ssc neapel": "SSC Neapel",
    "chelsea": "Chelsea FC", "chelsea fc": "Chelsea FC", "manchester united": "Manchester United",
    "manchester city": "Manchester City", "arsenal": "FC Arsenal", "fc arsenal": "FC Arsenal",
    "tottenham": "Tottenham Hotspur", "ajax amsterdam": "Ajax Amsterdam", "ajax": "Ajax Amsterdam",
    "psv eindhoven": "PSV Eindhoven", "benfica": "Benfica Lissabon", "fc porto": "FC Porto",
    "olympique lyon": "Olympique Lyon", "olympique marseille": "Olympique Marseille",
    "paris saint-germain": "Paris Saint-Germain", "psg": "Paris Saint-Germain",
    "feyenoord": "Feyenoord Rotterdam", "feyenoord rotterdam": "Feyenoord Rotterdam",
    "club brugge": "Club Brügge", "anderlecht": "Anderlecht",
    "celtic": "Celtic Glasgow", "rangers": "Glasgow Rangers",
    "atletico madrid": "Atlético Madrid", "sevilla": "FC Sevilla",
    "valencia": "FC Valencia", "napoli": "SSC Neapel", "roma": "AS Rom",
    "lazio": "Lazio Rom", "ss lazio": "Lazio Rom",
    "bayern munich": "FC Bayern München", "inter milan": "Inter Mailand", "inter": "Inter Mailand",
    "milan": "AC Mailand", "juventus fc": "Juventus Turin", "as roma": "AS Rom", "ssc napoli": "SSC Neapel",
    "cologne": "1. FC Köln", "fc cologne": "1. FC Köln", "sporting cp": "Sporting Lissabon",
    "paris saint germain": "Paris Saint-Germain", "atletico de madrid": "Atlético Madrid",
    "bayer leverkusen": "Bayer 04 Leverkusen", "borussia monchengladbach": "Borussia Mönchengladbach",
    "deutsche fußballnationalmannschaft": "die deutsche Nationalmannschaft",
    "deutsche nationalmannschaft": "die deutsche Nationalmannschaft",
}

def club_key(raw: str) -> str:
    return re.sub(r"\s+", " ", fold(raw)).strip(" ,;.:-–")

def is_junk_club(raw: str) -> bool:
    f = club_key(raw)
    if not f:
        return True
    if f in JUNK_CLUB or f in COUNTRIES_NOT_CLUBS:
        return True
    if f.startswith("als ") or f.startswith("als") and "spieler" in f:
        return True
    if "verbandsverantwort" in f or "technischer direktor" in f or "co-trainer" in f:
        return True
    if re.match(r"^(ab|seit|bis|und|oder|mit|beide|alle)\b", f):
        return True
    if re.match(r"^\d", f):
        return True
    return False

def normalize_club(raw: str) -> str | None:
    p = plain_wiki(raw)
    f = club_key(p)
    if not f or is_junk_club(p):
        return None
    if f in CLUB_ALIASES:
        return CLUB_ALIASES[f]
    for key, val in sorted(CLUB_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if key in f:
            return val
    if len(p) >= 3 and len(p) < 60:
        return p.strip(" ,;.:")
    return None

def extract_years(s: str) -> list[int]:
    """Calendar end-year of a season. '1998/99' and '1998/1999' become 1999 only, never 1998."""
    out: list[int] = []
    consumed: list[tuple[int, int]] = []

    def add(y: int) -> None:
        if 1924 <= y <= 2025 and y not in out:
            out.append(y)

    for m in re.finditer(r"\b(19\d{2}|20\d{2})\s*/\s*(\d{2}|\d{4})\b", s):
        a, b = m.group(1), m.group(2)
        start = int(a)
        if len(b) == 2:
            end = int(a[:2]) * 100 + int(b)
            if start == 1999 and int(b) == 0:
                end = 2000
            # 1998/00 typo; 1999/00 → 2000 already handled
        else:
            end = int(b)
        add(end)
        consumed.append(m.span())
    for m in re.finditer(r"\b(19[2-9]\d|20[0-2]\d)\b", s):
        if any(m.start() >= a and m.end() <= b for a, b in consumed):
            continue
        add(int(m.group(1)))
    return out

COUNTRIES_NOT_CLUBS = {
    "deutschland","spanien","italien","england","portugal","frankreich","niederlande","osterreich","österreich",
    "schweiz","brasilien","argentinien","schottland","irland","wales","belgien","turkei","türkei","danemark",
    "dänemark","schweden","norwegen","polen","russland","ungarn","tschechien","kroatien","griechenland",
    "japan","china","usa","mexiko","international","nationalmannschaft","verein","vereine","bundesliga",
    "dfb-pokal","serie a","premier league","la liga","eredivisie","ligue 1",
}
JUNK_CLUB = {"fussball","fußball","fußballspieler","fussballspieler","sport","manner","männer","pdf","mb","spiele",
             "1:3","3:2","mitgliedsnummer","als trainer","als trainerin","als spieler","als spielerin",
             "als co-trainerin","sowie 1989","co-trainerin","verbandsverantwortlicher",
             "englisch","ab 2018","einzel-auszeichnungen","auszeichnungen"} | COUNTRIES_NOT_CLUBS

def parse_year_club_pairs(tail: str, default_club: str | None) -> list[tuple[int, str]]:
    parts = re.split(r"(\([^)]*\))", tail)
    pairs = []
    pending_years: list[int] = []
    for part in parts:
        part = part.strip(" ,;")
        if not part:
            continue
        if part.startswith("(") and part.endswith(")"):
            inner = part[1:-1]
            if re.fullmatch(r"[\d\s,/]+", inner):
                pending_years.extend(extract_years(inner))
                continue
            name = re.sub(r"^(beide|alle|mit)\s+", "", inner, flags=re.I)
            clubs = []
            for chunk in re.split(r",|;| und ", name):
                c = normalize_club(chunk)
                if c and not is_junk_club(c):
                    clubs.append(c)
            if not clubs and default_club:
                clubs = [default_club]
            if clubs and pending_years:
                for y in pending_years:
                    for c in clubs:
                        pairs.append((y, c))
                pending_years = []
            continue
        years = extract_years(part)
        if years:
            pending_years.extend(years)
    if pending_years and default_club:
        for y in pending_years:
            pairs.append((y, default_club))
    return pairs

MIXED_SPLIT_RX = re.compile(
    r"\s+und\s+(?=(?:[a-zäöüß]+ischer\s+)?(?:Pokalsieger|Meister|Supercupsieger|Ligapokalsieger)\b)"
)

def club_hint(plain: str) -> str | None:
    """Club named inside the bullet itself: «2007: Schweizer Meister (FC Zürich)» or «… mit Borussia Dortmund»."""
    m = re.search(r"\(([^()]{3,60})\)\s*$", plain) or re.search(r"\bmit (?:dem |der |den )?([A-ZÄÖÜ][^,;()]{2,50})$", plain)
    if not m:
        return None
    c = normalize_club(m.group(1))
    return c if c and not is_junk_club(c) else None

def split_mixed_title_clauses(text: str) -> str:
    """«Club: türkischer Pokalsieger 1984/85 und türkischer Meister 1986/87» is two titles.

    Without the split the first honour keyword decides the label of every year on the line.
    """
    out = []
    for line in text.splitlines():
        if line.lstrip().startswith("*") and ":" in line:
            head, tail = line.split(":", 1)
            tail_plain = plain_wiki(tail)
            parts = MIXED_SPLIT_RX.split(tail_plain)
            if len(parts) > 1 and all(re.search(r"\d{4}", x) for x in parts):
                out.extend(f"{head}: {x.strip()}" for x in parts)
                continue
        out.append(line)
    return "\n".join(out)

def parse_honour_lines(section: str, coach: str, spells: list[dict] | None = None) -> list[dict]:
    facts = []
    default_club = None
    skip_player_block = False
    section = split_mixed_title_clauses(strip_non_head_coach_clauses(section))
    for raw_line in section.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("<!--") or line.startswith("<!"):
            continue
        bold = re.match(r"^'{3}\s*(.+?)\s*'{3}\s*$", line)
        if line.startswith(";") or bold:
            ctx = re.search(r"\(alle (?:mit )?([^)]+)\)", line, re.I)
            if ctx:
                default_club = normalize_club(ctx.group(1))
                continue
            heading = plain_wiki(bold.group(1) if bold else re.sub(r"^;\s*", "", line))
            hf = fold(heading)
            if re.search(r"^als spieler|^als co-?trainer", hf) and not re.search(r"als (chef)?trainer|als nationaltrainer", hf):
                skip_player_block = True
                continue
            if re.search(r"^als (chef)?trainer|^als nationaltrainer", hf):
                skip_player_block = False
                continue
            if heading and hf not in COUNTRIES_NOT_CLUBS and "nationalmannschaft" not in hf and "auszeichnung" not in hf:
                cand = normalize_club(heading)
                if cand and fold(cand) not in COUNTRIES_NOT_CLUBS and fold(cand) not in JUNK_CLUB:
                    default_club = cand
            elif hf in COUNTRIES_NOT_CLUBS:
                default_club = None  # a new country block: the previous «(alle X)» no longer applies
            continue
        ctx = re.search(r"^\(alle (?:mit )?([^)]+)\)", plain_wiki(line), re.I)  # also «<small>(alle FC Porto)</small>»
        if ctx:
            default_club = normalize_club(ctx.group(1))
            continue
        # Plain club headings («[[FC Schalke 04]]:», «Hertha BSC:») set the club for the bullets below.
        # Without this, a year on a spell boundary (Stevens 2002, Mourinho 2004) lost its club and the fact.
        if not line.startswith(("*", "=", "{", "|", "<", "#")) and line.endswith(":") and len(line) < 90:
            heading = plain_wiki(line[:-1])
            hf = fold(heading)
            if re.search(r"^als spieler|^als co-?trainer", hf) and not re.search(r"als (chef)?trainer|als nationaltrainer", hf):
                skip_player_block = True
                default_club = None
            elif re.search(r"^als (chef)?trainer|^als nationaltrainer", hf):
                skip_player_block = False
            elif hf in COUNTRIES_NOT_CLUBS or "nationalmannschaft" in hf or "auszeichnung" in hf or not heading:
                default_club = None
            else:
                cand = normalize_club(heading)
                if cand and fold(cand) not in COUNTRIES_NOT_CLUBS and fold(cand) not in JUNK_CLUB:
                    default_club = cand
            continue
        if not re.match(r"^\*", line):
            continue
        if skip_player_block:
            continue
        line = re.sub(r"\[https?://[^\]]*\]|https?://\S+", " ", line)
        plain = plain_wiki(line)
        if not plain:
            continue
        if re.search(r"\b(wurde|trainierte|wechselte|betreute|ging|legte|begann)\b", plain, re.I) and not re.search(r"Sieger|Meister|Aufstieg|Pokalsieger", plain):
            continue
        # Strip runner-up clauses, keep real titles on the same bullet.
        # Drop runner-up, third/fourth, qualification, unofficial and non-head-coach clauses
        # so their years are not taken as titles (NATIONALTEAM / SPIELER).
        plain = re.sub(r"(und\s+)?(Vize[- ]?Weltmeister(?:in)?|Vize[- ]?Europameister(?:in)?|WM[- ]?Zweiter|WM[- ]?Dritter|WM[- ]?Vierter|EM[- ]?Zweiter|EM[- ]?Dritter|Weltmeisterschafts-Vierter|Pel[eé]-Cup|Senioren-WM)[^,;]*", " ", plain, flags=re.I)
        # Compound runner-up titles ("Bundesliga-Vize-Meister") must not become wins.
        # A mixed line ("Pokalsieger und Vizemeister 1976") keeps the real cup after this strip.
        if re.search(r"vize[- ]?(meister|pokalsieger|weltmeister|europameister)|vizemeister", fold(plain)):
            cleaned = re.sub(r"vize[- ]?(meister(?:in)?|pokalsieger(?:in)?|weltmeister(?:in)?|europameister(?:in)?)|vizemeister(?:in)?", " ", fold(plain))
            if not re.search(r"(pokalsieger|(?<!vize)(?<!vize-)meister|weltmeister|europameister|sieger)", cleaned):
                continue
            plain = re.sub(r"vize[- ]?(meister(?:in)?|pokalsieger(?:in)?|weltmeister(?:in)?|europameister(?:in)?)|vizemeister(?:in)?", " ", plain, flags=re.I)
        if re.search(r"\bzweiter\b|\bzweite[rs]?\s+platz|\bfinalist\b|runner-?up", fold(plain)) and not re.search(r"pokalsieger", fold(plain)):
            continue
        plain = re.sub(r"Qualifikation zur[^,;]*", " ", plain, flags=re.I)
        # Keep only the clause that is explicitly as head coach when the line mixes roles.
        if re.search(r"als Verbandsverantwortliche[rn]?|als Co-Trainer(?:in)?|als Technischer Direktor|als Spieler(?:in)?", plain, re.I):
            parts = re.split(r",|;| sowie ", plain)
            kept = []
            for part in parts:
                if re.search(r"als Verbandsverantwortliche[rn]?|als Co-Trainer(?:in)?|als Technischer Direktor|als Spieler(?:in)?", part, re.I):
                    continue
                kept.append(part)
            if not kept:
                continue
            plain = ", ".join(kept)
        pl = fold(plain)
        pl = re.sub(r"(und\s+)?(vize[-\s]?weltmeister|vize[-\s]?europameister|wm[-\s]?zweiter|wm[-\s]?dritter)[^,;]*", " ", pl)
        if re.search(r"finalist|verlorene[sr]? finale|zwei(ter|te) platz|dritte[sr]? platz|platz\s*3|3\.[-\s]?platz", pl) and not re.search(r"sieger|meister", pl):
            continue
        # Individual awards are not titles (AUSZEICHNUNG).
        if re.search(r"trainer des monats|trainerin des monats|manager of the month|manager of the season|manager of the year|trainer des jahres|trainerin des jahres|trainer der saison|trainerin der saison|coach of the year|welttrainer|fu(ss|ß)baller des jahres|auszeichnung", pl):
            continue
        # Annulled titles (Calciopoli), lost finals, lower tiers and non-comparable competitions
        # are not titles. Boss QA round 3 (AUSZEICHNUNG/ANNULLERT, FINALIST, EBENE).
        if re.search(r"aberkennung|aberkannt|annulliert|calciopoli|fu(ss|ß)ball-skandal", pl):
            continue
        if re.search(r"\bfinale\b|pokalfinale|\bfinals\b", pl) and not re.search(r"sieg|gewann|gewinn|gewonnen|meister", pl):
            continue
        if re.search(NON_TOP_TIER_RX, pl) and not re.search(r"ddr-oberliga", pl):
            continue
        # Titles as a player, not as coach (SPIELER).
        if re.search(r"als spieler(in)?\b|im jugend|a-jugend|b-jugend|\bu[-\s]?(?:1[5-9]|2[0-3])\b|junioren(meister|pokal)|youth league", pl) and not re.search(r"als (chef)?trainer(in)?|als manager", pl):
            continue
        if re.search(r"technischer direktor|co-trainer|assistenztrainer|assistent trainer", pl):
            continue
        honour = hde = None
        diff = 2
        for rx, hid, hde0, d0 in HONOUR_PATTERNS:
            if re.search(rx, pl):
                honour, hde, diff = hid, hde0, d0
                break
        if not honour:
            continue
        # Promotion to 2./3. Liga or regional/youth cups are not Bundesliga/Pokal titles (EBENE).
        if honour == "cup" and re.search(r"frauen", fold(line) + " " + pl):
            honour, hde = "wcup", "den DFB-Pokal der Frauen"
        if honour == "prom":
            continue
        if honour == "cup" and re.search(r"landespokal|sachsenpokal|bayernpokal|niedersachsenpokal|wfpokal|regionalliga|junioren|a-jugend|verbandspokal|berliner\s+pokal|hessenpokal|westfalenpokal|niederrheinpokal", pl):
            continue
        if honour == "league" and re.search(r"regionalliga|oberliga|2\.?\s*bundesliga|3\.?\s*liga|jugend|u-?1[679]|youth", pl):
            continue
        national = honour in {"wc", "euro", "confed", "oly"}
        tail_m = re.search(r":\s*(.*)$", line)
        tail = tail_m.group(1) if tail_m else re.sub(r"^\*\s*", "", line)
        pairs = parse_year_club_pairs(plain_wiki(tail), default_club)
        if not pairs:
            years = extract_years(plain)
            hint = club_hint(plain)
            if years and spells:
                inferred = []
                for y in years:
                    hits = [sp for sp in spells if sp["start"] <= y <= sp["end"]]
                    if national:
                        hits = [sp for sp in hits if is_national_team(sp["club"])]
                    else:
                        hits = [sp for sp in hits if not is_national_team(sp["club"])]
                    if national and hits:
                        inferred.append((y, "Nationalmannschaft"))  # the spell names the country, not a club
                    elif len({club_key(sp["club"]) for sp in hits}) == 1:
                        inferred.append((y, hits[0]["club"]))
                    elif hint and any(clubs_match(hint, sp["club"]) for sp in hits):
                        inferred.append((y, next(sp["club"] for sp in hits if clubs_match(hint, sp["club"]))))
                    elif default_club:
                        inferred.append((y, default_club))
                    elif national:
                        inferred.append((y, "Nationalmannschaft"))
                pairs = inferred
            elif years and national:
                pairs = [(y, "Nationalmannschaft") for y in years]
            elif years and default_club:
                pairs = [(y, default_club) for y in years]
        if not pairs:
            continue
        seen = set()
        for year, club in pairs:
            if year > 2025:
                continue
            if club != "Nationalmannschaft" and is_junk_club(club):
                continue
            if honour == "prom":
                cf = fold(club)
                if not re.search(r"bayern|dortmund|leverkusen|leipzig|frankfurt|stuttgart|bremen|koln|köln|schalke|hamburg|wolfsburg|monchengladbach|mönchengladbach|mainz|freiburg|hoffenheim|augsburg|union berlin|hertha|bochum|furth|fürth|dusseldorf|düsseldorf|bielefeld|nurnberg|nürnberg|kaiserslautern|1860|braunschweig|rostock|paderborn|darmstadt|heidenheim|st.? pauli|gladbach", cf):
                    continue
            if club in {"Fußball", "Fußballspieler", "Sport", "Männer", "Fussball", "PDF", "2 MB"}:
                continue
            is_nation = club == "Nationalmannschaft" or "nationalmannschaft" in fold(club)
            if honour in {"wc", "euro", "confed", "oly"} and not is_nation:
                continue
            if honour not in {"wc", "euro", "confed", "oly"} and is_nation and honour in {"league", "cl", "el", "cup", "prom"}:
                continue
            if (year, club, honour) in seen:
                continue
            seen.add((year, club, honour))
            hde_use = hde
            fh = honour
            if fh == "el":
                hde_use = "den UEFA-Pokal" if year <= 2009 else "die Europa League"
            # The Weltpokal (Intercontinental Cup, to 2004) is not the FIFA Club World Cup.
            if fh == "fcwc" and (year < 2000 or 2001 <= year <= 2004):
                fh, hde_use = "wp", WP_DE
            if fh == "wp" and year > 2004:
                continue
            if fh == "cl" and year <= 1992:
                fh, hde_use = "ec1", "den Europapokal der Landesmeister"
            if fh == "cwc" and year > 1999:
                continue
            # A women's national-team title of a (male) coach: «Europameister der Frauen 1989».
            women = fh in {"wc", "euro"} and bool(re.search(r"frauen", fold(plain)) or
                                                   any("frauen" in fold(sp["club"]) for sp in (spells or []) if sp["start"] <= year <= sp["end"]))
            facts.append({
                "coach": coach, "year": year, "club": club, "honour": fh,
                "honour_de": hde_use, "difficulty": diff, "source_line": plain, "women": women,
            })
    if spells:
        facts = [f for f in facts if honour_year_allowed(f, spells)]
    facts = [f for f in facts if not is_known_bad(f)]
    return facts

def article_text(lang: str, title: str) -> tuple[str, str, str] | None:
    safe = f"{lang}__" + title.replace("/", "_").replace(" ", "_")
    raw = WIKI / f"{safe}.wiki"
    meta = WIKI / f"{safe}.json"
    if not raw.exists():
        cands = [c for c in WIKI.glob(f"{lang}__*{title.split(' (')[0].replace(' ', '_')}*") if c.suffix == ".wiki"]
        if not cands:
            return None
        raw = cands[0]
        meta = raw.with_suffix(".json")
    if not raw.exists() or raw.stat().st_size < 200:
        return None
    wt = raw.read_text(errors="replace")
    resolved, extract = title, ""
    if meta.exists():
        try:
            m = json.loads(meta.read_text())
            if m.get("missing"):
                return None
            resolved = m.get("resolved") or title
            extract = m.get("extract") or ""
        except Exception:
            pass
    return resolved, wt, extract

def mentions(text: str, *needles: str) -> bool:
    f = fold(text)
    return all(fold(n) in f for n in needles if n)

EXISTING_PROMPTS = set()
EXISTING_IDS = set()
MA_BAD_PROMPTS = set()
LIVE_KEYS: set = set()        # (coachId, year, group, kind) already asked in the live bank
LIVE_FACTS: dict = defaultdict(list)  # (coachId, group) -> [(year, club or None)]

LEAGUE_HONOURS = {"league", "laliga", "seriea", "pl", "l1", "erediv", "at", "ch", "ddr", "tr", "sco", "por", "bel", "gre", "wleague"}
CUP_HONOURS = {"cup", "wcup", "coppa", "facup", "fdgb"}

# --- «All years in the sources» ----------------------------------------------------------------
# The strict parser drops anything it cannot place (spell boundaries, unknown honour names). The
# year rules (one right year per question, no distractor that is also true) must not depend on that,
# so this second, deliberately generous reader collects every title year per honour group from the
# German honours section and the English «Honours» section (Boss QA round 4).
EN_GROUP_RULES = [
    (r"uefa super cup|european super cup", "usc"),
    (r"intercontinental|club world cup|world club cup|fifa club", "world"),
    (r"afc champions", "acl"),
    (r"cup winners|cupwinners", "cwc"),
    (r"champions league|european cup|champion clubs", "ec"),
    (r"uefa cup|europa league|fairs cup|conference league", "el"),
    (r"confederations", "confed"),
    (r"olympic", "oly"),
    (r"super ?cup|supercopa|supercoppa|community shield|charity shield|supertaca|trophee des champions|cruyff shield|johan cruyff|super kupa|siege? des champions", "sc"),
    (r"league cup|coupe de la ligue|ligapokal|efl cup|carabao|taca da liga|copa de la liga", "lc"),
    (r"world cup", "wc"),
    (r"european championship|uefa euro|nations league|africa cup|asian cup|copa america", "euro"),
    (r"\bcup\b|copa|coupe|coppa|taca|pokal|beker|kupa|\bfa cup\b|\bkup\b", "cup"),
    (r"league|liga|serie a|bundesliga|eredivisie|ligue 1|division|premiership|championship|super lig|nationalliga|scudetto|meister", "league"),
]
LOOSE_SKIP_RX = (r"promotion|aufstieg|runner|second place|silver|third place|bronze|finalist|vize|zweiter|dritter|vierter|fourth|"
                 r"manager of|coach of|player of|trainer des|trainer der|award|auszeichnung|top scor|golden|individual|"
                 r"hall of fame|order of|knight|officer|commander|record")

def _strip_wiki_noise(s: str) -> str:
    s = re.sub(r"<ref[^>]*?/>|<ref[^>]*>.*?</ref>", " ", s, flags=re.S)
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.S)
    for _ in range(4):
        s = re.sub(r"\{\{[^{}]*\}\}", " ", s)
    return s

def _years_loose(tail: str) -> list[int]:
    """Season ranges («2005–06», «2005/06») give the end year; single years stay as they are."""
    out: list[int] = []
    consumed: list[tuple[int, int]] = []
    for m in re.finditer(r"\b(19\d{2}|20\d{2})\s*[/–—-]\s*(\d{4}|\d{2})\b", tail):
        start, b = int(m.group(1)), m.group(2)
        end = int(b) if len(b) == 4 else (start // 100) * 100 + int(b)
        if len(b) == 2 and end < start:
            end += 100
        if end - start > 1:  # a span of years («1996–2002»), not a season: keep both ends
            out.extend([start, end])
        else:
            out.append(end)
        consumed.append(m.span())
    for m in re.finditer(r"\b(19[2-9]\d|20[0-2]\d)\b", tail):
        if any(a <= m.start() and m.end() <= b for a, b in consumed):
            continue
        out.append(int(m.group(1)))
    return [y for y in dict.fromkeys(out) if 1924 <= y <= 2026]

def _group_of_label(label: str, lang: str) -> str | None:
    lf = fold(label)
    if lang == "en":
        for rx, grp in EN_GROUP_RULES:
            if re.search(rx, lf):
                return grp
        return None
    for rx, hid, _hde, _d in HONOUR_PATTERNS:
        if re.search(rx, lf):
            if hid == "prom":
                return None
            return honour_group(hid)
    return None

def loose_honour_entries(text: str, lang: str) -> list[tuple[str, int, str | None]]:
    """(group, year, club or None) for every title bullet in an honours section, without the strict filters."""
    out: list[tuple[str, int, str | None]] = []
    club = None
    sec_skip = False    # inside a «Player» / «Assistant» section (set by == headings)
    blk_skip = False    # inside a bold «Individual» block
    for raw in _strip_wiki_noise(text).splitlines():
        line = raw.strip()
        if not line:
            continue
        hm = re.match(r"^=+\s*(.+?)\s*=+$", line)
        if hm:
            hl = fold(plain_wiki(hm.group(1)))
            sec_skip = bool(re.search(r"assistant|co-?trainer|interpreter|player|spieler|youth|jugend|individual|auszeichnung|statistic|record|reference", hl))
            blk_skip = False
            club = None
            continue
        bold = re.match(r"^'{3}\s*(.+?)\s*'{3}:?$", line)
        if line.startswith(";") or bold:
            head = plain_wiki(bold.group(1) if bold else line.lstrip(";").strip())
            hf = fold(head)
            if re.search(r"individual|auszeichnung|^als spieler|player|assistant", hf):
                blk_skip = True
                club = None
            else:
                blk_skip = False
                ctx = re.search(r"\(alle (?:mit )?([^)]+)\)", head, re.I)
                club = (normalize_club(ctx.group(1)) if ctx else None) or (normalize_club(head) if hf not in COUNTRIES_NOT_CLUBS and hf not in {"international"} else None)
            continue
        pl = plain_wiki(line)
        ctx = re.match(r"^\(alle (?:mit )?([^)]+)\)", pl, re.I)
        if ctx:
            club = normalize_club(ctx.group(1))
            continue
        if not line.startswith(("*", "#")):
            if line.endswith(":") and len(line) < 90:
                head = plain_wiki(line[:-1])
                hf = fold(head)
                club = None if (hf in COUNTRIES_NOT_CLUBS or not head or "auszeichnung" in hf) else normalize_club(head)
            continue
        if sec_skip or blk_skip:
            continue
        body = re.sub(r"^[*#]+\s*", "", pl)
        if re.search(LOOSE_SKIP_RX, fold(body)):
            continue
        label, sep, tail = body.partition(":")
        if not sep:
            continue
        grp = _group_of_label(label, lang)
        if not grp:
            continue
        yrs = _years_loose(tail)
        if not yrs:
            continue
        tail_c = re.sub(r"\s+", " ", tail).strip()
        by_year = {}
        for py, pc in parse_year_club_pairs(tail_c, club):
            by_year.setdefault(py, pc)
        hint = club_hint(tail_c)
        for y in yrs:
            out.append((grp, y, by_year.get(y) or hint or club))
    return out

def en_honours_section(wikitext: str) -> str:
    m = re.search(r"^==\s*(?:Honou?rs|Titles|Achievements|Career honou?rs)\s*==\s*$(.*?)(?=^==[^=]|\Z)", wikitext or "", re.S | re.M | re.I)
    return m.group(1) if m else ""

def honour_group(h: str) -> str:
    if h in LEAGUE_HONOURS:
        return "league"
    if h in CUP_HONOURS:
        return "cup"
    if h in {"cl", "ec1"}:
        return "ec"
    if h in {"wp", "fcwc"}:
        return "world"
    return h

def live_group(prompt: str) -> str:
    p = fold(prompt)
    rules = [
        (r"uefa[-\s]?super[-\s]?cup", "usc"),
        (r"supercup|super cup|community shield|charity shield|supercoppa|supercopa", "sc"),
        (r"weltpokal|interkontinental|klub[-\s]?weltmeister|klub-wm", "world"),
        (r"afc[-\s]?champions", "acl"),
        (r"champions[-\s]?league|landesmeister", "ec"),
        (r"europapokal der pokalsieger|cup winners", "cwc"),
        (r"europa league|uefa[-\s]?pokal|uefa cup", "el"),
        (r"weltmeisterschaft", "wc"),
        (r"europameisterschaft", "euro"),
        (r"confederations", "confed"),
        (r"olympi(?!que)", "oly"),
        (r"ligapokal|league cup|carabao", "lc"),
        (r"pokal|fa cup|coppa|copa del rey|coupe de france|\bcup\b", "cup"),
        (r"meisterschaft|meister|premier league|bundesliga|liga\b|serie a|eredivisie|ligue", "league"),
    ]
    for rx, g in rules:
        if re.search(rx, p):
            return g
    return "other"

def parse_live_question(q: dict, coach_name: str | None = None):
    """Recover (year, club, kind) from a live prompt so new questions can be compared by meaning.

    The kind follows the answer: a coach's name is a «who» question, a year is a «year» question,
    and a club answered to a title prompt is a «club» question. Live prompts are worded freely
    («Wer wurde 2002 als Trainer mit Borussia Dortmund Deutscher Meister?»), so the prompt start
    is not enough.
    """
    prompt = q["prompt"]
    p = fold(prompt)
    label = q["answer"]["label"] if isinstance(q["answer"], dict) else str(q["answer"])
    years = re.findall(r"\b(1[89]\d\d|20[0-3]\d)\b", prompt)
    club_m = re.search(r" mit (?:dem )?(.+?) (?:den|die|das|dem|zum|zur|Deutscher|Deutsche|Englischer|Spanischer|Italienischer|Franz\w+r) ", prompt)
    if label.isdigit():
        return (int(label), club_m.group(1) if club_m else None, "year")
    year = int(years[0]) if years else None
    lf = fold(label)
    names = {fold(coach_name)} if coach_name else set()
    if p.startswith(("welcher trainer", "welche trainerin")) or lf in names:
        return (year, club_m.group(1) if club_m else None, "who")
    if p.startswith("mit welchem") or ("verein" in p or "klub" in p) and year is not None:
        return (year, label, "club")
    return (year, None, "other")

def load_live_quiz() -> list[dict]:
    """The bank on main; the branch files already hold the new questions after a publish run."""
    try:
        raw = subprocess.check_output(
            ["git", "-C", str(REPO), "show", "origin/main:data/source/trenerquiz.json"],
            stderr=subprocess.DEVNULL,
        )
        return json.loads(raw)
    except Exception:
        pass
    ids_path = Path(__file__).resolve().parent.parent / "tests/fixtures/genius/live-bank-ids.json"
    bank = json.loads((REPO / "data/source/trenerquiz.json").read_text())
    if ids_path.exists():
        live_ids = set(json.loads(ids_path.read_text()))
        return [x for x in bank if x["id"] in live_ids]
    return bank

def load_existing():
    global MA_BAD_PROMPTS
    q = load_live_quiz()
    names = {c["id"]: c["name"] for c in json.loads((REPO / "data/source/trenere.json").read_text())}
    for x in q:
        EXISTING_IDS.add(x["id"])
        EXISTING_PROMPTS.add(fold(x["prompt"]))
        year, club, kind = parse_live_question(x, names.get(x["coachId"]))
        g = live_group(x["prompt"])
        if year is not None:
            LIVE_KEYS.add((x["coachId"], year, g, kind))
            LIVE_FACTS[(x["coachId"], g)].append((year, club))
    for mp in MA_PROMPTS_CANDIDATES:
        if mp.exists():
            MA_BAD_PROMPTS = {fold(item["prompt"]) for item in json.loads(mp.read_text())}
            EXISTING_PROMPTS.update(MA_BAD_PROMPTS)
            break

def make_id(coach_id: str, n: int) -> str:
    k = n
    while True:
        cand = f"tq-{coach_id}-{k}"
        if cand not in EXISTING_IDS:
            return cand
        k += 1

FEMALE_NT_DE = {"wc": "die Frauen-Weltmeisterschaft", "euro": "die Frauen-Europameisterschaft"}

# Country of a club by name fragment (folded). Used for national supercup names, difficulty and distractor pools.
CLUB_COUNTRY_FRAGMENTS = {
    "ger": ["bayern", "dortmund", "leverkusen", "leipzig", "monchengladbach", "frankfurt", "stuttgart", "werder", "bremen", "koln",
            "schalke", "hamburger", "wolfsburg", "hoffenheim", "hertha", "kaiserslautern", "mainz", "freiburg", "augsburg", "union berlin",
            "nurnberg", "hannover", "bochum", "duisburg", "bremerhaven", "rumeln", "niederkirchen", "jena", "siegen", "rheine", "dresden", "fortuna dusseldorf", "1860", "karlsruhe", "bielefeld"],
    "eng": ["manchester", "liverpool", "arsenal", "chelsea", "tottenham", "derby county", "nottingham", "ipswich", "newcastle", "everton",
            "aston villa", "leeds", "leicester", "blackburn", "west ham"],
    "esp": ["real madrid", "barcelona", "atletico", "sevilla", "valencia", "villarreal", "deportivo", "athletic bilbao", "real sociedad", "betis"],
    "ita": ["mailand", "milan", "inter", "juventus", "rom", "neapel", "lazio", "sampdoria", "florenz", "fiorentina", "parma", "torino", "turin", "atalanta", "bergamo", "genua", "udinese"],
    "fra": ["paris saint", "olympique", "monaco", "lille", "bordeaux", "nantes", "saint-etienne", "rennes", "nizza", "lens", "auxerre"],
    "ned": ["ajax", "psv", "feyenoord", "az alkmaar", "twente", "vitesse", "utrecht"],
    "por": ["porto", "benfica", "sporting", "braga", "leiria"],
    "tur": ["galatasaray", "fenerbahce", "besiktas", "trabzonspor", "bursaspor", "basaksehir", "kocaelispor"],
    "sco": ["celtic", "rangers", "aberdeen", "hearts", "hibernian", "dundee", "midlothian"],
    "aut": ["salzburg", "austria wien", "rapid wien", "sturm graz", "linzer", "lask", "wacker innsbruck", "austria salzburg"],
    "sui": ["young boys", "zurich", "basel", "grasshopper", "aarau", "zug", "servette", "luzern", "sankt gallen", "yverdon"],
    "bel": ["anderlecht", "brugge", "brugg", "standard", "genk", "gent"],
    "gre": ["aek", "olympiakos", "panathinaikos", "paok"],
    "swe": ["goteborg", "malmo", "aik"],
    "nor": ["molde", "rosenborg", "valerenga", "brann"],
    "srb": ["partizan", "roter stern", "crvena"],
    "lux": ["dudelingen", "f91", "jeunesse esch"],
    "chn": ["guangzhou", "shanghai", "beijing", "shandong"],
    "jpn": ["urawa", "kashima", "nagoya", "sanfrecce", "gamba", "yokohama", "jubilo"],
    "uae": ["al-ahli dubai", "al-ain", "al-wahda", "al-jazira", "al-shabab dubai"],
    "cyp": ["apollon limassol", "anorthosis", "apoel", "omonia"],
    "uzb": ["bunyodkor", "pakhtakor", "neftchi", "lokomotiv taschkent"],
}
SUPERCUP_ADJ = {
    "ger": "deutschen", "eng": "englischen", "esp": "spanischen", "ita": "italienischen", "fra": "französischen",
    "ned": "niederländischen", "por": "portugiesischen", "tur": "türkischen", "sco": "schottischen", "aut": "österreichischen",
    "sui": "Schweizer", "bel": "belgischen", "gre": "griechischen", "swe": "schwedischen", "nor": "norwegischen",
    "lux": "luxemburgischen", "chn": "chinesischen", "jpn": "japanischen", "uae": "emiratischen", "srb": "serbischen",
    "cyp": "zyprischen", "uzb": "usbekischen",
}
BIG_FIVE = {"ger", "eng", "esp", "ita", "fra"}
# Big-five clubs that are not household names: a who-question on their title is not «leicht».
LESS_KNOWN_BIG_FIVE = ("derby county", "nottingham", "ipswich", "blackburn", "leicester", "leeds", "sunderland", "lens", "auxerre", "nantes")
# Edition year and calendar year differ: (honour group, edition year) -> (country or None, when it was played)
EDITION_NOTES = {
    ("world", 2020, None): "Februar 2021",
    ("world", 2021, None): "Februar 2022",
    ("world", 2022, None): "Februar 2023",
    ("sc", 2025, "tur"): "Januar 2026",
}

def club_country(club: str) -> str | None:
    f = fold(club or "")
    if not f or "nationalmannschaft" in f:
        return None
    for cc, frags in CLUB_COUNTRY_FRAGMENTS.items():
        for frag in frags:
            if re.search(r"\b" + re.escape(frag), f):
                return cc
    return None

def supercup_label(club: str, year: int) -> str:
    cc = club_country(club)
    adj = SUPERCUP_ADJ.get(cc or "")
    if not adj:
        return "den nationalen Supercup"
    if cc == "eng":
        return f"den {adj} Supercup ({'Community' if year >= 2002 else 'Charity'} Shield)"
    return f"den {adj} Supercup"

def is_female_coach(lead: str) -> bool:
    head = fold(plain_wiki(lead or ""))[:700]
    return bool(re.search(r"fussball(spielerin|trainerin)|\btrainerin\b|nationaltrainerin|bundestrainerin", head))


def clubs_related(a: str | None, b: str | None) -> bool:
    """True when two club labels are the same club, including language variants."""
    if not a or not b:
        return False
    return clubs_match(a, b) or fold(a) in fold(b) or fold(b) in fold(a)


def left_for_a_new_job(spells: list[dict], club: str, year: int) -> bool:
    """The coach was at `club` before `year` and started another job in `year` (mid-season exit)."""
    if not spells or not club:
        return False
    left = any(clubs_related(s["club"], club) and s["start"] < year <= s["end"] for s in spells)
    arrived = any(s["start"] == year and not clubs_related(s["club"], club) for s in spells)
    return left and arrived


def reconcile_source_years(de_loose, en_loose, spells: list[dict]):
    """When de and en disagree on the year of the same title, prefer the completed season.

    A typical error is a German honour line that uses the year the coach left
    (Scolari / Bunyodkor «2010») while the English honours list the season they
    finished («2009»). If the coach started another job in the later year, the
    earlier year is the one we keep, in both the loose year list and the parsed
    facts. Edition-year conflicts (Mancini, Euro 2020 played in 2021) have no
    mid-season club change and are left alone. If the years are disjoint and
    adjacent but there is no such signal, the caller should drop the fact
    (uncertain).
    """
    rewrites: list[tuple[str, int, int, str]] = []  # group, from_year, to_year, club

    def years_for(entries, group, club):
        return {y for g, y, c in entries if g == group and c and clubs_related(c, club)}

    seen: set[tuple] = set()
    for g, _y, club in list(de_loose) + list(en_loose):
        if not club:
            continue
        de_years = years_for(de_loose, g, club)
        en_years = years_for(en_loose, g, club)
        if not de_years or not en_years or de_years == en_years:
            continue
        only_de, only_en = de_years - en_years, en_years - de_years
        if not (len(only_de) == 1 and len(only_en) == 1):
            continue
        later, earlier = max(*only_de, *only_en), min(*only_de, *only_en)
        if later - earlier != 1:
            continue
        if not left_for_a_new_job(spells, club, later):
            continue
        key = (g, later, earlier)
        if key in seen:
            continue
        seen.add(key)
        rewrites.append((g, later, earlier, club))
    return rewrites


def apply_year_rewrites_loose(loose, rewrites):
    if not rewrites:
        return list(loose)
    out = []
    for g, y, c in loose:
        ny = y
        for group, y0, y1, club in rewrites:
            if g == group and y == y0 and (not c or clubs_related(c, club)):
                ny = y1
                break
        out.append((g, ny, c))
    # stable unique
    seen, uniq = set(), []
    for e in out:
        if e in seen:
            continue
        seen.add(e)
        uniq.append(e)
    return uniq


def apply_year_rewrites_facts(facts: list[dict], rewrites):
    if not rewrites:
        return facts
    out = []
    seen = set()
    for f in facts:
        nf = dict(f)
        g = honour_group(f["honour"])
        for group, y0, y1, club in rewrites:
            if g == group and f["year"] == y0 and clubs_related(f["club"], club):
                nf["year"] = y1
                # keep the original line visible, but the year the questions use is the corrected one
                line = f.get("source_line") or ""
                if str(y1) not in line:
                    nf["source_line"] = f"{line} [kildeår {y0} rettet til {y1}]".strip()
                break
        key = (nf["year"], honour_group(nf["honour"]), club_key(nf["club"]))
        if key in seen:
            continue
        seen.add(key)
        out.append(nf)
    return out


def club_years(coach_id: str, club: str, group: str, facts: list[dict], loose=()) -> set[int]:
    """All years the coach won this kind of title with this club.

    Counts the parsed facts, the live bank and every year the sources list (`loose`: group, year, club).
    A source year whose club cannot be matched to any known club of the coach counts for every club.
    """
    years = {f["year"] for f in facts if honour_group(f["honour"]) == group and club_key(f["club"]) == club_key(club)}
    known = {f["club"] for f in facts if f.get("club")}
    for y, lc in LIVE_FACTS.get((coach_id, group), []):
        if lc is None or club_key(lc) == club_key(club) or clubs_match(club, lc):
            years.add(y)
        if lc:
            known.add(lc)
    for g, y, lc in loose:
        if g != group:
            continue
        if lc is None or clubs_match(club, lc) or not any(clubs_match(k, lc) for k in known):
            years.add(y)
    return years

def questions_from_facts(facts, coach_name, coach_id, de_title, en_title, de_text, en_text, female=False, loose=()):
    out, used = [], set()
    who_word = "Welche Trainerin" if female else "Welcher Trainer"
    nt_word = "Nationaltrainerin" if female else "Nationaltrainer"
    for f in facts:
        year, club, honour, hde = f["year"], f["club"], f["honour"], f["honour_de"]
        group = honour_group(honour)
        nt = club == "Nationalmannschaft" or is_national_team(club)
        if not mentions(de_text, str(year)) and not mentions(f["source_line"], str(year)):
            continue
        cc = club_country(club) if not nt else None
        # National supercups always carry their country («spanischen Supercup»): the UEFA Super Cup is a
        # different title in a neighbouring year (Boss QA round 4).
        if honour == "sc":
            hde = supercup_label(club, year)
        if honour == "cup" and hde == "den Pokal" and {x["honour"] for x in facts if x["year"] == year} & {"cwc", "el", "ec1", "cl", "usc", "acl"}:
            hde = "den nationalen Pokal"
        women_comp = bool(nt and honour in FEMALE_NT_DE and (female or f.get("women")))
        if women_comp:
            hde = FEMALE_NT_DE[honour]
        # Edition year is not the calendar year of the final (Club World Cup 2020 was played in February 2021).
        edition = EDITION_NOTES.get((group, year, cc)) or EDITION_NOTES.get((group, year, None))
        if group == "sc" and cc != "tur":
            edition = None
        ed = f" (Ausgabe {year}, gespielt im {edition})" if edition else ""
        # «leicht» only for titles everyone knows: national teams, and the big five leagues / European Cup with a famous club.
        famous = (cc in BIG_FIVE and not any(x in fold(club) for x in LESS_KNOWN_BIG_FIVE)) or \
                 any(x in fold(club) for x in ("ajax", "psv", "feyenoord"))
        easy_honour = (nt and honour in {"wc", "euro"}) or honour in {"cl", "ec1"} or \
                      (famous and honour in {"league", "pl", "laliga", "seriea"})
        # Obscure national cups (Supercup, Ligapokal) are hard to place by coach and year alone.
        who_diff = 1 if easy_honour else 3 if honour in {"lc", "sc"} else 2
        variants = []
        if not nt:
            if edition:
                variants.append((who_diff, f"{who_word} gewann mit {club} {hde} der Ausgabe {year} (gespielt im {edition})?", coach_name, "Titel",
                                 f"{year} gewann {coach_name} mit {club} {hde} (Ausgabe {year}, gespielt im {edition}).", "who"))
                variants.append((2, f"Mit welchem Verein gewann {coach_name} {hde} der Ausgabe {year} (gespielt im {edition})?", club, "Stationen",
                                 f"{year} gewann {coach_name} mit {club} {hde} (Ausgabe {year}, gespielt im {edition}).", "club"))
            else:
                variants.append((who_diff, f"{who_word} gewann {year} mit {club} {hde}?", coach_name, "Titel",
                                 f"{year} gewann {coach_name} mit {club} {hde}.", "who"))
                variants.append((2, f"Mit welchem Verein gewann {coach_name} {year} {hde}?", club, "Stationen",
                                 f"{year} gewann {coach_name} mit {club} {hde}.", "club"))
        else:
            variants.append((who_diff, f"{who_word} gewann {year} als {nt_word} {hde}?", coach_name, "Nationalteams",
                             f"{year} gewann {coach_name} als {nt_word} {hde}.", "who-nt"))
        # A year question needs one right answer: skip when the sources list more than one year for this
        # coach, club and kind of title (not only the years the parser could place).
        if len(club_years(coach_id, club, group, facts, loose)) <= 1:
            year_q_club = f"als {nt_word} {hde}" if nt else f"mit {club} {hde}"
            if edition:
                variants.append((3, f"In welchem Ausgabejahr gewann {coach_name} {year_q_club} (Zählung nach Ausgabe, nicht nach dem Datum des Finales)?",
                                 str(year), "Jahr", f"{year} gewann {coach_name} {year_q_club} (Ausgabe {year}, gespielt im {edition}).", "year"))
            else:
                variants.append((3, f"In welchem Jahr gewann {coach_name} {year_q_club}?", str(year), "Jahr",
                                 f"{year} gewann {coach_name} {year_q_club}.", "year"))
        for diff, prompt, answer, cat, fact, kind in variants:
            base_kind = "who" if kind == "who-nt" else kind
            if fold(prompt) in EXISTING_PROMPTS or fold(prompt) in MA_BAD_PROMPTS:
                continue
            # Same coach, year, kind of title and question type is the same question (Boss QA: DUPLIKAT).
            if (group, year, base_kind) in used:
                continue
            if (coach_id, year, honour if honour in {"usc", "sc"} else group, base_kind) in LIVE_KEYS:
                continue
            srcs = [{"title": f"{de_title} – Wikipedia", "url": "https://de.wikipedia.org/wiki/" + de_title.replace(" ", "_")}]
            if en_title and en_text:
                srcs.append({"title": f"{en_title} – Wikipedia", "url": "https://en.wikipedia.org/wiki/" + en_title.replace(" ", "_")})
            if not mentions(de_text, str(year)) and not mentions(f["source_line"], str(year)):
                continue
            used.add((group, year, base_kind))
            EXISTING_PROMPTS.add(fold(prompt))
            out.append({
                "coachId": coach_id, "coachName": coach_name, "difficulty": diff, "category": cat,
                "prompt": prompt, "answer": answer, "fact": fact,
                "era": year if year >= 1960 else None,
                "sources": srcs, "two_source": bool(en_text and mentions(en_text, str(year))),
                "honour": honour, "year": year, "club": club, "kind": kind, "verify_subject": de_title,
                "honour_de": hde, "female": female, "women_comp": women_comp,
            })
    return out

def main():
    load_existing()
    coaches = json.loads((REPO / "data/source/trenere.json").read_text())
    existing_names = {fold(c["name"]) for c in coaches}
    existing_subjects = {fold((c.get("verify") or {}).get("subject") or c["name"]) for c in coaches}
    targets = []
    for c in coaches:
        targets.append((c["id"], c["name"], (c.get("verify") or {}).get("subject") or c["name"], False))
    for meta in WIKI.glob("de__*.json"):
        try:
            m = json.loads(meta.read_text())
        except Exception:
            continue
        if m.get("missing"):
            continue
        resolved = m.get("resolved") or m.get("title")
        if not resolved:
            continue
        if fold(resolved) in existing_subjects or fold(resolved.split(" (")[0]) in existing_names:
            continue
        name = resolved.split(" (")[0]
        targets.append((slug(name), name, resolved, True))

    all_facts, all_qs, new_coaches, seen_ids = [], [], [], set()
    spell_map, source_map = {}, {}
    for coach_id, name, subject, is_new in targets:
        if coach_id in seen_ids:
            continue
        seen_ids.add(coach_id)
        de = article_text("de", subject) or article_text("de", name)
        if not de:
            continue
        de_title, de_wt, de_ex = de
        spells = parse_trainer_spells(de_wt)
        spell_map[name] = spells
        section = trainer_honours_section(de_wt)
        en = article_text("en", name) or article_text("en", de_title.split(" (")[0])
        en_title = en[0] if en else None
        en_text = ((en[2] or "") + "\n" + (en[1] or "")) if en else None
        # Every title year the sources list, strict parser or not (year rules and distractors use it).
        de_loose = loose_honour_entries(section, "de")
        en_loose = loose_honour_entries(en_honours_section(en[1]), "en") if en else []
        rewrites = reconcile_source_years(de_loose, en_loose, spells)
        loose = apply_year_rewrites_loose(de_loose + en_loose, rewrites)
        source_map[name] = sorted({(g, y, c) for g, y, c in loose}, key=lambda t: (t[0], t[1], t[2] or ""))
        if len(section) < 40:
            continue
        facts = apply_year_rewrites_facts(parse_honour_lines(section, name, spells=spells), rewrites)
        if not facts:
            continue
        de_text = (de_ex or "") + "\n" + de_wt + "\n" + section
        female = is_female_coach(de_ex or "")
        for f in facts:
            f["female"] = female
        qs = questions_from_facts(facts, name, coach_id, de_title, en_title, de_text, en_text, female=female, loose=loose)
        if not qs:
            continue
        all_facts.extend(facts)
        all_qs.extend(qs)
        if is_new:
            new_coaches.append({
                "id": coach_id, "name": name, "nicknames": [], "nationality": None,
                "spells": [], "honours": [], "episodes": [], "status": "recall", "leads": [],
                "verify": {"subject": de_title},
            })
        print(f"{name}: {len(facts)} facts, {len(qs)} questions {'[new]' if is_new else ''}")

    quiz = json.loads((REPO / "data/source/trenerquiz.json").read_text())
    counts = Counter(q["coachId"] for q in quiz)
    by_coach = defaultdict(list)
    for q in all_qs:
        by_coach[q["coachId"]].append(q)
    numbered = []
    for cid, qs in by_coach.items():
        n = counts[cid] + 1
        for q in qs:
            q["id"] = make_id(cid, n)
            EXISTING_IDS.add(q["id"])
            n += 1
            numbered.append(q)
    OUT.joinpath("facts.json").write_text(json.dumps(all_facts, indent=2, ensure_ascii=False), "utf-8")
    OUT.joinpath("questions.json").write_text(json.dumps(numbered, indent=2, ensure_ascii=False), "utf-8")
    OUT.joinpath("new-coaches.json").write_text(json.dumps(new_coaches, indent=2, ensure_ascii=False), "utf-8")
    OUT.joinpath("source-years.json").write_text(json.dumps(source_map, indent=1, ensure_ascii=False), "utf-8")
    OUT.joinpath("spells.json").write_text(json.dumps(spell_map, indent=1, ensure_ascii=False), "utf-8")
    print("TOTAL questions", len(numbered), "by difficulty", dict(Counter(q["difficulty"] for q in numbered)),
          "new coaches", len(new_coaches), "facts", len(all_facts))

if __name__ == "__main__":
    main()
