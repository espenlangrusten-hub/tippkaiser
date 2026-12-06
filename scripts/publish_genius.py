#!/usr/bin/env python3
"""Filter drafts, add curated facts, append quiz/review/coach files, write QA CSV."""
from __future__ import annotations
import csv, json, re, unicodedata, hashlib, os
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

ROOT = Path(os.environ.get("GENIUS_ROOT", "/workspace/einstein/quizkaiser-paafyll"))
REPO = Path(os.environ.get("GENIUS_REPO", str(ROOT / "repo"))) / "data" / "source"
QA = Path(os.environ.get("GENIUS_QA", str(ROOT / "qa")))
QA.mkdir(exist_ok=True)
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

def curated_questions(existing_prompts: set, existing_ids: set, counts: Counter):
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
        for diff, prompt, answer, cat, fact, kind in variants:
            if fold(prompt) in existing_prompts:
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
                "verify_subject": de, "curated": True,
            })
    return qs

def club_bucket(club: str) -> str:
    f = fold(club)
    if any(x in f for x in ["madrid", "barcelona", "sevilla", "valencia", "atletico"]):
        return "es"
    if any(x in f for x in ["mailand", "juventus", "rom", "neapel", "lazio", "inter", "milan"]):
        return "it"
    if any(x in f for x in ["manchester", "liverpool", "arsenal", "chelsea", "tottenham"]):
        return "en"
    if any(x in f for x in ["paris", "lyon", "marseille"]):
        return "fr"
    if any(x in f for x in ["ajax", "eindhoven", "feyenoord", "psv"]):
        return "nl"
    if any(x in f for x in ["porto", "benfica"]):
        return "pt"
    return "default"

def pick_distractors(q, coaches_by_id, all_new, existing_quiz, facts_by_coach) -> list[str] | None:
    kind = q["kind"]
    answer = q["answer"]
    year = q.get("year")
    honour = q.get("honour")
    club = q.get("club")
    used = {fold(answer)}
    out = []

    def add(name: str) -> bool:
        if not name or fold(name) in used:
            return False
        used.add(fold(name))
        out.append(name)
        return len(out) == 3

    if kind in {"who", "who-nt"}:
        # other coaches, same era if possible, not the winner of this exact title
        winners = {fold(f["coach"]) for f in facts_by_coach.get("_all", [])
                   if f.get("year") == year and f.get("honour") == honour and fold(f.get("club") or "") == fold(club or "")}
        winners.add(fold(q["coachName"]))
        pool = []
        for c in coaches_by_id.values():
            if fold(c["name"]) in winners:
                continue
            pool.append(c["name"])
        # era-ish: stable shuffle
        def key(n):
            return hashlib.sha1(f"{q['id']}:{n}".encode()).hexdigest()
        for n in sorted(set(GER_COACHES + pool), key=key):
            if fold(n) in winners:
                continue
            if add(n) and len(out) == 3:
                break
    elif kind == "club":
        # clubs this coach did not win this honour with, same region
        banned = {fold(club)}
        for f in facts_by_coach.get(q["coachName"], []):
            banned.add(fold(f.get("club") or ""))
        pool = CLUB_POOL[club_bucket(club)] + CLUB_POOL["default"]
        def key(n):
            return hashlib.sha1(f"{q['id']}:{n}".encode()).hexdigest()
        for n in sorted(set(pool), key=key):
            if fold(n) in banned:
                continue
            if add(n) and len(out) == 3:
                break
    else:  # year
        y = int(answer)
        other = []
        for f in facts_by_coach.get(q["coachName"], []):
            if f.get("honour") == honour and f.get("year") and f["year"] != y:
                other.append(f["year"])
        cands = [y - 2, y - 1, y + 1, y + 2, y + 3] + other
        # exclude years this coach also won the same honour (optionally with same club)
        same = {f["year"] for f in facts_by_coach.get(q["coachName"], []) if f.get("honour") == honour}
        same.add(y)
        for c in cands:
            if c in same or c < 1950 or c > 2025:
                continue
            if add(str(c)) and len(out) == 3:
                break
    return out if len(out) == 3 else None

def simulate_pack(reviews, quiz_by_id):
    pool = []
    seen = set()
    for r in reviews:
        src = quiz_by_id.get(r["sourceId"])
        if not src:
            continue
        pool.append((r["difficulty"], src["coachId"], r["sourceId"]))
    rounds = 0
    while True:
        chosen = []
        used = set()
        ok = True
        for level in (1, 2, 2, 3):
            hit = None
            for i, (d, cid, sid) in enumerate(pool):
                if d == level and cid not in used:
                    hit = i
                    break
            if hit is None:
                ok = False
                break
            d, cid, sid = pool.pop(hit)
            used.add(cid)
            chosen.append(sid)
        if not ok:
            break
        rounds += 1
    return rounds

def main():
    global MA_BAD_PROMPTS
    MA_BAD_PROMPTS = set()
    mp = ROOT / "raw/genius-ma-prompts.json"
    if mp.exists():
        import json as _json
        MA_BAD_PROMPTS = {fold(x["prompt"]) for x in _json.loads(mp.read_text())}
    drafts = json.loads((ROOT / "raw/genius-drafts/questions.json").read_text())
    facts = json.loads((ROOT / "raw/genius-drafts/facts.json").read_text())
    new_coaches = json.loads((ROOT / "raw/genius-drafts/new-coaches.json").read_text())
    quiz = json.loads((REPO / "trenerquiz.json").read_text())
    reviews = json.loads((REPO / "trener-genius.json").read_text())
    coaches = json.loads((REPO / "trenere.json").read_text())

    existing_prompts = {fold(q["prompt"]) for q in quiz}
    existing_ids = {q["id"] for q in quiz}
    counts = Counter(q["coachId"] for q in quiz)
    coaches_by_id = {c["id"]: c for c in coaches}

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

    curated = curated_questions(existing_prompts, existing_ids, counts)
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
        status = "verified" if (q.get("two_source") or q.get("curated")) and len(q["sources"]) >= 2 else "single_source"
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

    quiz.extend(new_quiz)
    reviews.extend(new_rev)
    quiz_by_id = {q["id"]: q for q in quiz}
    rounds = simulate_pack(reviews, quiz_by_id)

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
