# Audit: proof that every company the agent watches is real, plus a re-test of every board.
#
# What it does, in plain words:
#   1. Reads every job board (data/boards.csv) and every big career site (data/career_sites.csv) right now.
#   2. For each one it records: does it still work, how many jobs are open, how many are your roles in the US,
#      and the newest job with its real link. Click that link: it's the company's own posting.
#   3. Asks each job system for the company's OFFICIAL name (and website, where it gives one), and compares
#      it with the company on our list:
#        same            -> right company
#        shorter name    -> "Robinhood" for "Robinhood Markets": fine if the jobs are in the company's HQ city,
#                           otherwise worth a look ("Cohere" for "Cohere Health" is a different company)
#        DIFFERENT       -> another company with the same short name ("Stanford Sierra Conference Center")
#   4. Saves everything to data/audit.xlsx (opens in Excel or Numbers, every link is clickable).
#
# Run it from the project folder:
#   python audit_boards.py          # just the report, changes nothing
#   python audit_boards.py --fix    # also fixes data/boards.csv:
#                                   #   - removes dead boards, companies' test boards with fake jobs, and
#                                   #     duplicates (two companies on our list matched to the same board)
#                                   #     (kept in data/removed_boards.csv, nothing is lost)
#                                   #   - every board is labeled with its official name, so emails show the
#                                   #     real company
#                                   #   - DIFFERENT boards keep running (their jobs are real) but lose the
#                                   #     UIUC badge, which belonged to the company on our list

# %% Cell 1: imports and settings
import csv
import html
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

import career_sites
import fetch_jobs

DATA_DIR = Path(__file__).parent / "data"
BOARDS_FILE = DATA_DIR / "boards.csv"
COMPANIES_FILE = DATA_DIR / "companies.csv"
AUDIT_FILE = DATA_DIR / "audit.xlsx"
REMOVED_FILE = DATA_DIR / "removed_boards.csv"

# The public page a person sees for each job system (what you click to check it yourself)
BOARD_PAGES = {
    "greenhouse": "https://job-boards.greenhouse.io/{slug}",
    "lever": "https://jobs.lever.co/{slug}",
    "ashby": "https://jobs.ashbyhq.com/{slug}",
    "smartrecruiters": "https://careers.smartrecruiters.com/{slug}",
    "workable": "https://apply.workable.com/{slug}",
    "amazon": "https://www.amazon.jobs/en/search?base_query=data",
    "google": "https://www.google.com/about/careers/applications/jobs/results?q=data",
    "apple": "https://jobs.apple.com/en-us/search?sort=newest&location=united-states-USA",
    "tiktok": "https://lifeattiktok.com/search?keyword=data",
}
# Words that don't tell two companies apart: legal endings and generic words ("Valon Technologies" = "Valon Tech")
COMPANY_WORDS = re.compile(
    r"\b(inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|lp|llp|pbc|opco|n\.?a|"
    r"group|holdings?|technologies|technology|tech|labs?|the|usa|us|na|america|ai|io|hq|app|systems?|"
    r"solutions?|services?|software|global|international|worldwide|enterprises?|consulting|management|"
    r"operations|partners|platforms?|yc|[swf]\d\d|\d+)\b", re.I)


# %% Cell 2: small helpers
def board_page(ats: str, slug: str) -> str:
    if ats in BOARD_PAGES:
        return BOARD_PAGES[ats].format(slug=slug)
    if ats == "oracle":                                  # slug = "host|site number"
        host, number = slug.split("|")
        return f"https://{host}/hcmUI/CandidateExperience/en/sites/{number}/requisitions"
    if ats == "workday":                                 # slug = "host|tenant|site"
        host, _, site = slug.split("|")
        return f"https://{host}/en-US/{site}"
    return f"https://{slug}"                             # jibe, successfactors: slug is the site itself


def simple_name(name: str) -> str:
    """'PALANTIR TECHNOLOGIES INC.' -> 'palantir'"""
    name = re.sub(r"[^\w\s]", " ", (name or "").lower())
    return re.sub(r"\s+", " ", COMPANY_WORDS.sub(" ", name)).strip()


def official_name(board: dict) -> tuple[str, str]:
    """The company name (and website) the job system itself shows for a board.
    Ashby and Lever limit how fast you can ask, so this waits and retries instead of giving up."""
    ats, slug = board["ats"], board["slug"]
    if board.get("name_on_board"):
        return board["name_on_board"], ""        # already came from the job system (when found, or a past audit)
    for wait in (0, 2, 5, 10):
        time.sleep(wait)
        name, website = ask_name(ats, slug)
        if name:
            return name, website
    return "", ""


def ask_name(ats: str, slug: str) -> tuple[str, str]:
    try:
        if ats == "greenhouse":
            return (fetch_jobs.get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}").get("name", ""), "")
        if ats == "smartrecruiters":
            data = fetch_jobs.get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=1")
            return (((data.get("content") or [{}])[0].get("company") or {}).get("name", ""), "")
        if ats == "ashby":
            r = fetch_jobs.http().post(
                "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiOrganizationFromHostedJobsPageName", timeout=30,
                json={"operationName": "ApiOrganizationFromHostedJobsPageName",
                      "variables": {"organizationHostedJobsPageName": slug, "searchContext": "JobBoard"},
                      "query": "query ApiOrganizationFromHostedJobsPageName($organizationHostedJobsPageName: String!, "
                               "$searchContext: OrganizationSearchContext) { organization: "
                               "organizationFromHostedJobsPageName(organizationHostedJobsPageName: "
                               "$organizationHostedJobsPageName, searchContext: $searchContext) { name publicWebsite } }"})
            org = ((r.json().get("data") or {}).get("organization") or {})
            return org.get("name", "") or "", org.get("publicWebsite", "") or ""
        if ats == "lever":
            r = fetch_jobs.http().get(f"https://jobs.lever.co/{slug}", timeout=30)
            m = re.search(r"<title>([^<]+)</title>", r.text)
            return (html.unescape(m.group(1)).strip() if m else "", "")
    except Exception:  # noqa: BLE001
        pass
    return "", ""


def verdict(company: str, official: str, hq: str, locations: list[str]) -> str:
    """Is the board's official name the same company as the one on our list?"""
    if re.search(r"sandbox|\btest(ing)?\b|partner account|do not use|\bdemo\b|staging", official or "", re.I):
        return "TEST BOARD"             # a company's practice board with fake jobs ("LinkedIn Partner Sandbox")
    if not official or re.search(r"not found|404|^[0-9a-f-]{30,}$", official, re.I):
        return "no name given"
    ours, theirs = simple_name(company).split(), simple_name(official).split()
    if not ours or not theirs:
        return "no name given"
    if ours == theirs or "".join(ours) == "".join(theirs):
        return "same"
    only_ours = [w for w in ours if w not in theirs]
    only_theirs = [w for w in theirs if w not in ours]
    a, b = "".join(ours), "".join(theirs)
    first_matches = ours[0] == theirs[0] or a.startswith(theirs[0]) or b.startswith(ours[0])
    if a.startswith(b) or b.startswith(a) or (first_matches and (not only_ours or not only_theirs)):
        # one name is a shorter form of the other: "Robinhood" / "Robinhood Markets", "Cohere" / "Cohere Health"
        city = hq.split(",")[0].strip().lower()
        if city and any(city in (loc or "").lower() for loc in locations):
            return "shorter name, jobs in HQ city"
        return "shorter name: check"
    return "DIFFERENT"                  # "Horizon Media" / "Horizon Robotics", "Runway" / "cfo.ai"


def load_hq() -> dict:
    with COMPANIES_FILE.open() as f:
        return {r["company"]: r.get("hq", "") for r in csv.DictReader(f)}


# %% Cell 3: test one board
def test_board(board: dict) -> dict:
    """Read one board now. Retries once before calling it dead."""
    row = {**board, "status": "", "open_jobs": 0, "us_jobs": 0, "your_jobs": 0, "locations": [],
           "newest": "", "sample_title": "", "sample_url": "", "error": "", "official": "", "website": ""}
    for attempt in range(2):
        try:
            jobs = fetch_jobs.fetch_board(board)
            row["status"] = "ok"
            row["error"] = ""
            break
        except PermissionError as e:                     # Workday security check
            row["status"], row["error"] = "blocked", str(e)
            return row
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            row["status"] = "DEAD (404)" if code in (404, 410) else f"error {code}" if code else "busy: try later"
            row["error"] = str(e)[:120]
        except Exception as e:  # noqa: BLE001
            row["status"], row["error"] = "error", str(e)[:120]
        if attempt == 0:
            time.sleep(3)
    else:
        return row

    row["locations"] = [j["location"] for j in jobs]
    us = [j for j in jobs if fetch_jobs.in_us(j)]
    yours = [j for j in us if fetch_jobs.right_role(j["title"])]
    row["open_jobs"], row["us_jobs"], row["your_jobs"] = len(jobs), len(us), len(yours)
    dated = sorted((j for j in jobs if j["posted_at"]), key=lambda j: j["posted_at"], reverse=True)
    row["newest"] = dated[0]["posted_at"][:10] if dated else ""
    pick = (sorted(yours, key=lambda j: j["posted_at"] or "", reverse=True) or dated or jobs or [None])[0]
    if pick:
        row["sample_title"], row["sample_url"] = pick["title"], pick["url"]
    if row["status"] == "ok" and not jobs:
        row["status"] = "ok, 0 jobs"
    return row


# %% Cell 4: the spreadsheet
COLUMNS = [  # (header, key, width)
    ("Check?", "flag", 26), ("Status", "status", 12), ("Company (our list)", "company", 30),
    ("Official name (from the job system)", "official", 30), ("Name check", "name_check", 24),
    ("Company website (Ashby only)", "website", 26),
    ("Guess", "guess", 8), ("Found from", "source", 16), ("Job system", "ats", 15),
    ("Board page (click)", "page", 45), ("Open jobs", "open_jobs", 9), ("US jobs", "us_jobs", 8),
    ("Your roles, US", "your_jobs", 10), ("Newest post", "newest", 11),
    ("Sample job (click: the company's real posting)", "sample_title", 50),
    ("H-1B data/AI filings", "h1b_data_ai_filings", 10), ("UIUC hires", "uiuc_hires", 9),
    ("Error", "error", 40)]
RED = PatternFill("solid", fgColor="F8D7DA")
YELLOW = PatternFill("solid", fgColor="FFF3CD")


def flag(row: dict) -> str:
    if row["status"].startswith("DEAD"):
        return "gone: will be removed"
    if row["name_check"] == "TEST BOARD":
        return "test board: will be removed"
    if row["status"] in ("blocked", "busy: try later") or row["status"].startswith("error"):
        return "could not read"
    if row["name_check"] == "DIFFERENT":
        return "other company: relabel"
    if row["name_check"] == "shorter name: check":
        return "maybe other company"
    if row["status"] == "ok, 0 jobs":
        return "0 jobs now"
    return ""


def add_sheet(wb: Workbook, title: str, rows: list[dict]) -> None:
    ws = wb.create_sheet(title)
    ws.append([c[0] for c in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append([r.get(key, "") for _, key, _ in COLUMNS])
        n = ws.max_row
        page_cell = ws.cell(n, [c[1] for c in COLUMNS].index("page") + 1)
        page_cell.hyperlink, page_cell.font = r["page"], Font(color="0563C1", underline="single")
        if r["sample_url"]:
            job_cell = ws.cell(n, [c[1] for c in COLUMNS].index("sample_title") + 1)
            job_cell.hyperlink, job_cell.font = r["sample_url"], Font(color="0563C1", underline="single")
        fill = RED if r["flag"].startswith(("gone", "test", "could not", "other")) else YELLOW if r["flag"] else None
        if fill:
            ws.cell(n, 1).fill = fill
    for i, (_, _, width) in enumerate(COLUMNS, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = ws.dimensions


def save_report(rows: list[dict], started: float) -> None:
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    by_status = Counter(r["status"] for r in rows)
    lines = [
        ["Audit run", datetime.now(timezone.utc).astimezone().strftime("%b %d %Y, %I:%M %p")],
        ["Boards and career sites tested", len(rows)],
        ["Took (seconds)", round(time.time() - started)],
        [],
        ["Status", "Count"], *[[k, v] for k, v in by_status.most_common()],
        [],
        ["Open jobs right now", sum(r["open_jobs"] for r in rows)],
        ["Your roles in the US right now", sum(r["your_jobs"] for r in rows)],
        [],
        ["How to check", ""],
        ["1", "Open the 'Check these' tab. Click 'Board page': it should be that company's real job page."],
        ["2", "Click the sample job: it opens the company's own posting. Nothing here is typed by hand or made up."],
        ["3", "Red = gone, a test board with fake jobs, unreadable, or a different company with the same short name."],
        ["4", "Yellow = maybe a different company (shorter name, jobs not in the HQ city), or 0 jobs right now."],
        ["5", "Disagree with a row? Tell Claude the company and the job system."],
        [],
        ["Name check", "Count"], *[[k, v] for k, v in Counter(r["name_check"] for r in rows).most_common()],
    ]
    for line in lines:
        summary.append(line)
    summary.column_dimensions["A"].width, summary.column_dimensions["B"].width = 34, 90
    add_sheet(wb, "Check these", [r for r in rows if r["flag"] and r["flag"] != "0 jobs now"])
    add_sheet(wb, "All", rows)
    wb.save(AUDIT_FILE)


# %% Cell 5: fix boards.csv (only with --fix)
def fix(rows: list[dict]) -> None:
    by_board = {(r["ats"], r["slug"], r["company"]): r for r in rows if r["kind"] == "board"}
    with BOARDS_FILE.open() as f:
        reader = csv.DictReader(f)
        fields, boards = reader.fieldnames, list(reader)
    position = {id(b): i for i, b in enumerate(boards)}    # to write the file back in its original order
    keep, gone, relabeled, kept_boards = [], [], 0, set()
    best = ["same", "shorter name, jobs in HQ city", "no name given", "shorter name: check", "DIFFERENT"]
    check = lambda b: (by_board.get((b["ats"], b["slug"], b["company"])) or {}).get("name_check")  # noqa: E731
    boards.sort(key=lambda b: best.index(check(b)) if check(b) in best else 9)
    for b in boards:
        r = by_board.get((b["ats"], b["slug"], b["company"]))
        if (b["ats"], b["slug"]) in kept_boards:            # two companies on our list matched the same board:
            gone.append({**b, "removed_why": "duplicate"})  # keep the better match, read it once
            continue
        if r and (r["status"].startswith("DEAD") or r["name_check"] == "TEST BOARD"):
            gone.append({**b, "removed_why": "test board" if r["name_check"] == "TEST BOARD" else "gone (404)"})
            continue
        if r and r["official"]:
            b["name_on_board"] = r["official"]                 # emails show the real company name
        if r and r["name_check"] == "DIFFERENT":               # someone else's board (or a renamed company):
            b["uiuc_hires"] = 0                                 # keep its real jobs, but no UIUC badge that
            relabeled += 1                                      # belonged to the name on our list
        keep.append(b)
        kept_boards.add((b["ats"], b["slug"]))
    if gone:
        new_file = not REMOVED_FILE.exists()
        with REMOVED_FILE.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields + ["removed_why", "removed_on"])
            if new_file:
                w.writeheader()
            for b in gone:
                w.writerow({**b, "removed_on": datetime.now(timezone.utc).date().isoformat()})
    keep.sort(key=lambda b: position[id(b)])
    with BOARDS_FILE.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(keep)
    print(f"Fixed {BOARDS_FILE.name}: removed {len(gone)} dead, test or duplicate boards (saved in {REMOVED_FILE.name}), "
          f"{relabeled} boards belong to a different company (UIUC badge removed), official names filled in.")


# %% Cell 6: run it
def main() -> None:
    started = time.time()
    with BOARDS_FILE.open() as f:
        boards = [{**b, "kind": "board"} for b in csv.DictReader(f)]
    sites = [{**s, "kind": "career site", "source": s.get("source") or "added by hand", "guess": "checked by hand",
              "name_on_board": s.get("company", "")} for s in career_sites.load_sites()]
    everything = sites + boards
    print(f"Testing {len(everything):,} boards and career sites...")
    with ThreadPoolExecutor(max_workers=fetch_jobs.WORKERS) as pool:
        rows = list(pool.map(test_board, everything))
    need_name = [r for r in rows if r["kind"] == "board" and r["status"].startswith("ok")]
    print(f"Asking the job systems for {sum(1 for r in need_name if not r.get('name_on_board')):,} official names...")
    with ThreadPoolExecutor(max_workers=6) as pool:            # slower on purpose: Ashby and Lever limit the pace
        for r, (name, website) in zip(need_name, pool.map(official_name, need_name)):
            r["official"], r["website"] = name, website
    hq = load_hq()
    for r in rows:
        r["page"] = board_page(r["ats"], r["slug"])
        r["name_check"] = ("checked by hand" if r["kind"] == "career site" else
                           verdict(r["company"], r["official"], hq.get(r["company"], ""), r["locations"]))
        r["flag"] = flag(r)
    order = {"gone: will be removed": 0, "test board: will be removed": 0, "could not read": 1, "other company: relabel": 2, "maybe other company": 3}
    rows.sort(key=lambda r: (order.get(r["flag"], 4 if r["flag"] else 5), r["kind"] != "career site",
                             -r["your_jobs"], -int(r.get("h1b_data_ai_filings") or 0)))
    save_report(rows, started)

    print(f"Done in {time.time() - started:.0f}s. Saved {AUDIT_FILE}")
    for status, n in Counter(r["status"] for r in rows).most_common():
        print(f"  {status:14} {n:,}")
    for check, n in Counter(r["name_check"] for r in rows).most_common():
        print(f"  name {check:30} {n:,}")
    print(f"  Worth a look: {sum(1 for r in rows if r['flag'] and r['flag'] != '0 jobs now'):,} rows (tab 'Check these')")
    if "--fix" in sys.argv:
        fix(rows)


if __name__ == "__main__":
    main()
