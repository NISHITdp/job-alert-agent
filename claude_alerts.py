# File: claude_alerts.py — "Claude job alerts": jobs and LinkedIn posts the main agent can't see, in their own email.
#
# What it does, in plain words:
#   The main agent (fetch_jobs.py) reads ~2,600 company job boards directly. This file covers what it can't:
#   companies whose sites block programs (most Workday sites, Meta, Tesla...), companies it doesn't know yet,
#   and LinkedIn hiring posts. Every 15 minutes it collects results from free sources:
#     1. Your Google Alerts emails (Gmail, read-only): job-board results and LinkedIn posts
#     2. Free GitHub job lists: SimplifyJobs New Grad, Jobright Data Analysis / Software Engineer / Business Analyst
#     3. Tavily web search (free plan, 1,000 searches a month), every 3 hours: LinkedIn posts and Workday jobs
#   Then it cleans them up the way Google Alerts can't:
#     - only your roles (same title filter as the agent), only the US
#     - LinkedIn posts only if posted in the last 24 hours (the exact time is inside the link)
#     - no recruiters / job copiers, no repeats, and nothing the main agent already watches
#   and emails what's left in a separate email: "🔎 Claude job alerts: ...".
#   Quiet hours (11 PM to 5 AM Central) work like the main email: saved and sent after 5 AM.
#
# Run it from the project folder:
#   python claude_alerts.py               # does nothing if it ran in the last 15 minutes
#   python claude_alerts.py --now --dry   # test on your Mac: saves data/claude_preview.html, sends and saves nothing

# %% Cell 1: imports and settings
import csv
import email
import html
import imaplib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests

import career_sites
import fetch_jobs
from discover import RECRUITERS, watched
from send_email import LOCAL_TIME, ago, chips, is_quiet_time, load_env, send, summary

DATA_DIR = Path(__file__).parent / "data"
STATE_FILE = DATA_DIR / "claude_alerts.json"        # last run times + everything already sent
PENDING_FILE = DATA_DIR / "claude_pending.json"     # found during quiet hours, sent after 5 AM
PREVIEW_FILE = DATA_DIR / "claude_preview.html"

EVERY_MINUTES = 14                 # the workflow calls this every 5 minutes; it works every ~15
TAVILY_EVERY_MINUTES = 235         # Tavily every ~4 hours: 6 runs x 3 searches = ~560 a month (free: 1,000,
                                   # networking.py uses the other ~400)
TAVILY_PER_RUN = 3
POST_MAX_HOURS = 24                # LinkedIn posts older than this are dropped
LIST_MAX_DAYS = 1                  # GitHub list rows: posted today or yesterday
FORGET_DAYS = 30                   # forget what was sent after this

LISTS = {   # name -> raw README of a free GitHub job list
    "SimplifyJobs": "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/README.md",
    "Jobright Data Analysis": "https://raw.githubusercontent.com/jobright-ai/2026-Data-Analysis-New-Grad/master/README.md",
    "Jobright Software Engineer":
        "https://raw.githubusercontent.com/jobright-ai/2026-Software-Engineer-New-Grad/master/README.md",
    "Jobright Business Analyst":
        "https://raw.githubusercontent.com/jobright-ai/2026-Business-Analyst-New-Grad/master/README.md",
}
TAVILY_SEARCHES = [   # (what to search, which site) — one rotating list, 3 per run
    ("hiring data scientist", "linkedin.com"), ("data scientist", "myworkdayjobs.com"),
    ("hiring data analyst", "linkedin.com"), ("data analyst", "myworkdayjobs.com"),
    ("hiring machine learning engineer", "linkedin.com"), ("machine learning engineer", "myworkdayjobs.com"),
    ("hiring AI engineer", "linkedin.com"), ("AI engineer", "myworkdayjobs.com"),
    ("hiring data engineer", "linkedin.com"), ("data engineer", "myworkdayjobs.com"),
    ("hiring software engineer new grad", "linkedin.com"), ("business analyst", "myworkdayjobs.com"),
]
HIRING_WORDS = re.compile(r"\bhiring\b|join (our|my|the) team|open (role|position)s?|looking for|we'?re growing|"
                          r"opening|apply|job alert|now recruiting", re.I)


# %% Cell 2: memory
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"last_run": "", "last_alert_email": "", "last_tavily": "", "tavily_next": 0, "sent": {}}


def fingerprint(item: dict) -> str:
    """One id per job or post, so the same thing is never sent twice (even from two sources)."""
    if item["kind"] == "post":
        m = re.search(r"activity[-:](\d{19})", item["url"])
        if m:
            return "post:" + m.group(1)
    title = re.sub(r"\(.*?\)|job details.*$", " ", item["title"].lower())        # "(UIUC Spring 2027)" -> same job
    title = re.sub(r"[^a-z0-9]+", " ", title).strip()
    company = re.sub(r"[^a-z0-9]+", " ", item["company"].lower()).strip()
    return f"job:{company}|{title}" if company else "url:" + item["url"].split("?")[0].lower()


# %% Cell 3: small helpers
def linkedin_post_time(url: str) -> datetime | None:
    """LinkedIn post links contain an 'activity' number; its first 41 bits are the post time in milliseconds."""
    m = re.search(r"activity[-:](\d{19})", url)
    return datetime.fromtimestamp((int(m.group(1)) >> 22) / 1000, tz=timezone.utc) if m else None


def looks_us(text: str) -> bool | None:
    return fetch_jobs.looks_us(text)


SITE_WORDS = (r"Workable Jobs|Jobs by Workable|Application|Jobs|Careers?|Rippling|SmartRecruiters|Myworkdayjobs\.com|"
              r"Workday|Greenhouse|Lever|Ashby|LinkedIn|iCIMS|Job Details|Apply")


def company_from_url(url: str) -> str:
    """The company's name hidden in a job link: acme.wd5.myworkdayjobs.com, careers-acme.icims.com, /acme/ ..."""
    host, path = urlparse(url).netloc.lower(), urlparse(url).path
    m = re.match(r"([\w-]+)\.wd\d+\.myworkdayjobs\.com", host) or re.match(r"(?:careers?-)?([\w-]+?)(?:-careers?)?\.icims\.com", host)
    if not m and host in ("ats.rippling.com", "jobs.lever.co", "jobs.ashbyhq.com", "apply.workable.com",
                          "job-boards.greenhouse.io", "boards.greenhouse.io", "jobs.smartrecruiters.com"):
        m = re.match(r"/([\w.-]+)", path)
    if not m:
        parts = [x for x in host.split(".") if x not in ("www", "careers", "jobs", "career", "apply", "com", "org",
                                                          "net", "io", "co", "us", "ai")]
        return parts[0].title() if parts else ""
    return re.sub(r"[-_]+", " ", m.group(1)).replace(" 1", "").title()


def location_from_url(url: str) -> str:
    """Workday links often carry the place: /job/Minneapolis-MN/Title_ID -> 'Minneapolis MN'."""
    m = re.search(r"/job/([^/]+)/[^/]+_[\w-]+", url)
    return re.sub(r"-+", " ", unquote(m.group(1))) if m else ""


def parse_result(title: str, url: str) -> tuple[str, str, str]:
    """A search result's title -> (job title, company, location). Titles come in many shapes:
    'AI Engineer in New York, New York | Careers at Major League Soccer/Soccer'
    'Data Engineer - Careers at Hyderabad - Seismic', 'Data Scientist @ Zable - Jobs', 'Analytics Engineer - Careers'"""
    t = re.sub(r"^(Job Application for|Apply for|Apply now:?)\s+", "", title.strip(), flags=re.I)
    company, location = "", ""
    m = re.match(r"(.+?)\s*(?:\bin\s+(.*?))?\s*[|\-–]\s*Careers? at\s+(.+)$", t, re.I)
    if m:
        t, location, rest = m.group(1), m.group(2) or "", m.group(3)
        if " - " in rest:
            place, company = rest.rsplit(" - ", 1)
            location = location or place
        else:
            company = rest
    else:
        for _ in range(3):                                       # strip " - Jobs", " | SmartRecruiters"...
            t = re.sub(rf"\s*[|\-–@]\s*({SITE_WORDS})(\s*[|\-–]\s*({SITE_WORDS}))*\s*$", "", t, flags=re.I)
        m = re.match(r"(.+?)\s+@\s+(.+)$", t) or re.match(r"(.+?)\s+at\s+([^,]{2,40})$", t)
        if m:
            t, company = m.group(1), m.group(2)
    m = re.match(r"(.+?)\s+in\s+([A-Z][\w .,]+)$", t)                 # "Data Engineer II in Sofia"
    if m:
        t, location = m.group(1), location or m.group(2)
    return t.strip(" -|"), (company or company_from_url(url)).strip(), (location or location_from_url(url)).strip(" ,")


def job(source, title, company, location, url, posted_at="", day_only=False, snippet="") -> dict:
    title = re.sub(r"\s+Job Details\b.*$", "", title).strip()
    return {"kind": "job", "source": source, "title": title, "company": company, "location": location,
            "url": url, "posted_at": posted_at, "day_only": day_only, "snippet": snippet[:240]}


def post(source, url, title, snippet, posted_at) -> dict:
    author = re.search(r"linkedin\.com/posts/([^_/]+)", url)
    return {"kind": "post", "source": source, "title": title, "company": "", "url": url.split("?")[0],
            "author": re.sub(r"(-[a-z0-9]*\d[a-z0-9]*)+$", "", author.group(1)).replace("-", " ").title() if author else "", "posted_at": posted_at,
            "snippet": snippet[:300], "location": ""}


# %% Cell 4: source 1, your Google Alerts emails
def from_google_alerts(state: dict) -> list[dict]:
    address, password = os.environ.get("GMAIL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    if not address or not password:
        print("  No Gmail login here, skipping Google Alerts.")
        return []
    since_time = state["last_alert_email"] or (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    since_day = (datetime.fromisoformat(since_time) - timedelta(days=1)).strftime("%Y/%m/%d")
    box = imaplib.IMAP4_SSL("imap.gmail.com")
    box.login(address, password.replace(" ", ""))
    box.select('"[Gmail]/All Mail"', readonly=True)               # read-only: nothing is marked or moved
    _, ids = box.search(None, "X-GM-RAW", f'"from:googlealerts-noreply@google.com after:{since_day}"')
    items, newest = [], since_time
    for i in ids[0].split():
        _, data = box.fetch(i, "(RFC822)")
        msg = email.message_from_bytes(data[0][1])
        sent = parsedate_to_datetime(msg["Date"]).astimezone(timezone.utc).isoformat()
        if sent <= since_time:
            continue                                                 # already handled last time
        newest = max(newest, sent)
        body = next((p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace")
                     for p in msg.walk() if p.get_content_type() == "text/plain"), "")
        for block in re.split(r"\n\s*\n", body):                     # one result per block: title, snippet, link
            link = re.search(r"<(https://www\.google\.com/url\?[^>]+)>", block)
            if not link:
                continue
            q = parse_qs(urlparse(link.group(1).replace("\n", "")).query)
            url = unquote(q["url"][0]) if "url" in q else link.group(1)
            head = block[:link.start()].strip().splitlines()
            title, snippet = (head[0] if head else ""), " ".join(head[1:])
            if "linkedin.com/" in url:
                t = linkedin_post_time(url)
                if t:
                    items.append(post("Google Alerts", url, title, snippet, t.isoformat(timespec="seconds")))
            else:
                role, company, place = parse_result(title, url)
                items.append(job("Google Alerts", role, company, place, url, snippet=snippet))
    box.logout()
    state["last_alert_email"] = newest
    return items


# %% Cell 5: source 2, free GitHub job lists
def from_github_lists() -> list[dict]:
    items = []
    today = datetime.now(LOCAL_TIME).date()
    for name, url in LISTS.items():
        try:
            text = requests.get(url, timeout=60).text
        except requests.RequestException as e:
            print(f"  {name}: failed ({str(e)[:60]})")
            continue
        last_company, before = "", len(items)
        if name == "SimplifyJobs":                                    # HTML table: company, role, location, apply, age
            for co, role, loc, app, age in re.findall(
                    r"<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>",
                    text, re.S):
                company = re.sub(r"<[^>]+>|🔥", "", co).strip()
                company = last_company if company == "↳" else company
                last_company = company
                days = re.match(r"(\d+)d", re.sub(r"<[^>]+>", "", age).strip())
                link = re.search(r'href="([^"]+)"', app)
                if not days or int(days.group(1)) > LIST_MAX_DAYS or not link:
                    continue
                posted = datetime.combine(today - timedelta(days=int(days.group(1))), datetime.min.time(),
                                          LOCAL_TIME).replace(hour=12)
                items.append(job(name, re.sub(r"<[^>]+>", " ", role).strip(), company,
                                 re.sub(r"<br\s*/?>", " / ", loc).strip(), html.unescape(link.group(1)),
                                 posted.astimezone(timezone.utc).isoformat(), day_only=True))
        else:                                                         # Markdown table: company, title, location, model, date
            for line in text.splitlines():
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cells) < 5 or not cells[1].startswith("**["):
                    continue
                company = re.sub(r"\*\*\[?([^\]*]+)\]?.*", r"\1", cells[0]).strip() if cells[0] != "↳" else last_company
                last_company = company
                m = re.match(r"\*\*\[(.+?)\]\((.+?)\)\*\*", cells[1])
                try:
                    day = datetime.strptime(f"{cells[-1]} {today.year}", "%b %d %Y").date()
                except ValueError:
                    continue
                if day > today:
                    day = day.replace(year=today.year - 1)                # "Dec 31" seen in January
                if not m or (today - day).days > LIST_MAX_DAYS:
                    continue
                posted = datetime.combine(day, datetime.min.time(), LOCAL_TIME).replace(hour=12)
                items.append(job(name, m.group(1), company, cells[2], m.group(2),
                                 posted.astimezone(timezone.utc).isoformat(), day_only=True))
        print(f"  {name}: {len(items) - before} rows from today or yesterday")
    return items


# %% Cell 6: source 3, Tavily search (free plan), every ~3 hours
def from_tavily(state: dict) -> list[dict]:
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        print("  No TAVILY_API_KEY here, skipping Tavily.")
        return []
    now = datetime.now(timezone.utc)
    if state["last_tavily"] and datetime.fromisoformat(state["last_tavily"]) > now - timedelta(minutes=TAVILY_EVERY_MINUTES):
        return []
    items, start = [], state.get("tavily_next", 0)
    for n in range(TAVILY_PER_RUN):
        query, site = TAVILY_SEARCHES[(start + n) % len(TAVILY_SEARCHES)]
        try:
            r = requests.post("https://api.tavily.com/search", timeout=40, headers={"Authorization": f"Bearer {key}"},
                              json={"query": query, "include_domains": [site], "time_range": "day", "max_results": 20,
                                    "search_depth": "basic", "include_published_date": True,
                                    "country": "united states"})
            r.raise_for_status()
            results = r.json().get("results", [])
        except requests.RequestException as e:
            print(f"  Tavily '{query}': failed ({str(e)[:60]})")
            continue
        for res in results:
            url, title, snippet = res.get("url", ""), res.get("title", ""), res.get("content", "")
            if site == "linkedin.com":
                t = linkedin_post_time(url)
                if t:
                    items.append(post("Tavily search", url, title, snippet, t.isoformat(timespec="seconds")))
            else:
                role, company, place = parse_result(title, url)
                items.append(job("Tavily search", role, company, place, url, snippet=snippet))
        print(f"  Tavily '{query}' on {site}: {len(results)} results")
    state["last_tavily"] = now.isoformat(timespec="seconds")
    state["tavily_next"] = (start + TAVILY_PER_RUN) % len(TAVILY_SEARCHES)
    return items


# %% Cell 7: keep only what's worth your time
def watched_names() -> set:
    """Company names the main agent already watches (to skip list rows it will catch itself, faster)."""
    names = set()
    for name in ("boards.csv", "career_sites.csv", "discovered_boards.csv", "crawl_boards.csv"):
        path = DATA_DIR / name
        if path.exists():
            with path.open() as f:
                for r in csv.DictReader(f):
                    for n in (r.get("name_on_board"), r.get("company")):
                        if n:
                            names.add(re.sub(r"[^a-z0-9]", "", n.lower()))
    return names


def keep(item: dict, boards: set, names: set, tried: dict, now: datetime) -> str:
    """'' = keep it, otherwise the reason it's dropped."""
    text = f"{item['title']} {item['snippet']} {item['url']}"
    if RECRUITERS.search(f"{item['company']} {item['url']} {item.get('author', '')}"):
        return "recruiter"
    if item["kind"] == "post":
        posted = datetime.fromisoformat(item["posted_at"])
        if posted < now - timedelta(hours=POST_MAX_HOURS):
            return "old post"
        if not fetch_jobs.ROLE_WORDS.search(text) or not HIRING_WORDS.search(text):
            return "not a hiring post for your roles"
        if looks_us(f"{item['title']} {item['snippet']}") is False:
            return "not US"
        return ""
    if not fetch_jobs.right_role(item["title"]):
        return "not your role"
    if re.search(r"ts/sci|top secret|\bsecret\b|clearance|polygraph|u\.?s\.? citizen", item["title"], re.I):
        return "needs clearance or citizenship"
    us = looks_us(f"{item['title']} {item['location']} {item['snippet']} {location_from_url(item['url'])}")
    if us is False or (us is None and not item["source"].startswith(("SimplifyJobs", "Jobright"))):
        return "not US (or doesn't say)"                       # search results must show a US place
    site = career_sites.site_from_link(item["url"], item["company"])
    if site:
        key = f"{site['ats']}|{site['slug'].lower()}"
        if key in boards:
            return "the agent already watches this company"
        if site["ats"] != "workday" and (tried.get(key) or {}).get("status") not in ("blocked", "failed", "gone"):
            return "discovery adds this company (the agent sends its jobs)"
    company = re.sub(r"[^a-z0-9]", "", item["company"].lower())
    if item["source"].startswith("Jobright") and len(company) >= 4 and any(
            n == company or (len(n) >= 4 and (n.startswith(company) or company.startswith(n))) for n in names):
        return "the agent already watches this company"
    return ""


# %% Cell 8: the email
def card(item: dict) -> str:
    e = html.escape
    if item["kind"] == "post":
        who = f"<b>{e(item['author'])}</b> · " if item.get("author") else ""
        return ('<div style="padding:12px 0;border-bottom:1px solid #d0d7de">'
                f'<a href="{e(item["url"])}" style="font-size:15px;font-weight:600;color:#0969da;text-decoration:none">'
                f'{e(item["title"] or "LinkedIn post")}</a><br>'
                f'<span style="font-size:13px;color:#57606a">{who}{ago(item["posted_at"])} · via {e(item["source"])}</span>'
                f'<div style="font-size:13px;margin-top:4px">{e(item["snippet"])}</div></div>')
    where = item["location"] or "location not listed"
    when = ago(item["posted_at"], item["day_only"]) if item["posted_at"] else "seen in the last hour"
    return ('<div style="padding:12px 0;border-bottom:1px solid #d0d7de">'
            f'<a href="{e(item["url"])}" style="font-size:16px;font-weight:600;color:#0969da;text-decoration:none">'
            f'{e(item["title"])}</a><br>'
            f'<span style="font-size:14px"><b>{e(item["company"] or "company not shown")}</b> · {e(where)}</span><br>'
            f'<span style="font-size:13px;color:#57606a">{chips(item)} · {when} · via {e(item["source"])}</span></div>')


def build_email(items: list[dict], overnight: bool) -> tuple[str, str, str]:
    jobs = [i for i in items if i["kind"] == "job"]
    posts = [i for i in items if i["kind"] == "post"]
    groups = sorted({fetch_jobs.role_group(i["title"]) for i in jobs},
                    key=lambda g: -sum(1 for i in jobs if fetch_jobs.role_group(i["title"]) == g))
    jobs = [i for g in groups for i in jobs if fetch_jobs.role_group(i["title"]) == g]   # biggest family first
    now_local = datetime.now(LOCAL_TIME).strftime("%-I:%M %p")
    counts = ", ".join(filter(None, [f"{len(jobs)} job{'s' * (len(jobs) != 1)}" if jobs else "",
                                     f"{len(posts)} LinkedIn post{'s' * (len(posts) != 1)}" if posts else ""]))
    top = jobs[0] if jobs else posts[0]
    headline = f"{top['title']} at {top['company']}" if top["kind"] == "job" and top["company"] else top["title"][:60]
    subject = f"🔎 Claude job alerts: {counts}: {headline}{f' +{len(items) - 1} more' if len(items) > 1 else ''} ({now_local})"
    if overnight:
        subject = "Overnight " + subject
    body = ['<meta charset="utf-8"><div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;max-width:680px">',
            f'<p style="font-size:14px;color:#57606a">Found at {now_local} (Central): things your main agent can\'t '
            'see directly. US only, your roles, no recruiters, no repeats.'
            + (f'<br><b>{len(jobs)} jobs:</b> {html.escape(summary(jobs))}' if jobs else '') + '</p>']
    for group in groups:
        in_group = [i for i in jobs if fetch_jobs.role_group(i["title"]) == group]
        body.append(f'<h3 style="margin:20px 0 0;font-size:15px">{html.escape(group)} ({len(in_group)})</h3>')
        body += [card(i) for i in in_group]
    if posts:
        body.append('<h3 style="margin:24px 0 0">LinkedIn hiring posts (last 24 hours)</h3>')
        body += [card(i) for i in posts]
    body.append('<p style="margin-top:24px;font-size:12px;color:#8c959f">Sent by Claude job alerts (claude_alerts.py). '
                'Sources: your Google Alerts, SimplifyJobs and Jobright lists on GitHub, Tavily search. '
                'Sponsorship isn\'t checked here: open the post to see.</p></div>')
    text = [f"{counts} found at {now_local} (Central)\n"]
    for i in jobs + posts:
        text.append(f"{i['title']} | {i['company'] or i.get('author', '')} | {i['location']} | via {i['source']}\n{i['url']}\n")
    return subject, "".join(body), "\n".join(text)


# %% Cell 9: one run
def run() -> None:
    load_env()
    dry = "--dry" in sys.argv
    now = datetime.now(timezone.utc)
    state = load_state()
    if "--now" not in sys.argv and state["last_run"] and \
            datetime.fromisoformat(state["last_run"]) > now - timedelta(minutes=EVERY_MINUTES):
        print("Claude job alerts ran less than 15 minutes ago, skipping.")
        return
    started = time.time()

    items = []
    for name, collect in (("Google Alerts", lambda: from_google_alerts(state)), ("GitHub lists", from_github_lists),
                          ("Tavily", lambda: from_tavily(state))):
        try:
            found = collect()
            items += found
            print(f"  {name}: {len(found)} results")
        except Exception as e:  # noqa: BLE001
            print(f"  {name}: failed ({str(e)[:80]}), will try next run")

    boards, names = watched(), watched_names()
    discovery = DATA_DIR / "discovery.json"
    tried = json.loads(discovery.read_text()).get("tried", {}) if discovery.exists() else {}
    fresh, reasons = [], {}
    for item in items:
        fp = fingerprint(item)
        if fp in state["sent"] or any(fingerprint(f) == fp for f in fresh):
            reasons["already sent"] = reasons.get("already sent", 0) + 1
            continue
        why = keep(item, boards, names, tried, now)
        if why:
            reasons[why] = reasons.get(why, 0) + 1
            continue
        fresh.append(item)
    print(f"  Kept {len(fresh)} of {len(items)}. Dropped: " + ", ".join(f"{v} {k}" for k, v in reasons.items()))

    pending = json.loads(PENDING_FILE.read_text()) if PENDING_FILE.exists() else []
    to_send = pending + fresh
    to_send.sort(key=lambda i: i.get("posted_at") or now.isoformat(), reverse=True)
    if dry:
        if to_send:
            subject, body, _ = build_email(to_send, overnight=False)
            PREVIEW_FILE.write_text(body)
            print(f"Dry run: nothing sent or saved. Preview in {PREVIEW_FILE}\n  Subject would be: {subject}")
        else:
            print("Dry run: nothing new to send.")
        return

    for item in fresh:
        state["sent"][fingerprint(item)] = now.date().isoformat()
    cutoff = (now - timedelta(days=FORGET_DAYS)).date().isoformat()
    state["sent"] = {k: v for k, v in state["sent"].items() if v >= cutoff}
    state["last_run"] = now.isoformat(timespec="seconds")

    if to_send and is_quiet_time():
        PENDING_FILE.write_text(json.dumps(to_send, indent=1, ensure_ascii=False))
        print(f"Quiet hours: {len(to_send)} saved for the morning.")
    elif to_send:
        subject, body, text = build_email(to_send, overnight=bool(pending))
        send(subject, body, text, sender_name="Claude Job Alerts")
        PENDING_FILE.write_text("[]")
        print(f"Email sent: {subject}")
    STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True))
    print(f"Claude job alerts done in {time.time() - started:.0f}s.")


if __name__ == "__main__":
    run()
