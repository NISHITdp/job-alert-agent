# File 2: find each company's job board.
#
# What it does, in plain words:
#   Companies post jobs through a "job system": Greenhouse, Lever, Ashby, SmartRecruiters, Workday...
#   Each company has a short name on that system, like "stripe" in boards.greenhouse.io/stripe.
#   This file guesses those short names from the company name (and website, for YC startups),
#   asks each job system "do you have a board called this?", and saves every match to data/boards.csv.
#
#   Workday isn't here yet: its addresses can't be guessed the same way. It gets its own step later.
#
# Run it from the project folder:
#   python detect_boards.py              check every company (first run: about 30 to 60 minutes)
#   python detect_boards.py --limit 200  quick test on the top 200 companies
#
# It remembers every answer in data/board_checks.json.gz, so if it stops halfway, just run it again
# and it continues where it left off. Re-run it after build_companies.py adds new companies.

# %% Cell 1: imports and settings
import csv
import gzip
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

DATA_DIR = Path(__file__).parent / "data"
COMPANIES_FILE = DATA_DIR / "companies.csv"
CHECKS_FILE = DATA_DIR / "board_checks.json.gz"  # memory of every question asked (zipped to save space)
BOARDS_FILE = DATA_DIR / "boards.csv"          # the result: one row per company + job system found

WORKERS = 24                                   # how many questions we ask at the same time
HEADERS = {"Accept": "application/json"}

# Words that don't help identify a company, so we drop them when making a short name
GENERIC = {"services", "service", "solutions", "solution", "technologies", "technology", "tech", "systems",
           "group", "holdings", "holding", "international", "global", "enterprises", "consulting",
           "associates", "partners", "worldwide", "america", "americas", "north", "operations", "resources",
           "and", "of", "software", "labs", "management", "industries", "pbc", "opco", "national", "association",
           "companies", "corporate", "llc", "inc", "lp", "the"}
# Words that describe what a company does. "Robinhood Markets" is usually just "Robinhood" on its job board,
# so when the leftover words are only these, the first word alone is enough proof.
DESCRIPTORS = {"markets", "market", "rewards", "financial", "finance", "health", "healthcare", "care", "insurance",
               "bank", "banking", "robotics", "ai", "analytics", "data", "energy", "pharmaceuticals", "pharma",
               "therapeutics", "bio", "biosciences", "media", "networks", "payments", "capital", "medical",
               "logistics", "foods", "brands", "retail", "motors", "automotive", "security", "cloud", "games",
               "entertainment", "health", "dataworks", "platforms", "platform", "app", "apps", "hq", "io"}
# First words that are too common to mean one specific company ("american", "first", "data"...)
BAD_FIRST_WORDS = GENERIC | {"american", "united", "first", "data", "new", "general", "advanced", "digital",
                             "smart", "next", "blue", "red", "green", "bright", "true", "cloud", "info",
                             "net", "web", "big", "best", "prime", "alpha", "apex", "golden", "pacific",
                             "western", "eastern", "southern", "northern", "central", "integrated",
                             "innovative", "creative", "premier", "elite", "modern", "open", "one", "us"}


# %% Cell 2: guess the short names a company might use
def guesses(company: dict) -> list[tuple[str, bool]]:
    """Returns [(short_name, strong), ...]. 'strong' guesses are the full name or the website, so a match
    is very likely the right company. Weak guesses (just the first word) need extra proof later."""
    words = company["key"].split()
    if not words:                               # a name with no letters or digits: nothing to guess
        return []
    core = [w for w in words if w not in GENERIC] or words
    out = {}
    out["".join(words)] = True                  # full name: "capital one" -> "capitalone"
    out["-".join(words)] = True                 # full name: "capital one" -> "capital-one"
    for g in ("".join(core), "-".join(core)):   # without filler words: "insight global" -> "insight" (weak)
        out.setdefault(g, False)
    site = urlparse(company.get("website") or "").netloc.lower().removeprefix("www.")
    if site:
        out[site.split(".")[0]] = True          # "getdbt.com" -> "getdbt"
    first = core[0]
    if len(first) >= 4 and first not in BAD_FIRST_WORDS and first not in out:
        out[first] = False                      # "progressive casualty insurance" -> "progressive" (weak)
    return [(g, strong) for g, strong in out.items() if 2 <= len(g) <= 60]


def clean(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()).split())


def same_company(name_on_board: str, company_key: str) -> bool:
    """Is 'Capital One' (the board's own name) the same company as 'capital one services'?
    Every real word in the board's name must also be in the company's name."""
    a = [w for w in clean(name_on_board).split() if w not in GENERIC and len(w) > 1]
    b = set(company_key.split())
    return bool(a) and a[0] in b and all(w in b or w in DESCRIPTORS for w in a)


def proof_phrase(company_key: str) -> str:
    """The words we expect to see in the company's own job posts if a weak guess is right.
    'charles schwab' -> 'charles schwab', 'robinhood markets' -> 'robinhood', 'health care service' -> all 3."""
    words = [w for w in company_key.split() if len(w) > 1]
    core = [w for w in words if w not in GENERIC] or words
    distinct = [w for w in core if w not in DESCRIPTORS]
    if not distinct:
        return " ".join(words)
    if distinct == [core[0]]:
        return core[0]
    return " ".join(core)


# %% Cell 3: ask each job system if a board exists
_local = threading.local()


def http() -> requests.Session:
    """One reusable connection per worker thread (faster than reconnecting every time)."""
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.headers.update(HEADERS)
    return _local.s


def get(url: str):
    """GET a URL. Returns (status_code, json_or_None). Waits and retries if the site says 'slow down'."""
    for attempt in range(4):
        try:
            r = http().get(url, timeout=20)
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(5 * (attempt + 1))
            continue
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None
    return 0, None                               # gave up: counts as "unknown", tried again next run


def check(ats: str, slug: str) -> dict:
    """Asks one job system about one short name. Returns {'exists', 'name', 'jobs', 'text'}."""
    if ats == "greenhouse":
        code, data = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}")
        if code != 200 or not data:
            return {"exists": False, "unknown": code == 0}
        _, jobs = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
        jobs = (jobs or {}).get("jobs", [])
        text = ""
        if jobs:                                             # one job's full text, used as proof for weak guesses
            _, one = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{jobs[0]['id']}")
            text = re.sub(r"<[^>]+>", " ", (one or {}).get("content", "")).replace("&lt;", "<")[:6000]
        return {"exists": True, "name": data.get("name", ""), "jobs": len(jobs), "text": text}
    if ats == "lever":
        code, data = get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
        if code != 200 or not isinstance(data, list):
            return {"exists": False, "unknown": code == 0}
        text = " ".join((j.get("descriptionPlain") or "")[:3000] for j in data[:3])
        return {"exists": True, "name": "", "jobs": len(data), "text": text}
    if ats == "ashby":
        code, data = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        if code != 200 or not isinstance(data, dict):
            return {"exists": False, "unknown": code == 0}
        jobs = data.get("jobs", [])
        text = " ".join((j.get("descriptionPlain") or "")[:3000] for j in jobs[:3])
        return {"exists": True, "name": "", "jobs": len(jobs), "text": text}
    if ats == "smartrecruiters":
        code, data = get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=1")
        if code != 200 or not data or not data.get("totalFound"):
            return {"exists": False, "unknown": code == 0}
        first = (data.get("content") or [{}])[0]
        name = (first.get("company") or {}).get("name", "")
        _, one = get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{first.get('id', '')}")
        sections = ((one or {}).get("jobAd") or {}).get("sections") or {}
        text = " ".join(re.sub(r"<[^>]+>", " ", (v or {}).get("text", "")) for v in sections.values())[:6000]
        return {"exists": True, "name": name, "jobs": data["totalFound"], "text": text}
    raise ValueError(ats)


ATS_LIST = ["greenhouse", "lever", "ashby", "smartrecruiters"]


def is_match(company: dict, strong: bool, ats: str, result: dict) -> bool:
    """Decides if a board that exists really belongs to this company (not another company with that name)."""
    if not result.get("exists"):
        return False
    if result.get("name") and not same_company(result["name"], company["key"]):
        return False                                         # Greenhouse/SmartRecruiters name doesn't fit
    if strong:                                               # full-name or website guess: trust it
        return True
    # Weak guess: the company's name must appear in its own job posts
    text = f" {clean(result.get('name', ''))} {clean(result.get('text', ''))} "
    return f" {proof_phrase(company['key'])} " in text


# %% Cell 4: run all the checks (in parallel), remembering every answer
def load_checks() -> dict:
    if not CHECKS_FILE.exists():
        return {}
    with gzip.open(CHECKS_FILE, "rt") as f:
        return json.load(f)


def save_checks(checks: dict) -> None:
    tmp = CHECKS_FILE.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        json.dump(checks, f)
    tmp.replace(CHECKS_FILE)                                 # swap in one go, so a crash can't corrupt it


def load_companies(limit: int | None) -> list[dict]:
    with COMPANIES_FILE.open() as f:
        rows = [r for r in csv.DictReader(f) if r["is_university"] != "yes"]
    return rows[:limit] if limit else rows


def main() -> None:
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    companies = load_companies(limit)
    checks = load_checks()

    # Every (job system, short name) pair we still need to ask about
    todo = sorted({f"{ats}:{slug}" for c in companies for slug, _ in guesses(c) for ats in ATS_LIST}
                  - {k for k, v in checks.items() if not v.get("unknown")})
    print(f"{len(companies):,} companies, {len(todo):,} questions to ask "
          f"({len(checks):,} already answered from earlier runs)")

    started, done = time.time(), 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(check, *item.split(":", 1)): item for item in todo}
        for fut in as_completed(futures):
            checks[futures[fut]] = fut.result()
            done += 1
            if done % 5000 == 0 or done == len(todo):
                save_checks(checks)
                rate = done / (time.time() - started)
                print(f"  {done:,} / {len(todo):,} asked  (about {(len(todo) - done) / rate / 60:.0f} min left)")
    save_checks(checks)

    found = match_boards(companies, checks)
    with BOARDS_FILE.open("w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(found[0]) if found else ["company"])
        out.writeheader()
        out.writerows(found)

    companies_with_board = len({b["key"] for b in found})
    print(f"\nDone. Found {len(found):,} job boards for {companies_with_board:,} of {len(companies):,} companies.")
    for ats in ATS_LIST:
        print(f"  {ats:16} {sum(b['ats'] == ats for b in found):>5}")
    print(f"Saved to {BOARDS_FILE}")


# %% Cell 5: decide which boards belong to which company
def match_boards(companies: list[dict], checks: dict) -> list[dict]:
    """For each company and job system, keeps the best matching board (the one with the most open jobs)."""
    found = []
    for c in companies:
        for ats in ATS_LIST:
            best = None
            for slug, strong in guesses(c):
                result = checks.get(f"{ats}:{slug}", {})
                if is_match(c, strong, ats, result) and (best is None or result.get("jobs", 0) > best[1]["jobs"]):
                    best = (slug, result, strong)
            if best:
                slug, result, strong = best
                found.append({"company": c["company"], "key": c["key"], "source": c["source"],
                              "h1b_data_ai_filings": c["h1b_data_ai_filings"],
                              "uiuc_hires": c.get("uiuc_hires") or 0, "ats": ats, "slug": slug,
                              "open_jobs": result.get("jobs", 0), "name_on_board": result.get("name", ""),
                              "guess": "strong" if strong else "weak",
                              "checked": datetime.now().strftime("%Y-%m-%d")})
    return found


if __name__ == "__main__":
    main()
