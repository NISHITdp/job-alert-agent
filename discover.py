# File: discover.py — finds companies the agent doesn't watch yet, from real job links.
#
# What it does, in plain words:
#   1. Collects job links from two places, once an hour:
#        - the SimplifyJobs New Grad list on GitHub (thousands of US new-grad jobs, each with a direct apply link)
#        - your Google Alerts emails in Gmail (read-only, same app password as the email step)
#   2. Keeps only links to job systems the agent can read: Greenhouse, Lever, Ashby, SmartRecruiters,
#      Workable, Workday and Oracle.
#   3. For each company we don't watch yet, reads its job board once as a test:
#        works and has US jobs    -> added to data/discovered_boards.csv (fetch_jobs.py reads it every run)
#        Workday security check   -> skipped (we don't get around those), tried again in 30 days
#        recruiter / job copier   -> skipped for good
#        no US jobs / gone        -> tried again later
#   4. Remembers every answer in data/discovery.json, so the same link is never tested twice in a row.
#
# A newly added company only sends you jobs posted in the last 24 hours, then every new job after that.
#
# Run it from the project folder:
#   python discover.py               # does nothing if it already ran in the last hour
#   python discover.py --now         # run anyway
#   python discover.py --now --dry   # test on your Mac: shows what it would add, saves nothing
#                                    # (the cloud owns discovery.json and discovered_boards.csv)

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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests

import audit_boards
import career_sites
import fetch_jobs
from send_email import load_env

DATA_DIR = Path(__file__).parent / "data"
STATE_FILE = DATA_DIR / "discovery.json"
DISCOVERED_FILE = career_sites.DISCOVERED_FILE
SIMPLIFY_LIST = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/README.md"

EVERY_MINUTES = 55            # run about once an hour (the workflow calls this every 5 minutes)
MAX_TESTS_PER_RUN = 40        # new companies tested per run, so a run stays short
ALERT_DAYS = 2                # Google Alerts from the last 2 days
RETRY_DAYS = {"blocked": 30, "gone": 30, "no US jobs": 14, "failed": 1}   # "added" and "recruiter": never again

# Recruiters, staffing firms and sites that copy other companies' jobs (their jobs aren't the company's own)
RECRUITERS = re.compile(
    r"weekday|jobgether|clera|true-?talent|oneclick|raydar|bask-?health|qode|pavago|\bbeon\b|squadio|crossover|"
    r"toptal|andela|dice\b|hired\b|staffing|recruit(ers?\b|ment|ing (agency|firm|partners))|"
    r"talent (solutions|partners)|job ?board|"
    r"career ?site|hiring (platform|network)|jobs? (network|portal)", re.I)


# %% Cell 2: memory of what we already tested
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"last_run": "", "tried": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True))


def watched() -> set:
    """Every board the agent already reads, plus ones we removed on purpose (dead, test boards)."""
    keys = set()
    for name in ("boards.csv", "career_sites.csv", "discovered_boards.csv", "crawl_boards.csv", "removed_boards.csv"):
        path = DATA_DIR / name
        if path.exists():
            with path.open() as f:
                keys |= {f"{r['ats']}|{r['slug'].lower()}" for r in csv.DictReader(f)}
    return keys


def due(entry: dict | None, now: datetime) -> bool:
    """Should we test this link (again)?"""
    if not entry:
        return True
    days = RETRY_DAYS.get(entry["status"])
    if days is None:
        return False
    return datetime.fromisoformat(entry["tried_on"]) < now - timedelta(days=days)


# %% Cell 3: job links from the SimplifyJobs New Grad list
def links_from_simplify() -> list[tuple[str, str, str]]:
    """-> [(link, company, source)]"""
    r = requests.get(SIMPLIFY_LIST, timeout=60)
    r.raise_for_status()
    out, last_company = [], ""
    for co, app in re.findall(r"<tr>\s*<td>(.*?)</td>\s*<td>.*?</td>\s*<td>.*?</td>\s*<td>(.*?)</td>", r.text, re.S):
        company = re.sub(r"<[^>]+>|🔥", "", co).strip()
        if company == "↳":                                       # "same company as the row above"
            company = last_company
        last_company = company
        m = re.search(r'href="([^"]+)"', app)
        if m and "simplify.jobs" not in m.group(1):
            out.append((html.unescape(m.group(1)), company, "SimplifyJobs list"))
    return out


# %% Cell 4: job links from your Google Alerts emails
def links_from_alerts() -> list[tuple[str, str, str]]:
    address, password = os.environ.get("GMAIL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    if not address or not password:
        print("  No Gmail login here, skipping Google Alerts.")
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=ALERT_DAYS)).strftime("%Y/%m/%d")
    box = imaplib.IMAP4_SSL("imap.gmail.com")
    box.login(address, password.replace(" ", ""))
    box.select('"[Gmail]/All Mail"', readonly=True)               # read-only: nothing is marked or moved
    _, ids = box.search(None, "X-GM-RAW", f'"from:googlealerts-noreply@google.com after:{since}"')
    out = []
    for i in ids[0].split():
        _, data = box.fetch(i, "(RFC822)")
        msg = email.message_from_bytes(data[0][1])
        for part in msg.walk():
            if part.get_content_type() not in ("text/plain", "text/html"):
                continue
            body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
            for link in re.findall(r"https?://[^\s\"'<>]+", html.unescape(body)):
                q = parse_qs(urlparse(link).query)
                if "google.com/url" in link and "url" in q:      # Google wraps every link: unwrap it
                    link = unquote(q["url"][0])
                out.append((link, "", "Google Alerts"))
    box.logout()
    return out


# %% Cell 5: test one new company
def company_name(site: dict, jobs: list[dict], fallback: str) -> str:
    if site["ats"] in ("greenhouse", "smartrecruiters", "ashby", "lever"):
        name, _ = audit_boards.ask_name(site["ats"], site["slug"])
        if name:
            return name
    if jobs and jobs[0].get("company") and site["ats"] in ("workable", "greenhouse", "smartrecruiters"):
        return jobs[0]["company"]
    if fallback:
        return fallback
    return site["slug"].split("|")[1 if site["ats"] == "workday" else 0].replace("-", " ").title()


def test(item: tuple[dict, str]) -> dict:
    site, source = item
    result = {"company": site["company"], "source": source, "status": "",
              "tried_on": datetime.now(timezone.utc).isoformat(timespec="seconds"), "jobs": 0, "your_jobs": 0}
    if RECRUITERS.search(site["slug"]) or RECRUITERS.search(site["company"] or ""):
        result["status"] = "recruiter"
        return result
    try:
        jobs = fetch_jobs.fetch_board(site)
    except PermissionError:
        result["status"] = "blocked"
        return result
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        result["status"] = "gone" if code in (404, 410) else "failed"
        return result
    except Exception:  # noqa: BLE001
        result["status"] = "failed"
        return result
    name = company_name(site, jobs, site["company"])
    result["company"] = name
    if RECRUITERS.search(name) or re.search(r"sandbox|\btest(ing)?\b|do not use", name, re.I):
        result["status"] = "recruiter"
        return result
    us = [j for j in jobs if fetch_jobs.in_us(j)]
    result["jobs"], result["your_jobs"] = len(jobs), sum(1 for j in us if fetch_jobs.right_role(j["title"]))
    result["status"] = "added" if us else "no US jobs"
    return result


# %% Cell 6: one run
def run() -> None:
    load_env()                                                   # Gmail login from .env on your Mac
    dry = "--dry" in sys.argv
    now = datetime.now(timezone.utc)
    state = load_state()
    if "--now" not in sys.argv and state["last_run"] and \
            datetime.fromisoformat(state["last_run"]) > now - timedelta(minutes=EVERY_MINUTES):
        print("Discovery ran less than an hour ago, skipping.")
        return
    started = time.time()

    links = []
    for name, reader in (("SimplifyJobs list", links_from_simplify), ("Google Alerts", links_from_alerts)):
        try:
            found = reader()
            links += found
            print(f"  {name}: {len(found):,} links")
        except Exception as e:  # noqa: BLE001
            print(f"  {name}: failed ({str(e)[:80]}), will try next hour")

    # Links -> job boards we can read, skipping ones we already watch or tested recently
    known, candidates = watched(), {}
    for link, company, source in links:
        site = career_sites.site_from_link(link, company)
        if not site:
            continue
        key = f"{site['ats']}|{site['slug'].lower()}"
        if key in known or key in candidates or not due(state["tried"].get(key), now):
            continue
        candidates[key] = (site, source)
    todo = sorted(candidates.items(), key=lambda kv: kv[1][0]["ats"] == "workday")[:MAX_TESTS_PER_RUN]
    print(f"  {len(candidates)} companies we don't watch yet, testing {len(todo)} now")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(test, [item for _, item in todo]))

    added = []
    for (key, (site, _)), res in zip(todo, results):
        state["tried"][key] = {k: res[k] for k in ("company", "source", "status", "tried_on")}
        if res["status"] == "added":
            added.append({"company": res["company"], "ats": site["ats"], "slug": site["slug"], "uiuc_hires": 0,
                          "source": res["source"], "added_on": now.date().isoformat()})
    if added and not dry:
        new_file = not DISCOVERED_FILE.exists()
        with DISCOVERED_FILE.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["company", "ats", "slug", "uiuc_hires", "source", "added_on"])
            if new_file:
                w.writeheader()
            w.writerows(added)
    state["last_run"] = now.isoformat(timespec="seconds")
    if not dry:
        save_state(state)

    counts = {}
    for res in results:
        counts[res["status"]] = counts.get(res["status"], 0) + 1
    print(f"Discovery done in {time.time() - started:.0f}s{' (dry run, nothing saved)' if dry else ''}: "
          + ", ".join(f"{v} {k}" for k, v in counts.items()))
    for row, res in zip(added, [r for r in results if r["status"] == "added"]):
        print(f"  + {row['company']} ({row['ats']}): {res['your_jobs']} of your roles open, from {row['source']}")


if __name__ == "__main__":
    run()
