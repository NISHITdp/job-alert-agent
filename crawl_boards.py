# File: crawl_boards.py — find EVERY company on Greenhouse, Lever, Ashby and Workable, sponsor or not.
#
# What it does, in plain words:
#   Our company list started from H-1B visa data, so companies that never sponsored were missing.
#   Common Crawl is a free public archive of the web: it keeps a list of every page it has visited.
#   This script asks that archive for every jobs page it has seen on Greenhouse, Lever, Ashby and Workable,
#   which gives us the short name of every company that uses them (thousands, any company, any size).
#   Then, for each company the agent doesn't watch yet, it reads its job board once, slowly, and keeps it if
#   it has at least one of your roles open in the US right now (the rest are checked again next month). Kept companies go in data/crawl_boards.csv, which the agent reads
#   every 5 minutes like all the others. A new company only sends you jobs from its last 24 hours, so no flood.
#
#   Run it on your Mac (my cloud workspace can't reach Common Crawl). It is slow on purpose and can be stopped
#   and started again: everything it already did is remembered.
#     python crawl_boards.py              # full run (first time: about 20 to 30 minutes)
#     python crawl_boards.py --max 300    # test at most 300 new companies this time
#   Run it again once a month: Common Crawl publishes a new archive about every month, and each run also
#   tests the next 400 Workable companies (Workable only allows slow checking).
#
#   Files: data/raw/commoncrawl/ (archive pages, kept on your Mac only), data/crawl_checked.json.gz (every
#   company tested and the answer), data/crawl_boards.csv (companies added).

# %% Cell 1: imports and settings
import csv
import gzip
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import requests

import audit_boards
import career_sites
import fetch_jobs
from discover import RECRUITERS, watched

DATA_DIR = Path(__file__).parent / "data"
CACHE_DIR = DATA_DIR / "raw" / "commoncrawl"
CHECKED_FILE = DATA_DIR / "crawl_checked.json.gz"
CRAWL_FILE = career_sites.CRAWL_FILE

CRAWLS = 3                    # the 3 most recent monthly archives (more = more companies, slower)
PATTERNS = {                  # job system -> the web addresses its job pages live at
    "greenhouse": ["job-boards.greenhouse.io/*", "boards.greenhouse.io/*"],
    "lever": ["jobs.lever.co/*"],
    "ashby": ["jobs.ashbyhq.com/*"],
    "workable": ["apply.workable.com/*"],
}
WORKERS = {"greenhouse": 8, "lever": 6, "ashby": 6, "workable": 1}   # Workable limits requests hard
RETRY_DAYS = {"none of your roles now": 30, "gone": 90, "recruiter": 3650, "failed": 0}
WORKABLE_PER_RUN = 400        # Workable allows ~1 request every 2 seconds, so it is done a few hundred per run
HEADERS = {"User-Agent": "job-alert-agent (personal job search; github.com/NISHITdp/job-alert-agent)"}


# %% Cell 2: read Common Crawl's index files directly from its download server (fast and reliable)
# The index is a sorted list of every web address in the archive, cut into blocks. A small "table of contents"
# file (cluster.idx, about 100 MB) says where each block starts. Because it's sorted, we jump straight to the
# few blocks that hold our job sites (like looking up a word in a dictionary) instead of downloading it all.
DATA = "https://data.commoncrawl.org/cc-index/collections"
SURT = {   # web address -> how the index writes it (reversed, like a dictionary key)
    "job-boards.greenhouse.io": "io,greenhouse,job-boards)/", "boards.greenhouse.io": "io,greenhouse,boards)/",
    "jobs.lever.co": "co,lever,jobs)/", "jobs.ashbyhq.com": "com,ashbyhq,jobs)/",
    "apply.workable.com": "com,workable,apply)/",
}
KNOWN_CRAWLS = ["CC-MAIN-2026-47", "CC-MAIN-2026-43", "CC-MAIN-2026-39"]   # used if the crawl list won't load
_session = requests.Session()
_session.headers.update(HEADERS)


def get_range(url: str, start: int, end: int) -> bytes:
    for attempt in range(5):
        try:
            r = _session.get(url, headers={"Range": f"bytes={start}-{end}"}, timeout=60)
            if r.status_code in (200, 206):
                return r.content
        except requests.RequestException:
            pass
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Common Crawl download failed: {url}")


def recent_crawls() -> list[str]:
    try:
        r = _session.get("https://index.commoncrawl.org/collinfo.json", timeout=30)
        return [c["id"] for c in r.json()[:CRAWLS]]
    except Exception:  # noqa: BLE001
        return KNOWN_CRAWLS[:CRAWLS]


def toc_size(crawl: str) -> int:
    """Size of the table of contents, from a 1-byte download ("Content-Range: bytes 0-0/105871570")."""
    for attempt in range(5):
        try:
            r = _session.get(f"{DATA}/{crawl}/indexes/cluster.idx", headers={"Range": "bytes=0-0"}, timeout=30)
            m = re.search(r"/(\d+)$", r.headers.get("Content-Range", ""))
            if m:
                return int(m.group(1))
        except requests.RequestException:
            pass
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Common Crawl didn't say how big the {crawl} index is")


def toc_lines(crawl: str, size: int, offset: int, chunk: int = 65536) -> list[str]:
    """Whole lines of the table of contents starting near a byte position."""
    data = get_range(f"{DATA}/{crawl}/indexes/cluster.idx", offset, min(size, offset + chunk) - 1)
    lines = data.decode("utf-8", "replace").split("\n")
    if offset > 0:
        lines = lines[1:]                                         # first line is cut in the middle
    return [l for l in lines[:-1] if l]                          # last line may be cut too


def blocks_for(crawl: str, prefix: str, size: int) -> list[tuple[str, int, int]]:
    """Find the index blocks that hold addresses starting with `prefix` (binary search, ~20 small downloads)."""
    lo, hi = 0, size
    while hi - lo > 65536:
        mid = (lo + hi) // 2
        lines = toc_lines(crawl, size, mid)
        if lines and lines[0].split(" ")[0] < prefix:
            lo = mid
        else:
            hi = mid
    found, previous, offset = [], None, lo
    while offset < size:
        lines = toc_lines(crawl, size, offset)
        done = False
        for line in lines:
            key = line.split(" ")[0]
            parts = line.split("\t")
            entry = (parts[1], int(parts[2]), int(parts[3]))
            if key < prefix:
                previous = entry                                   # this block may run into our addresses
            elif key.startswith(prefix):
                if previous and not found:
                    found.append(previous)
                found.append(entry)
            else:
                if previous and not found:
                    found.append(previous)                         # everything fits inside the block before
                done = True
                break
        if done or not lines:
            break
        offset += 65536 - 4096                                     # overlap a little so no line is lost
    return list(dict.fromkeys(found))


def addresses(crawl: str, host: str) -> list[str]:
    """Every web address on `host` in this month's archive (cached on your Mac)."""
    cache = CACHE_DIR / f"{crawl}_{host}.txt"
    if cache.exists():
        return cache.read_text().split()
    prefix = SURT[host]
    size = toc_size(crawl)
    urls = []
    for cdx_file, offset, length in blocks_for(crawl, prefix, size):
        raw = gzip.decompress(get_range(f"{DATA}/{crawl}/indexes/{cdx_file}", offset, offset + length - 1))
        for line in raw.decode("utf-8", "replace").splitlines():
            if line.startswith(prefix):
                m = re.search(r'"url": "([^"]+)"', line)
                if m:
                    urls.append(m.group(1))
    cache.write_text("\n".join(urls))
    return urls


def collect_boards() -> dict:
    """-> {"ats|slug": {"ats": ..., "slug": ...}} for every company seen in the archive."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    boards = {}
    for crawl in recent_crawls():
        for ats, patterns in PATTERNS.items():
            before = len(boards)
            for pattern in patterns:
                try:
                    urls = addresses(crawl, pattern.rstrip("/*"))
                except Exception as e:  # noqa: BLE001
                    print(f"    {crawl} {pattern}: couldn't download ({str(e)[:60]}), skipped this time")
                    continue
                for url in urls:
                    site = career_sites.site_from_link(url, "")
                    if site and site["ats"] == ats and len(site["slug"]) > 1:
                        boards.setdefault(f"{ats}|{site['slug'].lower()}", {"ats": ats, "slug": site["slug"]})
            print(f"  {crawl} {ats}: +{len(boards) - before:,} companies ({len(boards):,} so far)")
    return boards


# %% Cell 3: test one company's board
def test(board: dict) -> dict:
    site = {"company": "", "ats": board["ats"], "slug": board["slug"], "uiuc_hires": 0}
    result = {"status": "", "tried_on": datetime.now(timezone.utc).date().isoformat(), "company": "", "your_jobs": 0}
    if RECRUITERS.search(board["slug"]) or re.search(r"sandbox|test|demo", board["slug"], re.I):
        result["status"] = "recruiter"
        return result
    try:
        jobs = fetch_jobs.fetch_board(site)
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        result["status"] = "gone" if code in (404, 410) else "failed"
        return result
    except Exception:  # noqa: BLE001
        result["status"] = "failed"
        return result
    us = [j for j in jobs if fetch_jobs.in_us(j)]
    result["your_jobs"] = sum(1 for j in us if fetch_jobs.right_role(j["title"]))
    if not result["your_jobs"]:
        result["status"] = "none of your roles now"              # checked again next month
        return result
    name, _ = audit_boards.official_name(board) if board["ats"] != "workable" else ("", "")
    name = name or (jobs[0].get("company") if jobs else "") or unquote(board["slug"]).replace("-", " ").title()
    if RECRUITERS.search(name) or re.search(r"sandbox|\btest(ing)?\b|do not use", name, re.I):
        result["status"] = "recruiter"
        return result
    result["company"], result["status"] = name, "added"
    if board["ats"] == "workable":
        time.sleep(2)
    return result


# %% Cell 4: run
def load_checked() -> dict:
    if CHECKED_FILE.exists():
        with gzip.open(CHECKED_FILE, "rt") as f:
            return json.load(f)
    return {}


def save(checked: dict, added: list[dict]) -> None:
    with gzip.open(CHECKED_FILE, "wt") as f:
        json.dump(checked, f)
    if added:
        new_file = not CRAWL_FILE.exists()
        with CRAWL_FILE.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["company", "ats", "slug", "uiuc_hires", "source", "added_on", "your_jobs"])
            if new_file:
                w.writeheader()
            w.writerows(added)


def main() -> None:
    started = time.time()
    limit = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else None
    print("1. Asking Common Crawl for every company on Greenhouse, Lever, Ashby and Workable...")
    boards = collect_boards()

    known, checked = watched(), load_checked()
    now = datetime.now(timezone.utc).date()
    def due(key):  # noqa: E306
        c = checked.get(key)
        return not c or datetime.fromisoformat(c["tried_on"]).date() <= now - timedelta(days=RETRY_DAYS.get(c["status"], 3650))
    new = [b for k, b in boards.items() if k not in known]
    todo = [b for b in new if due(f"{b['ats']}|{b['slug'].lower()}")]
    todo.sort(key=lambda b: list(PATTERNS).index(b["ats"]))    # Greenhouse first, Workable (slowest) last
    print(f"\n2. {len(boards):,} companies found: {len(boards) - len(new):,} the agent already watches, "
          f"{len(new) - len(todo):,} tested before, {len(todo):,} to test.")
    workable = [b for b in todo if b["ats"] == "workable"]
    todo = [b for b in todo if b["ats"] != "workable"] + workable[:WORKABLE_PER_RUN]
    if limit:
        todo = todo[:limit]
    print(f"   Testing {len(todo):,} now (each board read once)...")

    added, counts = [], {}
    for ats in PATTERNS:
        batch = [b for b in todo if b["ats"] == ats]
        for start in range(0, len(batch), 200):                  # save progress every 200
            chunk = batch[start:start + 200]
            with ThreadPoolExecutor(max_workers=WORKERS[ats]) as pool:
                results = list(pool.map(test, chunk))
            new_rows = []
            for b, res in zip(chunk, results):
                checked[f"{ats}|{b['slug'].lower()}"] = {k: res[k] for k in ("status", "tried_on", "company")}
                counts[res["status"]] = counts.get(res["status"], 0) + 1
                if res["status"] == "added":
                    new_rows.append({"company": res["company"], "ats": ats, "slug": b["slug"], "uiuc_hires": 0,
                                     "source": "Common Crawl", "added_on": now.isoformat(),
                                     "your_jobs": res["your_jobs"]})
            save(checked, new_rows)
            added += new_rows
            print(f"   {ats}: {min(start + 200, len(batch)):,}/{len(batch):,} tested, {len(added):,} added so far")

    print(f"\nDone in {(time.time() - started) / 60:.0f} min: " + ", ".join(f"{v:,} {k}" for k, v in counts.items()))
    top = sorted(added, key=lambda r: -r["your_jobs"])[:15]
    if top:
        print("Biggest new companies for your roles:")
        for r in top:
            print(f"  + {r['company']} ({r['ats']}): {r['your_jobs']} of your roles open")
    print(f"\nPush data/crawl_boards.csv and data/crawl_checked.json.gz to start watching them.")


if __name__ == "__main__":
    main()
