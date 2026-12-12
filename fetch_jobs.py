# File 3: the job fetcher (the part that runs every few minutes).
#
# What it does, in plain words:
#   1. Reads every company job board found by detect_boards.py (Greenhouse, Lever, Ashby, SmartRecruiters),
#      plus boards added by hand (including Workable) and big companies' own career sites (career_sites.py).
#   2. Keeps only your kind of role (data science, data engineering, analytics engineering, ML / AI, BI,
#      decision science, forward deployed). Senior is fine; Staff, Principal, Lead, Manager and up are dropped.
#   3. Keeps only jobs in the US (or remote in the US).
#   4. Reads each new job's description and tags sponsorship:
#        ⚠️ says no sponsorship    ✅ says it sponsors    🚫 citizens only or security clearance
#   5. Remembers every job it has seen (data/seen.json.gz), so each job is reported only once.
#   6. Saves the new jobs to data/new_jobs.json for the email step.
#
# Run it from the project folder:
#   python fetch_jobs.py
#
# The very first run just learns what's already out there (it would be thousands of jobs) and only
# reports the ones posted in the last 24 hours. Every run after that reports only brand-new jobs.

# %% Cell 1: imports and settings
import csv
import gzip
import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import career_sites

DATA_DIR = Path(__file__).parent / "data"
BOARDS_FILE = DATA_DIR / "boards.csv"
SEEN_FILE = DATA_DIR / "seen.json.gz"         # every job we've already looked at: {job_key: first_seen_time}
NEW_JOBS_FILE = DATA_DIR / "new_jobs.json"    # this run's new jobs, for the email step

WORKERS = 32                                  # boards read at the same time
FRESH_DAYS = 3                                # a never-seen job older than this is not "new" (e.g. new board)
FIRST_RUN_HOURS = 24                          # first run: only report jobs posted in the last 24 hours
FORGET_AFTER_DAYS = 60                        # forget closed jobs after this, so the memory file stays small
HEADERS = {"Accept": "application/json"}

# Your roles. Matched against the job TITLE only.
FILTER_VERSION = 4   # bump this whenever titles or searches change: the next run quietly learns the newly matching jobs

# Strong data words: a title with one of these is always your field ("Marketing Data Scientist" is fine)
DATA_ROLE = re.compile(
    r"\bdata\b.{0,25}\b(scien\w*|analy\w*|engineer\w*|developer|modell?er|consultant)|"
    r"\b(analytics|bi|etl|big ?data|data warehouse|data integration)\b.{0,20}\b(engineer|developer|analyst)|"
    r"\banalyst\b.{0,20}\b(data|analytics|insights?|bi)\b|"
    r"business intelligence|\b(business|product|insights?|reporting|marketing|analytics|quantitative|"
    r"business systems|bi) analyst\b|machine learning|\bml\b|\bmlops\b|applied scien|decision scien|"
    r"research (engineer|scientist)|\bnlp\b|computer vision|deep learning|\bllm\b|gen ?ai|generative ai|"
    r"forward[- ]deployed", re.I)

# Your roles: strong data words, AI next to a role word, software engineering, forward deployed
ROLE_WORDS = re.compile(
    DATA_ROLE.pattern + r"|"
    # "AI" only counts next to a role word: "AI Engineer", "AI Solutions Specialist", "Engineer, AI Platform"
    r"\b(ai|artificial intelligence)\b.{0,30}\b(engineer|scientist|developer|consultant|specialist|analyst)|"
    r"\b(engineer|scientist|developer|specialist|analyst)\b.{0,30}\b(ai|artificial intelligence)\b|"
    r"software (development |dev )?engineer|software developer|\bswe\b|\bsde\b|"
    r"(backend|back[- ]end|full[- ]?stack|python|platform) (software )?(engineer|developer)|"
    r"application (software )?developer|"
    r"solutions? developer",
    re.I)
TOO_SENIOR = re.compile(
    r"\b(staff|principal|prin|director|dir|head|vp|svp|evp|vice president|manager|mgr|lead|distinguished|fellow|"
    r"architect|chief|president|partner)\b", re.I)
# Never your role, even with data words in the title
NEVER = re.compile(
    r"\bintern(ship)?s?\b|\bco-?op\b|\bphd\b|postdoc|physician|nurse|technician|data cent(er|re)|"
    r"hardware|firmware|mechanical|electrical|\basic\b|fpga|\brtl\b|silicon|digital design|"
    r"data entry|apprentice|freelance|ai trainer|trainer project|annotat|data label|\brater\b|crowd ?work|"
    r"ai training|flexible hours|human-in-the-loop|decision-makers|generative ai associate|, ai data\b|"
    r"\bspeakers\b", re.I)
# Not your role, unless the title also has strong data words (then "Sales Data Analyst" stays)
NOT_YOUR_ROLE = re.compile(
    r"sales|account executive|recruit|marketing|legal|counsel|designer|design engineer|product manager|"
    r"program manager|project manager|customer success|\bgtm\b|go-to-market|partnerships|"
    r"security (engineer|analyst|operations)|cyber|site reliability|\bsre\b|devops|network|\bqa\b|"
    r"quality assurance|test engineer|engineer in test|\bsdet\b|embedded|\bios\b|android|mobile|frontend|"
    r"front-end|\bui (engineer|developer)|\bux\b|game (engineer|developer)|graphics|kernel|compiler|"
    r"creative|strategist|writer|content|copywriter|clinical|support engineer|field engineer", re.I)

# Location: is this job in the US?
US_STATES = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|"
             "NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC")
US_WORDS = re.compile(      # US places written out (any capitals)
    r"united states|\bamericas?\b|new york|san francisco|seattle|chicago|austin|irvine|la jolla|san mateo|"
    r"redwood city|oakland|berkeley|santa clara|cupertino|santa monica|el segundo|pasadena|culver city|"
    r"brooklyn|manhattan|jersey city|hoboken|stamford|bethesda|arlington|reston|mclean|herndon|"
    r"boston|los angeles|denver|atlanta|dallas|houston|miami|bay area|palo alto|mountain view|menlo park|"
    r"sunnyvale|san jose|san diego|washington|pittsburgh|philadelphia|phoenix|minneapolis|detroit|nashville|"
    r"charlotte|raleigh|salt lake|portland|columbus|st\.? louis|kansas city|california|texas|florida|illinois|"
    r"massachusetts|virginia|georgia|colorado|ohio|michigan|pennsylvania|new jersey|north carolina|arizona|"
    r"alabama|alaska|arkansas|connecticut|delaware|hawaii|idaho|indiana|iowa|kansas|kentucky|louisiana|maine|"
    r"maryland|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new mexico|north dakota|"
    r"oklahoma|oregon|rhode island|south carolina|south dakota|tennessee|utah|vermont|wisconsin|wyoming",
    re.I)
# US codes: CAPITALS only, so "in" / "or" / "me" / "us" in normal text don't count as Indiana / Oregon / Maine / US
US_COUNTRY = re.compile(r"\b(US|USA|U\.S\.A?\.?)\b|\bUS[/&]")
US_CODES = re.compile(rf"\b({US_STATES})\b")
NON_US = re.compile(     # foreign places, whole words only ("india" must not match "Indianapolis")
    r"\b(?:canada|toronto|vancouver|montreal|ontario|london|united kingdom|\buk\b|england|ireland|dublin|germany|berlin|"
    r"munich|france|paris|india|bangalore|bengaluru|hyderabad|pune|chennai|mumbai|delhi|gurgaon|noida|singapore|"
    r"japan|tokyo|australia|sydney|melbourne|brazil|são paulo|sao paulo|mexico|poland|warsaw|krakow|netherlands|"
    r"amsterdam|spain|madrid|barcelona|portugal|lisbon|israel|tel aviv|switzerland|zurich|sweden|stockholm|"
    r"denmark|copenhagen|norway|finland|italy|milan|romania|bucharest|philippines|manila|vietnam|korea|seoul|"
    r"china|beijing|shanghai|taiwan|taipei|hong kong|argentina|buenos aires|colombia|bogota|chile|costa rica|"
    r"emea|apac|latam|europe|serbia|ukraine|czech|prague|austria|vienna|belgium|egypt|nigeria|kenya|"
    r"south africa|uae|dubai|saudi|turkey|istanbul|malaysia|indonesia|thailand|new zealand|estonia|lithuania|"
    r"bulgaria|sofia|cape town|johannesburg|nairobi|lagos|cairo|riyadh|doha|qatar|kuala lumpur|jakarta|bangkok|"
    r"hanoi|ho chi minh|peru|lima|uruguay|montevideo|guadalajara|monterrey|hungary|budapest|greece|athens|"
    r"cyprus|malta|luxembourg|scotland|edinburgh|manchester|glasgow|belfast|wales|cardiff|bracknell|"
    r"latvia|riga|slovakia|bratislava|croatia|zagreb|slovenia|pakistan|karachi|lahore|bangladesh|dhaka|"
    r"sri lanka|colombo|nepal|ghana|accra|morocco|tunisia|jordan|amman|bahrain|kuwait|oman|ecuador|quito|"
    r"guatemala|panama|dominican|puerto rico|jamaica|bengaluru|gurugram|kolkata|ahmedabad|kochi|coimbatore)\b",
    re.I)

# Sponsorship language in the job description
NO_SPONSOR = re.compile(
    r"(unable|not able|cannot|can ?not|will not|won'?t|do not|does not|don'?t|doesn'?t|are not|is not|not)\s+"
    r"(to\s+)?(provide|offer|sponsor|support|consider)\w*\s+(\w+\s+){0,5}?(sponsorship|visas?|h-?1b|immigration)|"
    r"\bno (visa |h-?1b |immigration )?sponsorship|sponsorship (is |will )?(not|n't) (be )?(available|provided|offered)|"
    r"without (the need for |requiring |needing |requiring the |the )?(current or future |future |now or in the "
    r"future )?(employer |visa |company )?sponsorship(?! for an export)|not eligible for (visa |h-?1b )?sponsorship|"
    r"(opt|cpt|stem opt)\b[^.]{0,40}\bnot (be )?(accepted|eligible|considered)|"
    r"not (accept|consider)\w*[^.]{0,30}\b(opt|cpt)\b", re.I)
CITIZEN_ONLY = re.compile(
    r"u\.?s\.? citizen(ship)? (is |status is )?(required|only)|must be (a )?u\.?s\.? citizens?|"
    r"u\.?s\.? citizens only|active (\w+ ){0,2}(security )?clearance|(secret|top secret|ts/sci|government) clearance|"
    r"\bts/sci\b|clearance (is |are )?required|(must|required to|need to) (hold|have|possess|obtain|maintain)[^.]{0,40}"
    r"clearance|(ability|able|eligible|eligibility) to obtain[^.]{0,40}clearance|"
    r"green card holders? only|permanent residents? only|citizens? or (lawful )?permanent residents? only", re.I)
YES_SPONSOR = re.compile(
    r"(visa|h-?1b|immigration) sponsorship (is |may be )?(available|offered|provided|supported)|"
    r"(we|company|employer) (will |do |can |may |is able to |are able to |is willing to |are willing to )"
    r"(provide |offer )?sponsor|sponsorship (is )?available|willing to sponsor|open to sponsor|"
    r"(will|can|may) sponsor (a |an )?(visa|h-?1b|work)|h-?1b (transfer|sponsorship) (welcome|available|supported)",
    re.I)


# %% Cell 2: small helpers
_local = threading.local()


def http() -> requests.Session:
    """One reusable connection per worker thread."""
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.headers.update(HEADERS)
    return _local.s


def get_json(url: str):
    """GET a URL and return its JSON. Retries a few times if the site is busy. Raises if it keeps failing."""
    for attempt in range(3):
        try:
            r = http().get(url, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"busy ({r.status_code})")
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def plain(raw: str) -> str:
    """HTML job description -> plain text."""
    raw = html.unescape(html.unescape(raw or ""))
    raw = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def iso(value) -> str:
    """Any date a board sends -> '2026-12-05T18:30:00+00:00' (UTC). Empty if missing."""
    if not value:
        return ""
    try:
        if isinstance(value, (int, float)):                           # Lever: milliseconds since 1970
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat(timespec="seconds")
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(
            timespec="seconds")
    except ValueError:
        return ""


# %% Cell 3: read one board -> list of jobs in one shape
# Each job: key, company, title, location, url, posted_at, us (True/False/None), text (may be empty)
def fetch_board(board: dict) -> list[dict]:
    ats, slug = board["ats"], board["slug"]
    if ats in career_sites.READERS:                       # big companies' own career sites (career_sites.py)
        return career_sites.READERS[ats](board)
    company = board.get("name_on_board") or board["company"]
    jobs = []
    if ats == "greenhouse":
        data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
        for j in data.get("jobs", []):
            jobs.append({"key": f"gh:{slug}:{j['id']}", "company": j.get("company_name") or company,
                         "title": j.get("title", ""), "location": (j.get("location") or {}).get("name", ""),
                         "url": j.get("absolute_url", ""), "posted_at": iso(j.get("first_published")),
                         "us": None, "text": "", "detail": f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{j['id']}"})
    elif ats == "lever":
        for j in get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json"):
            cats = j.get("categories") or {}
            locs = " / ".join(cats.get("allLocations") or [cats.get("location", "")])
            country = (j.get("country") or "").upper()
            text = " ".join([j.get("descriptionPlain", ""), j.get("additionalPlain", "")] +
                            [plain(x.get("content", "")) for x in j.get("lists", [])])
            jobs.append({"key": f"lv:{slug}:{j['id']}", "company": company, "title": j.get("text", ""),
                         "location": locs + (" (Remote)" if j.get("workplaceType") == "remote" else ""),
                         "url": j.get("hostedUrl", ""), "posted_at": iso(j.get("createdAt")),
                         "us": (country == "US") if country else None, "text": text})
    elif ats == "ashby":
        for j in get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}").get("jobs", []):
            countries = {((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry", "")}
            countries |= {((s.get("address") or {}).get("postalAddress") or {}).get("addressCountry", "")
                          for s in j.get("secondaryLocations") or []}
            countries.discard("")
            locs = " / ".join([j.get("location", "")] + [s.get("location", "") for s in j.get("secondaryLocations") or []])
            jobs.append({"key": f"ab:{slug}:{j['id']}", "company": company, "title": j.get("title", ""),
                         "location": locs + (" (Remote)" if j.get("isRemote") else ""),
                         "url": j.get("jobUrl", ""), "posted_at": iso(j.get("publishedAt")),
                         "us": any(c in ("United States", "USA", "US") for c in countries) if countries else None,
                         "text": j.get("descriptionPlain") or plain(j.get("descriptionHtml", ""))})
    elif ats == "workable":
        data = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true")
        for j in data.get("jobs", []):
            places = j.get("locations") or [{"city": j.get("city"), "region": j.get("state"),
                                             "country": j.get("country"), "countryCode": ""}]
            codes = {(x.get("countryCode") or "").upper() for x in places} | {
                "US" for x in places if x.get("country") == "United States"}
            codes.discard("")
            locs = " / ".join(", ".join(filter(None, [x.get("city"), x.get("region"), x.get("country")]))
                              for x in places if not x.get("hidden"))
            day = j.get("published_on") or j.get("created_at")     # Workable only gives the day
            jobs.append({"key": f"wk:{slug}:{j['shortcode']}", "company": data.get("name") or company,
                         "title": j.get("title", ""), "location": locs + (" (Remote)" if j.get("telecommuting") else ""),
                         "url": j.get("shortlink") or j.get("url", ""),
                         "posted_at": f"{day}T12:00:00+00:00" if day else "", "day_only": bool(day),
                         "us": ("US" in codes) if codes else None, "text": plain(j.get("description", ""))})
    elif ats == "smartrecruiters":
        offset, total = 0, 1
        while offset < total and offset < 5000:
            data = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={offset}")
            total = data.get("totalFound", 0)
            for j in data.get("content", []):
                loc = j.get("location") or {}
                jobs.append({"key": f"sr:{slug}:{j['id']}", "company": (j.get("company") or {}).get("name") or company,
                             "title": j.get("name", ""),
                             "location": (loc.get("fullLocation") or loc.get("city") or "") + (" (Remote)" if loc.get("remote") else ""),
                             "url": f"https://jobs.smartrecruiters.com/{slug}/{j['id']}",
                             "posted_at": iso(j.get("releasedDate")),
                             "us": (loc.get("country", "").lower() == "us") if loc.get("country") else None,
                             "text": "", "detail": j.get("ref", "")})
            offset += 100
    return jobs


# %% Cell 4: the filters
def right_role(title: str) -> bool:
    if not ROLE_WORDS.search(title) or TOO_SENIOR.search(title) or NEVER.search(title):
        return False
    return bool(DATA_ROLE.search(title)) or not NOT_YOUR_ROLE.search(title)


def job_level(title: str) -> str:
    """Seniority from the title: Entry, Mid, Senior or Not stated."""
    t = title.lower()
    if re.search(r"\b(senior|sr\.?|iii|iv|3|4|l[4-9])\b", t):
        return "Senior"
    if re.search(r"\b(entry|junior|jr\.?|associate|new grad|graduate|early career|university|campus|"
                 r"apprentice|i|1|l1|l2|level 1|20\d\d start)\b", t):
        return "Entry"
    if re.search(r"\b(ii|2|l3|mid|intermediate)\b", t):
        return "Mid"
    return "Not stated"


def company_size(open_jobs: int, own_site: bool) -> str:
    """Rough company size from how many jobs it has open right now (big companies run their own sites)."""
    if own_site or open_jobs >= 300:
        return "Big"
    return "Mid-size" if open_jobs >= 50 else "Startup / small"


def role_group(title: str) -> str:
    """Which of your role families a title belongs to (shown in the email)."""
    t = title.lower()
    if re.search(r"forward[- ]deployed", t):
        return "Forward Deployed"
    if re.search(r"machine learning|\bml\b|mlops|deep learning|computer vision|\bnlp\b|\bllm\b|gen ?ai|generative|"
                 r"\bai\b|artificial intelligence", t):
        return "AI / ML"
    if re.search(r"data scien|applied scien|decision scien|research scien", t):
        return "Data Science"
    if re.search(r"\bdata\b.{0,25}engineer|analytics engineer|etl|big data|data warehouse|data integration", t):
        return "Data Engineering"
    if re.search(r"analy|business intelligence|\bbi\b", t):
        return "Analyst / BI"
    return "Software Engineering"


def in_us(job: dict) -> bool:
    if job["us"] is not None:                                # the board told us the country
        return job["us"]
    loc = job["location"] or ""
    if not loc.strip() or re.search(r"\b\d+ locations\b|^\W*(in[- ]office|hybrid|on[- ]?site|office)\W*$", loc, re.I):
        return True                                          # no location / "3 Locations": keep it, you decide
    return looks_us(loc) is not False and (looks_us(loc) or bool(re.search(r"\bremote\b|anywhere", loc, re.I)))


def looks_us(text: str) -> bool | None:
    """True = names a US place, False = names only foreign places, None = doesn't say."""
    if US_WORDS.search(text) or US_COUNTRY.search(text):
        return True                                          # mentions a US place (even if others too)
    if NON_US.search(text):
        return False
    if US_CODES.search(text):
        return True                                          # "Austin, TX", "Remote - US"
    return None


def fill_description(job: dict) -> None:
    """Greenhouse and SmartRecruiters lists don't include the description, so fetch it for new jobs only."""
    if job["text"] or not job.get("detail"):
        return
    try:
        if job["key"].startswith(("or:", "wd:")):              # Oracle / Workday career sites
            job["text"] = career_sites.detail_text(job)
            return
        data = get_json(job["detail"])
        if job["key"].startswith("gh:"):
            job["text"] = plain(data.get("content", ""))
        else:
            sections = ((data.get("jobAd") or {}).get("sections") or {}).values()
            job["text"] = plain(" ".join((s or {}).get("text", "") for s in sections))
    except Exception:  # noqa: BLE001
        job["text"] = ""


def sponsorship_tag(text: str) -> str:
    if CITIZEN_ONLY.search(text):
        return "🚫 citizens only / clearance"
    if NO_SPONSOR.search(text):
        return "⚠️ says no sponsorship"
    if YES_SPONSOR.search(text):
        return "✅ sponsors"
    return ""


def sponsorship_quote(text: str) -> str:
    """The sentence that triggered the tag, so you can see exactly what the job says."""
    for pattern in (CITIZEN_ONLY, NO_SPONSOR, YES_SPONSOR):
        m = pattern.search(text)
        if m:
            start = max(text.rfind(".", 0, m.start()) + 1, m.start() - 150)
            end = text.find(".", m.end())
            end = len(text) if end == -1 or end - m.end() > 150 else end + 1
            return re.sub(r"\s+", " ", text[start:end]).strip()
    return ""


# %% Cell 5: memory of jobs already seen
def load_seen() -> dict:
    if not SEEN_FILE.exists():
        return {}
    with gzip.open(SEEN_FILE, "rt") as f:
        return json.load(f)


def save_seen(seen: dict, current_keys: set) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=FORGET_AFTER_DAYS)).isoformat()
    seen = {k: v for k, v in seen.items() if k in current_keys or v > cutoff}   # forget long-gone jobs
    tmp = SEEN_FILE.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        json.dump(seen, f)
    tmp.replace(SEEN_FILE)


# %% Cell 6: one full run
def run() -> list[dict]:
    started = time.time()
    with BOARDS_FILE.open() as f:
        boards = list(csv.DictReader(f))
    boards += career_sites.load_sites()                      # Amazon, Google, Apple, JPMorgan, Workday...
    seen = load_seen()
    first_run = not seen
    # New titles were added since the last run? Then this run quietly learns the newly matching jobs
    # (like a brand-new board) instead of emailing hundreds of jobs that were already open.
    marker = f"_filter_v{FILTER_VERSION}"
    filter_changed = not first_run and marker not in seen
    now = datetime.now(timezone.utc)

    # 1. Read every board at the same time
    all_jobs, failed = [], []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(fetch_board, b): b for b in boards}
        for fut in as_completed(futures):
            try:
                board = futures[fut]
                jobs = fut.result()
                extra = {"uiuc_hires": int(board.get("uiuc_hires") or 0),          # UIUC CPT/OPT hires here
                         "size": company_size(len(jobs), board["ats"] in career_sites.READERS),
                         "company_jobs": len(jobs)}                                 # open jobs at this company
                all_jobs.extend({**j, **extra} for j in jobs)
            except Exception as e:  # noqa: BLE001
                b = futures[fut]
                failed.append(f"{b['ats']}:{b['slug']} ({str(e)[:60]})")

    # 2. Filter: your roles, in the US
    matching = [j for j in all_jobs if right_role(j["title"]) and in_us(j)]

    # 3. Which ones are new?
    fresh_cutoff = (now - timedelta(hours=FIRST_RUN_HOURS if first_run else FRESH_DAYS * 24)).isoformat()
    first_look_cutoff = (now - timedelta(hours=FIRST_RUN_HOURS)).isoformat()
    known_boards = set() if filter_changed else {k.rsplit(":", 1)[0] for k in seen if not k.startswith("_")}
    new, keys_now = [], {j["key"] for j in all_jobs}
    for j in matching:
        if j["key"] in seen:
            continue
        seen[j["key"]] = now.isoformat(timespec="seconds")
        board_is_new = j["key"].rsplit(":", 1)[0] not in known_boards
        if board_is_new and not j["posted_at"]:
            continue                                         # brand-new board with no dates: just learn it
        cutoff = first_look_cutoff if board_is_new else fresh_cutoff
        if j["posted_at"] and j["posted_at"] < cutoff:
            continue                                         # old job we just hadn't seen before: skip quietly
        new.append(j)

    # The same job is sometimes on two boards (e.g. Lever and SmartRecruiters): keep one
    unique, fingerprints = [], set()
    for j in new:
        fp = (j["company"].lower(), j["title"].lower().strip(), j["location"].lower().strip())
        if fp not in fingerprints:
            fingerprints.add(fp)
            unique.append(j)
    new = unique

    # 4. Read descriptions of new jobs (only the ones we still need) and tag sponsorship
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(fill_description, new))
    for j in new:
        j["sponsorship"] = sponsorship_tag(j["text"])
        j["sponsorship_quote"] = sponsorship_quote(j["text"])
        j["found_at"] = now.isoformat(timespec="seconds")
        j["role_group"] = role_group(j["title"])
        j["level"] = job_level(j["title"])

    # Order for the email: newest first, and citizens-only / clearance jobs at the bottom
    new.sort(key=lambda j: j["posted_at"] or "", reverse=True)
    new.sort(key=lambda j: j["sponsorship"].startswith("🚫"))

    seen[marker] = now.isoformat(timespec="seconds")         # refreshed every run, so it is never forgotten
    save_seen(seen, keys_now)
    NEW_JOBS_FILE.write_text(json.dumps(
        [{k: v for k, v in j.items() if k not in ("text", "detail")} for j in new], indent=1, ensure_ascii=False))

    print(f"Read {len(boards):,} boards in {time.time() - started:.0f}s ({len(failed)} failed), "
          f"{len(all_jobs):,} open jobs, {len(matching):,} match your roles in the US.")
    print(f"{'First run: learned what is already posted. ' if first_run else ''}"
          f"{'New titles added: learned the jobs already open, kept only the last 24 hours. ' if filter_changed else ''}"
          f"{len(new)} new jobs saved to {NEW_JOBS_FILE.name}.")
    if failed:
        print("Failed boards (will retry next run): " + "; ".join(failed[:5]) + (" ..." if len(failed) > 5 else ""))
    return new


if __name__ == "__main__":
    for j in run()[:40]:
        age = ""
        if j["posted_at"]:
            mins = (datetime.now(timezone.utc) - datetime.fromisoformat(j["posted_at"])).total_seconds() / 60
            age = f"{mins / 60:.0f}h ago" if mins >= 60 else f"{mins:.0f}m ago"
        print(f"  {age:>7}  {j['company'][:24]:24}  {j['title'][:55]:55}  {j['location'][:30]:30}  {j['sponsorship']}")
