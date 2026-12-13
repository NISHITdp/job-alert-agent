# File: networking.py — every evening at 8:30 PM Central: 10 alumni + 4 funded-startup founders to connect with,
# each with a LinkedIn link and a ready-to-paste connection note (max 300 characters, LinkedIn Premium).
#
# What it does, in plain words:
#   1. ALUMNI: searches the public web (Tavily, free plan) for LinkedIn profiles of people who studied in your
#      programs (UIUC MSIM, MCS, MSCS, MCS-DS, MSTM, MSBA, MS Statistics, MSFE, Gies MBA / iMBA, other Gies
#      master's, or DJ Sanghvi) and now work full time in data / AI / software / analytics roles, at ANY company.
#      It skips students and 2026+ grads, interns, professors and teaching staff, senior leaders (Director, VP...)
#      and anyone whose profile shows years before 2014 (graduated long before 2020). UIUC staff who aren't
#      faculty are fine. Order: UIUC master's grads in your field first (MSIM, MCS, MSCS, MCS-DS, MSBA, MSTM,
#      MS Statistics, MSFE), then other UIUC, then DJ Sanghvi (max 2 a day). Hiring companies first in each group.
#   2. FOUNDERS: reads free funding news (Google News) for startups that raised money in the last week, keeps
#      AI / data / software ones, and searches for a founder's or CEO's LinkedIn profile.
#   3. Writes a short, friendly note for each person: connect, learn about their work, stay in touch. No referral
#      ask, no em dashes, never over 300 characters.
#   4. Sends ONE email: "🤝 Networking for Mon Dec 14: 10 alumni + 4 founders".
#   It never logs into or reads LinkedIn itself: it only uses search results, and you send the requests yourself.
#   Nobody is ever shown twice. Only a scrambled fingerprint of each profile link is saved (the repo is public).
#
# Run it from the project folder:
#   python networking.py               # sends today's email if it's past 8:30 PM Central and not sent yet
#   python networking.py --now --dry   # test: builds today's list now, saves data/networking_preview.html,
#                                      # sends and saves nothing (uses about 10 of your Tavily searches)

# %% Cell 1: imports and settings
import hashlib
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus

import requests

import fetch_jobs
from claude_alerts import watched_names
from send_email import LOCAL_TIME, load_env, send

DATA_DIR = Path(__file__).parent / "data"
STATE_FILE = DATA_DIR / "networking.json"
PREVIEW_FILE = DATA_DIR / "networking_preview.html"

SEND_AT = (20, 30)              # 8:30 PM Central
ALUMNI_PER_DAY = 10
FOUNDERS_PER_DAY = 4            # 14 invites a day = 98 a week, under LinkedIn's ~100 a week limit
ALUMNI_SEARCHES_MAX = 6         # Tavily searches per day for alumni (free plan: 1,000 a month in total)
FOUNDER_SEARCHES_MAX = 6        # one search per startup, to find its founder
NOTE_MAX = 300                  # LinkedIn Premium note limit
START_DATE = "2026-12-14"       # first email

ME = {"role": "Data Scientist", "where": "UIUC's Soybean Innovation Lab", "program": "MSIM"}

# Your programs: (short name, how people write it on LinkedIn, words that must appear to count as a match)
PROGRAMS = [
    ("MSIM", '"University of Illinois" "Information Management"', r"information management|\bmsim\b|ischool|school of information"),
    ("MCS", '"University of Illinois" "Master of Computer Science"', r"master of computer science|\bmcs\b"),
    ("MSCS", '"University of Illinois" "Master of Science" "Computer Science"', r"computer science"),
    ("MCS-DS", '"University of Illinois" "Master of Computer Science" "Data Science"', r"data science|mcs-ds"),
    ("MSTM", '"University of Illinois" "Technology Management"', r"technology management|\bmstm\b"),
    ("MSBA", '"Gies College of Business" "Business Analytics"', r"business analytics|\bmsba\b"),
    ("MS Statistics", '"University of Illinois" "Master" "Statistics"', r"statistics"),
    ("MSFE", '"University of Illinois" "Financial Engineering"', r"financial engineering|\bmsfe\b"),
    ("Gies MBA", '"Gies College of Business" MBA', r"\bmba\b|imba"),
    ("Gies", '"Gies College of Business" "Master of Science"', r"gies"),
    ("DJ Sanghvi", '"Dwarkadas J. Sanghvi" OR "DJ Sanghvi" OR "DJSCE" "United States"', r"sanghvi|djsce"),
]
ROLES = ["data scientist", "data engineer", "data analyst", "machine learning engineer", "software engineer",
         "AI engineer", "analytics engineer", "business analyst", "product analyst", "forward deployed engineer"]

NOT_WORKING_YET = re.compile(
    r"\bstudent\b|candidate|\bintern(ship)?\b|teaching assistant|research assistant|graduate assistant|"
    r"\b202[6-9]\b|seeking|open to work|looking for|aspiring|graduating|incoming|in progress", re.I)
TOO_SENIOR = re.compile(r"\b(director|vp|vice president|head of|chief|principal|staff|partner|\bdean\b|managing)\b",
                        re.I)
TEACHES = re.compile(r"professor|faculty|lecturer|instructor|postdoc|post-doctoral|adjunct|teaching|"
                     r"research scientist at (the )?university", re.I)
NOT_A_COMPANY = re.compile(r"^\d+\+?\s*(years?|yrs)|master|bachelor|university|college|school|\bms\b|\bmba\b|"
                           r"\bphd\b|education|experience|\.\.\.$|…$", re.I)
FIELD_PROGRAMS = {"MSIM", "MCS", "MCS-DS", "MSBA", "MSTM", "MS Statistics", "MSFE"}   # your field, ranked first
MAX_DJ_SANGHVI = 2              # per day; the rest are UIUC
FUNDING_NEWS = [  # Google News searches (free RSS), last 7 days
    '"raises" ("seed" OR "Series A" OR "Series B") AI startup',
    '"raises" ("seed" OR "Series A") data startup',
    '"secures" ("seed" OR "Series A") AI',
]
STARTUP_WORDS = re.compile(r"\bai\b|artificial intelligence|machine learning|\bdata\b|analytics|software|"
                           r"platform|developer|agent|llm|automation|cloud|saas|robotics", re.I)
NOT_STARTUP = re.compile(r"\b(microsoft|google|amazon|meta|apple|nvidia|openai|anthropic|oracle|ibm|"
                         r"india|uk|europe|london|berlin|paris|israel|china|singapore|indian)\b", re.I)


# %% Cell 2: memory (only fingerprints of profile links, never names, since the repo is public)
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"last_sent": "", "shown": {}, "alumni_next": 0, "founder_companies": {}}


def fingerprint(url: str) -> str:
    slug = re.sub(r"[?#].*$", "", url.lower()).rstrip("/").split("/in/")[-1]
    return hashlib.sha256(slug.encode()).hexdigest()[:16]


# %% Cell 3: web search (Tavily free plan)
RAW = []                        # raw search results, saved in dry runs to data/networking_raw.json


def search(query: str) -> list[dict]:
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        raise SystemExit("No TAVILY_API_KEY: add it to .env (Mac) and to GitHub secrets (cloud).")
    r = requests.post("https://api.tavily.com/search", timeout=40, headers={"Authorization": f"Bearer {key}"},
                      json={"query": query, "include_domains": ["linkedin.com"], "max_results": 20,
                            "search_depth": "basic"})
    r.raise_for_status()
    results = [x for x in r.json().get("results", []) if "linkedin.com/in/" in x.get("url", "")]
    RAW.append({"query": query, "results": results})
    return results


def field(content: str, name: str) -> str:
    m = re.search(rf"^{name}:\s*(.+)$", content, re.M)
    return m.group(1).strip() if m else ""


def section(content: str, name: str) -> list[str]:
    """Lines of a '## Experience' / '## Education' section ('- ' items)."""
    m = re.search(rf"^##\s*{name}\s*\n(.*?)(?=^##\s|\Z)", content, re.M | re.S)
    return [l[2:].strip() for l in (m.group(1).splitlines() if m else []) if l.startswith("- ")]


def parse_profile(result: dict) -> dict:
    """Search results carry a short profile: '# Name', Headline, Current role, Location, Experience (total time),
    then '## Experience' (- Role at Company (Mon YYYY to present)) and '## Education' (- School, Degree, Field)."""
    c = result.get("content", "")
    title = re.sub(r"\s*\|\s*LinkedIn.*$", "", result.get("title", "")).strip()
    m = re.search(r"^#\s+(.+)$", c, re.M)
    name = m.group(1).strip() if m else ("" if title.startswith("http") else re.split(r"\s+[-–|]\s+", title)[0])
    jobs = section(c, "Experience")
    current = next((j for j in jobs if re.search(r"to present\)", j)), "")
    role, company = "", ""
    if current:
        m = re.match(r"(.+?)\s+at\s+(.+?)\s*\(", current)
        if m:
            role, company = m.group(1).strip(), m.group(2).strip()
    headline = field(c, "Headline")
    if not company:                                              # fall back to "Role @ Company" in the headline
        m = re.match(r"(.+?)\s+(?:at|@)\s+([^|,]+)", headline)
        if m:
            role, company = m.group(1).strip(), m.group(2).strip()
    role = field(c, "Current role") or role
    years = re.match(r"(\d+)\s+year", field(c, "Experience"))
    return {"name": re.sub(r"\s*\(.*?\)|,.*$", "", name).strip(), "role": role, "company": company,
            "headline": headline, "location": field(c, "Location"), "education": section(c, "Education"),
            "experience_years": int(years.group(1)) if years else None, "jobs": jobs,
            "url": result["url"].split("?")[0], "text": f"{result.get('title', '')} {c}"}


# %% Cell 4: alumni
UIUC = re.compile(r"urbana|\buiuc\b|gies college|grainger|university of illinois(?!\s*(at\s*)?(chicago|springfield|"
                  r"system))", re.I)                             # "University of Illinois System" is usually UIC
EMPLOYEE = re.compile(r"scientist|engineer|analyst|developer|architect|consultant|specialist|manager|associate|"
                      r"programmer|researcher|\blead\b|\bswe\b|\bsde\b|modeler|strategist", re.I)
FIELD_WORDS = [("MSIM", r"information management|information science"), ("MCS-DS", r"data science"),
               ("MCS", r"computer science|\bmcs\b"), ("MSTM", r"technology management"),
               ("MSBA", r"business analytics"), ("MS Statistics", r"statistic"),
               ("MSFE", r"financial engineering"), ("Gies MBA", r"\bmba\b|business administration")]


def which_program(p: dict, searched: tuple) -> str:
    """The program the profile's Education section actually shows (a note never says 'fellow MSIM grad'
    unless it's true). '' = not an alum of UIUC or DJ Sanghvi."""
    for entry in p["education"]:
        if searched[0] == "DJ Sanghvi":
            if re.search(r"sanghvi|djsce", entry, re.I):
                return "DJ Sanghvi"
            continue
        if not UIUC.search(entry):
            continue
        master = re.search(r"master|\bm\.?s\.?\b|\bmcs\b|\bmba\b|graduate", entry, re.I)
        for name, pattern in FIELD_WORDS:
            if re.search(pattern, entry, re.I):
                return name if master else "UIUC (BS)"
        return "UIUC (MS)" if master else "UIUC"
    return ""


def location_text(text: str) -> str:
    """The part of a profile that says where they are, without school names ('University of Illinois' is not
    where someone works now)."""
    m = re.search(r"Location:\s*([^·\n|]+)", text)
    if m:
        return m.group(1)
    return re.sub(r"university of illinois[\w\s,-]*|illinois (institute|state)[\w\s]*|gies college[\w\s]*|"
                  r"urbana[- ]champaign", " ", text, flags=re.I)


def is_good_alum(p: dict, program: tuple, state: dict) -> str:
    """'' = keep, otherwise the reason to skip."""
    if fingerprint(p["url"]) in state["shown"]:
        return "already shown"
    if not p["name"] or len(p["name"].split()) < 2 or not p["company"] or not p["role"]:
        return "no clear name, job or company"
    if not p["program"]:
        return "not an alum (no UIUC Urbana-Champaign / DJ Sanghvi degree in Education)"
    edu = " ".join(p["education"])
    if re.search(r"in progress|expected|candidate", edu, re.I) or \
            NOT_WORKING_YET.search(f"{p['role']} {p['headline']}"):
        return "still a student or 2026+ grad"
    years = [int(y) for y in re.findall(r"\b(19\d\d|20\d\d)\b", edu)]
    if years and (max(years) >= 2026 or max(years) < 2020):
        return f"graduated {max(years)} (outside 2020 to 2025)"
    started = re.search(r"\((\w+ )?(\d{4}) to present\)", next((j for j in p["jobs"] if "to present" in j), ""))
    if started and int(started.group(2)) < 2020:
        return f"in the current job since {started.group(2)} (working since before 2020)"
    if p["experience_years"] is not None and p["experience_years"] > 10:
        return f"{p['experience_years']} years of experience (graduated long before 2020)"
    if TEACHES.search(p["role"]) or re.search(r"\b(teaching|research|graduate) assistant\b", p["role"], re.I):
        return "professor, teaching or research staff"
    if TOO_SENIOR.search(p["role"]):
        return "senior leader"
    if not fetch_jobs.ROLE_WORDS.search(p["role"]) or not EMPLOYEE.search(p["role"]):
        return f"not a data / AI / software job title ({p['role'][:30]})"
    if fetch_jobs.looks_us(p["location"] or location_text(p["text"])) is False:
        return "not in the US"
    return ""


def find_alumni(state: dict, hiring: set) -> tuple[list[dict], int]:
    field = [p for p in PROGRAMS if p[0] in FIELD_PROGRAMS]
    others = [p for p in PROGRAMS if p[0] not in FIELD_PROGRAMS]
    combos = [(prog, role) for role in ROLES for prog in field] + \
             [(prog, role) for role in ROLES for prog in others]  # your field first, then the rest
    found, searches, companies = [], 0, set()
    while len(found) < ALUMNI_PER_DAY * 2 and searches < ALUMNI_SEARCHES_MAX:
        program, role = combos[state["alumni_next"] % len(combos)]
        state["alumni_next"] += 1
        searches += 1
        try:
            results = search(f'{program[1]} "{role}"')
        except requests.RequestException as e:
            print(f"  search failed ({str(e)[:60]})")
            continue
        for r in results:
            p = parse_profile(r)
            p["program"] = which_program(p, program)
            company_key = re.sub(r"[^a-z0-9]", "", p["company"].lower())
            if is_good_alum(p, program, state) or company_key in companies:
                continue                                         # one person per company per day
            companies.add(company_key)
            p["hiring"] = company_key in hiring
            found.append(p)
    def tier(p):
        if p["program"] in FIELD_PROGRAMS:
            return 0                                             # UIUC master's in your field
        if p["program"] in ("UIUC (MS)", "Gies MBA"):
            return 1                                             # other UIUC master's
        return 2 if p["program"] != "DJ Sanghvi" else 3          # UIUC bachelor's, then DJ Sanghvi
    found.sort(key=lambda p: (tier(p), not p["hiring"], p["program"] != ME["program"]))
    picked, dj = [], 0
    for p in found:
        if p["program"] == "DJ Sanghvi":
            if dj >= MAX_DJ_SANGHVI:
                continue
            dj += 1
        picked.append(p)
    return picked[:ALUMNI_PER_DAY], searches


# %% Cell 5: founders of startups that just raised money
def funding_news() -> list[dict]:
    """Recent 'X raises $NM Series A' headlines -> [{company, amount, round, headline, link, when}]."""
    out, seen = [], set()
    for q in FUNDING_NEWS:
        url = f"https://news.google.com/rss/search?q={quote_plus(q + ' when:7d')}&hl=en-US&gl=US&ceid=US:en"
        try:
            root = ET.fromstring(requests.get(url, timeout=30).content)
        except Exception as e:  # noqa: BLE001
            print(f"  news search failed ({str(e)[:60]})")
            continue
        for item in root.iter("item"):
            headline = re.sub(r"\s+-\s+[^-]+$", "", item.findtext("title") or "")      # drop " - TechCrunch"
            m = re.match(r"(.{2,60}?)\s*,?\s+(?:raises|secures|lands|closes|nabs|bags)\s+\$?([\d.]+\s*(?:million|billion|[mb]))?",
                         headline, re.I)
            if not m:
                continue
            company = m.group(1).strip()
            d = re.search(r"(?:startup|company|firm|platform|maker|provider|developer|unicorn|lab|labs)\s+(.+)$",
                          company, re.I)                         # "Serbian-Founded AI Startup Hoid" -> "Hoid"
            if d:
                company = d.group(1)
            company = re.sub(r"['’]s$", "", company).strip()
            if not company or company[0].islower() or re.search(r"\b(the|its|this|how|why)\b", company, re.I):
                continue
            rnd = re.search(r"pre-seed|seed|series [a-c]", headline, re.I)
            key = re.sub(r"[^a-z0-9]", "", company.lower())
            if key in seen or len(company.split()) > 4 or NOT_STARTUP.search(headline) or \
                    not STARTUP_WORDS.search(headline):
                continue
            seen.add(key)
            out.append({"company": company, "amount": (m.group(2) or "").strip(),
                        "round": rnd.group(0).title() if rnd else "funding", "headline": headline,
                        "link": item.findtext("link") or "", "when": item.findtext("pubDate") or ""})
    return out


def find_founders(state: dict) -> tuple[list[dict], int]:
    found, searches = [], 0
    for startup in funding_news():
        key = re.sub(r"[^a-z0-9]", "", startup["company"].lower())
        if key in state["founder_companies"]:
            continue
        if len(found) >= FOUNDERS_PER_DAY or searches >= FOUNDER_SEARCHES_MAX:
            break
        searches += 1
        try:
            results = search(f'"{startup["company"]}" startup founder OR co-founder OR CEO OR CTO')
        except requests.RequestException:
            continue
        want = re.sub(r"[^a-z0-9]", "", startup["company"].lower())
        people = [parse_profile(r) for r in results]
        people.sort(key=lambda p: re.sub(r"[^a-z0-9]", "", p["company"].lower()) != want)   # exact company first
        for p in people:
            at = re.sub(r"[^a-z0-9]", "", p["company"].lower())
            if fingerprint(p["url"]) in state["shown"] or not p["name"] or not at or \
                    not (at.startswith(want) or want.startswith(at)) or \
                    not re.search(r"founder|\bceo\b|\bcto\b|chief", f"{p['role']} {p['headline']}", re.I) or \
                    fetch_jobs.looks_us(p["location"] or p["headline"]) is False:   # founders outside the US: skip
                continue
            if not p["location"] and any(fetch_jobs.NON_US.search(e) or
                                         re.search(r"universit[äéàa]t|universidad|universit[eé]|universit[àa]|"
                                                   r"universiteit|hochschule", e, re.I) for e in p["education"]):
                continue                                         # no location and studied abroad: likely abroad
            p.update(startup)
            p["company"] = startup["company"]
            found.append(p)
            state["founder_companies"][key] = datetime.now(timezone.utc).date().isoformat()
            break
    return found, searches


# %% Cell 6: connection notes (max 300 characters, no em dashes)
TOPICS = {"Data Science": "data science", "AI / ML": "AI and ML", "Data Engineering": "data platforms",
          "Analyst / BI": "analytics", "Software Engineering": "engineering", "Forward Deployed": "customer-facing AI"}


def note_for_alum(p: dict) -> str:
    first = p["name"].split()[0]
    topic = TOPICS.get(fetch_jobs.role_group(p["role"] or "data scientist"), "data")
    if p["program"] == "DJ Sanghvi":
        shared, me = "DJ Sanghvi alum", "I did my BE in Computer Science there and my MSIM at UIUC, and I'm now a Data Scientist at UIUC"
    elif p["program"] == ME["program"]:
        shared, me = "UIUC MSIM grad", f"I'm now a {ME['role']} at {ME['where']}"
    elif p["program"] == "MCS" or p["program"] == "MCS-DS":
        shared, me = "Illini", f"I did my MSIM at UIUC and I'm now a {ME['role']} at {ME['where']}"
    else:
        shared, me = "Illini", f"I did my MSIM at UIUC and I'm now a {ME['role']} at {ME['where']}"
    options = [
        f"Hi {first}, fellow {shared} here! {me}. I'd love to connect and learn about your work as {p['role']} at "
        f"{p['company']} and how your team approaches {topic}. Looking forward to staying in touch!",
        f"Hi {first}, as a fellow {shared}, I'd love to connect. {me}, and I'm really curious about the {topic} "
        f"work at {p['company']}. Hope to stay in touch!",
        f"Hi {first}, fellow {shared} here! {me}. Your work as {p['role']} at {p['company']} caught my eye, and "
        f"I'd love to connect and hear how you like the team.",
        f"Hi {first}, fellow {shared} here! Would love to connect and learn about {p['company']} and your "
        f"{topic} work. Hope to stay in touch!",
    ]
    return pick(options, p["url"])


def note_for_founder(p: dict) -> str:
    first = p["name"].split()[0]
    rnd = f"{p['round']}" if p["round"] != "funding" else "raise"
    options = [
        f"Hi {first}, congrats on {p['company']}'s recent {rnd}! I'm a Data Scientist (UIUC MSIM) building ML "
        f"models and data pipelines. I'd love to connect and follow what you're building as the team grows.",
        f"Hi {first}, congrats on the {rnd} for {p['company']}! I work as a Data Scientist at UIUC (MSIM) on ML "
        f"and data pipelines, and I'd love to connect and keep up with what you're building.",
        f"Hi {first}, congrats on {p['company']}'s {rnd}! Data Scientist here (UIUC MSIM), would love to connect "
        f"and follow your journey.",
    ]
    return pick(options, p["url"])


def pick(options: list[str], url: str) -> str:
    """A different wording per person (so notes don't all look the same), always within 300 characters."""
    start = int(fingerprint(url), 16) % len(options)
    for note in options[start:] + options[:start]:
        note = note.replace("—", ":").replace("–", "-")
        if len(note) <= NOTE_MAX:
            return note
    return options[-1][:NOTE_MAX]


# %% Cell 7: the email
def person_card(p: dict, note: str, founder: bool) -> str:
    e = html.escape
    if founder:
        sub = (f'{e(p["role"] or "Founder")} · <b>{e(p["company"])}</b> raised {e(p["amount"] or "")} {e(p["round"])} · '
               f'<a href="{e(p["link"])}" style="color:#57606a">news</a>')
    else:
        badge = " · 🟢 hiring now (the agent watches them)" if p.get("hiring") else ""
        sub = f'{e(p["role"])} · <b>{e(p["company"])}</b> · {e(p["program"])} alum{badge}'
    return ('<div style="padding:12px 0;border-bottom:1px solid #d0d7de">'
            f'<a href="{e(p["url"])}" style="font-size:16px;font-weight:600;color:#0969da;text-decoration:none">'
            f'{e(p["name"])}</a><br><span style="font-size:14px">{sub}</span>'
            '<div style="margin-top:6px;padding:8px 10px;background:#f6f8fa;border-radius:6px;font-size:14px;'
            f'font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif">{e(note)}</div>'
            f'<span style="font-size:12px;color:#8c959f">{len(note)} / 300 characters</span></div>')


def build_email(alumni: list, founders: list, day: str) -> tuple[str, str, str]:
    subject = f"🤝 Networking for {day}: {len(alumni)} alumni + {len(founders)} founders"
    body = ['<meta charset="utf-8"><div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;'
            'max-width:680px">',
            '<p style="font-size:14px;color:#57606a">Open each profile, click Connect, add a note, paste. '
            'Send all 14 today to stay under LinkedIn\'s ~100 invites a week.</p>']
    text = [subject + "\n"]
    for title, people, founder in (("UIUC and DJ Sanghvi alumni", alumni, False),
                                   ("Founders of startups that just raised money", founders, True)):
        body.append(f'<h3 style="margin:20px 0 0;font-size:15px">{title} ({len(people)})</h3>')
        if not people:
            body.append('<p style="font-size:13px;color:#57606a">None found today.</p>')
        for p in people:
            note = note_for_founder(p) if founder else note_for_alum(p)
            body.append(person_card(p, note, founder))
            text.append(f"{p['name']} | {p['role']} | {p['company']}\n{p['url']}\nNote: {note}\n")
    body.append('<p style="margin-top:24px;font-size:12px;color:#8c959f">Sent by networking.py. Found through public '
                'web search only. Nobody is shown twice.</p></div>')
    return subject, "".join(body), "\n".join(text)


# %% Cell 8: run once a day
def run() -> None:
    load_env()
    dry, now = "--dry" in sys.argv, datetime.now(LOCAL_TIME)
    state = load_state()
    today = now.date().isoformat()
    if "--now" not in sys.argv:
        if today < START_DATE or (now.hour, now.minute) < SEND_AT or state["last_sent"] == today:
            return                                               # not time yet, or already sent today
    hiring = watched_names()
    alumni, a_searches = find_alumni(state, hiring)
    founders, f_searches = find_founders(state)
    print(f"Networking: {len(alumni)} alumni ({a_searches} searches), {len(founders)} founders ({f_searches} searches)")
    subject, body, text = build_email(alumni, founders, now.strftime("%a %b %-d"))
    if dry:
        PREVIEW_FILE.write_text(body)
        (DATA_DIR / "networking_raw.json").write_text(json.dumps(RAW, indent=1, ensure_ascii=False))
        print(f"Dry run: nothing sent or saved. Preview in {PREVIEW_FILE}\n  Subject would be: {subject}")
        return
    if alumni or founders:
        send(subject, body, text, sender_name="Networking Agent")
        print(f"Email sent: {subject}")
    for p in alumni + founders:
        state["shown"][fingerprint(p["url"])] = today
    state["last_sent"] = today
    STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True))


if __name__ == "__main__":
    run()
