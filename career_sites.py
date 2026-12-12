# Readers for big companies' own career sites (not Greenhouse / Lever / Ashby / SmartRecruiters).
#
# What it does, in plain words:
#   Big companies like Amazon, Google, Apple and JPMorgan run their own career sites. Each site loads its
#   job list from a data feed behind the page. This file has one small reader per kind of site. Each reader
#   searches the site for your kind of roles and returns the jobs in the same shape fetch_jobs.py uses,
#   so the same filters, sponsorship tags and email apply.
#
#   Which companies are read lives in data/career_sites.csv (company, ats, slug, uiuc_hires).
#   That file can also hold Greenhouse / Lever / Ashby / SmartRecruiters boards added by hand
#   (fetch_jobs.py already knows how to read those), e.g. companies the automatic finder missed.
#   Workday sites only work if the company hasn't turned on Workday's security check; those are skipped.
#
# Add a company from any of its job links (Workday, Oracle, Greenhouse, Lever, Ashby, SmartRecruiters, Workable).
# It is tested once before it is saved:
#   python career_sites.py add "https://salesforce.wd12.myworkdayjobs.com/en-US/External_Career_Site/job/..." "Salesforce"
#   python career_sites.py add "https://apply.workable.com/pwrtechnology/" "Power Technology"
# Test one reader, or all of them:
#   python career_sites.py test amazon
#   python career_sites.py test all

# %% Cell 1: imports and settings
import csv
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

SITES_FILE = Path(__file__).parent / "data" / "career_sites.csv"                # added by hand
DISCOVERED_FILE = Path(__file__).parent / "data" / "discovered_boards.csv"     # added by discover.py
CRAWL_FILE = Path(__file__).parent / "data" / "crawl_boards.csv"               # added by crawl_boards.py
# What we type into each site's search box. The title filter in fetch_jobs.py still decides what you get.
SEARCHES = ["data", "machine learning", "AI", "analytics", "analyst", "software engineer",
            "software development engineer", "software developer", "forward deployed"]
SHORT_SEARCHES = ["data", "machine learning", "software engineer", "analyst"]    # sites that need a page per search
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
           "Accept": "application/json, text/plain, */*"}


def plain(raw: str) -> str:
    raw = html.unescape(html.unescape(raw or ""))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)).strip()


def utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def date_only(text: str, fmt: str) -> str:
    """'December  4, 2026' -> ISO time at noon UTC (these sites only give the day, not the hour)."""
    try:
        return utc(datetime.strptime(re.sub(r"\s+", " ", text.strip()), fmt).replace(hour=12, tzinfo=timezone.utc))
    except (ValueError, AttributeError):
        return ""


def job(key, company, title, location, url, posted_at, us=None, text="", detail=""):
    """One job in the shape fetch_jobs.py expects. Sites that only give the day get day_only=True,
    so the email says "posted Dec 6" instead of a made-up hour."""
    return {"key": key, "company": company, "title": title, "location": location, "url": url,
            "posted_at": posted_at, "us": us, "text": text, "detail": detail,
            "day_only": posted_at.endswith("T12:00:00+00:00")}


# %% Cell 2: one reader per kind of career site
def read_amazon(site: dict) -> list[dict]:
    out = {}
    for q in SEARCHES:
        r = requests.get("https://www.amazon.jobs/en/search.json", headers=HEADERS, timeout=30, params={
            "base_query": q, "result_limit": 100, "sort": "recent", "normalized_country_code[]": "USA"})
        r.raise_for_status()
        for j in r.json().get("jobs", []):
            text = " ".join([j.get("description", ""), j.get("basic_qualifications", ""),
                             j.get("preferred_qualifications", "")])
            out[j["id"]] = job(f"amz:{j['id']}", site["company"], j.get("title", ""),
                               j.get("normalized_location") or j.get("location", ""),
                               "https://www.amazon.jobs" + j.get("job_path", ""),
                               date_only(j.get("posted_date", ""), "%B %d, %Y"),
                               us=j.get("country_code") == "USA", text=plain(text))
    return list(out.values())


def read_google(site: dict) -> list[dict]:
    out = {}
    for q in SHORT_SEARCHES:
        for page in (1, 2):
            r = requests.get("https://www.google.com/about/careers/applications/jobs/results", headers=HEADERS,
                             timeout=30, params={"q": q, "location": "United States", "sort_by": "date", "page": page})
            r.raise_for_status()
            # The page carries its job list as data inside a script block called ds:1
            m = re.search(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(\[.*?\]), sideChannel", r.text, flags=re.S)
            if not m:
                raise ValueError("Google page layout changed")
            for j in json.loads(m.group(1))[0] or []:
                places = j[9] or []
                text = " ".join(plain((x or [None, ""])[1]) for x in (j[3], j[4], j[10], j[19]) if isinstance(x, list))
                out[j[0]] = job(f"goog:{j[0]}", "Google", j[1], " / ".join(p[0] for p in places),
                                f"https://www.google.com/about/careers/applications/jobs/results/{j[0]}",
                                utc(datetime.fromtimestamp(j[12][0], tz=timezone.utc)) if j[12] else "",
                                us=any(len(p) > 5 and p[5] == "US" for p in places), text=text)
    return list(out.values())


def read_apple(site: dict) -> list[dict]:
    out = {}
    for page in (1, 2, 3):                               # newest US jobs first, 20 per page
        r = requests.get("https://jobs.apple.com/en-us/search", headers=HEADERS, timeout=30,
                         params={"sort": "newest", "location": "united-states-USA", "page": page})
        r.raise_for_status()
        m = re.search(r'__staticRouterHydrationData\s*=\s*JSON\.parse\("(.*?)"\);', r.text, flags=re.S)
        if not m:
            raise ValueError("Apple page layout changed")
        data = json.loads(json.loads(f'"{m.group(1)}"'))
        for j in data["loaderData"]["search"]["searchResults"]:
            locs = " / ".join(filter(None, (", ".join(filter(None, [x.get("city"), x.get("stateProvince")]))
                                            or x.get("name", "") for x in j.get("locations") or [])))
            out[j["id"]] = job(f"aapl:{j['id']}", "Apple", j.get("postingTitle", ""), locs or "United States",
                               f"https://jobs.apple.com/en-us/details/{j['positionId']}/{j['transformedPostingTitle']}",
                               utc(datetime.fromisoformat(j["postDateInGMT"].replace("Z", "+00:00")))
                               if j.get("postDateInGMT") else "", us=True, text=plain(j.get("jobSummary", "")))
    return list(out.values())


def read_tiktok(site: dict) -> list[dict]:
    out = {}
    for q in SEARCHES:
        r = requests.post("https://api.lifeattiktok.com/api/v1/public/supplier/search/job/posts", timeout=30,
                          headers={**HEADERS, "Content-Type": "application/json", "website-path": "tiktok"},
                          json={"keyword": q, "limit": 100, "offset": 0})
        r.raise_for_status()
        for j in r.json()["data"]["job_post_list"]:
            city = (j.get("city_info") or {}).get("en_name", "")
            out[j["id"]] = job(f"tt:{j['id']}", "TikTok / ByteDance", j.get("title", ""), city,
                               f"https://lifeattiktok.com/search/{j['id']}", "",   # this site gives no date
                               text=plain(f"{j.get('description', '')} {j.get('requirement', '')}"))
    return list(out.values())


def read_oracle(site: dict) -> list[dict]:
    """Oracle Cloud career sites (JPMorgan, Oracle and many others). slug = 'host|site number'."""
    host, number = site["slug"].split("|")
    out = {}
    for q in SEARCHES:
        r = requests.get(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions", headers=HEADERS,
                         timeout=30, params={"onlyData": "true", "expand": "requisitionList",
                                             "finder": f'findReqs;siteNumber={number},keyword="{q}",'
                                                       f'sortBy=POSTING_DATES_DESC,limit=50'})
        r.raise_for_status()
        for j in (r.json().get("items") or [{}])[0].get("requisitionList", []):
            jid = j["Id"]
            out[jid] = job(f"or:{host}:{jid}", site["company"], j.get("Title", ""), j.get("PrimaryLocation", ""),
                           f"https://{host}/hcmUI/CandidateExperience/en/sites/{number}/job/{jid}",
                           date_only(j.get("PostedDate", ""), "%Y-%m-%d"),
                           us=(j.get("PrimaryLocationCountry") == "US") if j.get("PrimaryLocationCountry") else None,
                           detail=f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
                                  f'?onlyData=true&expand=all&finder=ById;Id="{jid}",siteNumber={number}')
    return list(out.values())


def read_jibe(site: dict) -> list[dict]:
    """Career sites built on Jibe/iCIMS search (AMD and others). slug = host."""
    host = site["slug"]
    out = {}
    for q in SEARCHES:
        r = requests.get(f"https://{host}/api/jobs", headers=HEADERS, timeout=30,
                         params={"keywords": q, "sortBy": "posted_date", "descending": "true", "limit": 100})
        r.raise_for_status()
        for item in r.json().get("jobs", []):
            j = item["data"]
            out[j["req_id"]] = job(f"jb:{host}:{j['req_id']}", site["company"], j.get("title", ""),
                                   j.get("full_location") or j.get("location_name", ""),
                                   f"https://{host}/jobs/{j['slug']}", utc(datetime.fromisoformat(
                                       j["posted_date"].replace("+0000", "+00:00"))) if j.get("posted_date") else "",
                                   us=(j.get("country_code") == "US") if j.get("country_code") else None,
                                   text=plain(j.get("description", "")))
    return list(out.values())


def workday_posted(text: str) -> str:
    """Workday says 'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago'."""
    now = datetime.now(timezone.utc)
    t = (text or "").lower()
    if "today" in t:
        return utc(now)
    if "yesterday" in t:
        return utc(now - timedelta(days=1))
    m = re.search(r"(\d+)\+? days", t)
    return utc(now - timedelta(days=int(m.group(1)))) if m else ""


def read_workday(site: dict) -> list[dict]:
    """Workday career sites. slug = 'host|tenant|site'. Skips sites with Workday's security check."""
    host, tenant, name = site["slug"].split("|")
    base = f"https://{host}/wday/cxs/{tenant}/{name}"
    out = {}
    for q in SEARCHES:
        r = requests.post(f"{base}/jobs", timeout=30, headers={**HEADERS, "Content-Type": "application/json"},
                          json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q})
        if "Security Check" in r.text:
            raise PermissionError("this Workday site has a security check, so it's skipped")
        r.raise_for_status()
        for j in r.json().get("jobPostings", []):
            path = j.get("externalPath", "")
            out[path] = job(f"wd:{tenant}:{path.rsplit('_', 1)[-1]}", site["company"], j.get("title", ""),
                            j.get("locationsText", ""), f"https://{host}/en-US/{name}{path}",
                            workday_posted(j.get("postedOn", "")), detail=f"{base}{path}")
    return list(out.values())


def read_successfactors_rss(site: dict) -> list[dict]:
    """SAP SuccessFactors career sites publish an RSS feed of new jobs (HCLTech and others). slug = host.
    Titles end with a country code like '(US)' or '(IN)'."""
    host = site["slug"]
    out = {}
    for q in SEARCHES:
        r = requests.get(f"https://{host}/services/rss/job/", headers=HEADERS, timeout=30,
                         params={"locale": "en_US", "keywords": q})
        r.raise_for_status()
        for item in ET.fromstring(r.content).iter("item"):
            title, link = item.findtext("title", ""), item.findtext("link", "")
            m = re.search(r"\(([A-Z]{2})\)\s*$", title)
            jid = re.search(r"/(\d+)/", link)
            posted = item.findtext("pubDate", "")
            try:
                posted = utc(datetime.strptime(posted, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc))
            except ValueError:
                posted = ""
            key = jid.group(1) if jid else link
            out[key] = job(f"sf:{host}:{key}", site["company"], re.sub(r"\s*\([A-Z]{2}\)\s*$", "", title),
                           m.group(1) if m else "", link.split("?")[0], posted,
                           us=(m.group(1) == "US") if m else None, text=plain(item.findtext("description", "")))
    return list(out.values())


READERS = {"amazon": read_amazon, "google": read_google, "apple": read_apple, "tiktok": read_tiktok,
           "oracle": read_oracle, "jibe": read_jibe, "workday": read_workday,
           "successfactors": read_successfactors_rss}
BOARD_TYPES = {"greenhouse", "lever", "ashby", "smartrecruiters", "workable"}     # read by fetch_jobs.py itself


# %% Cell 3: job descriptions for sites whose list doesn't include them (only fetched for new jobs)
def detail_text(j: dict) -> str:
    r = requests.get(j["detail"], headers=HEADERS, timeout=30)
    r.raise_for_status()
    data = r.json()
    if j["key"].startswith("or:"):
        d = (data.get("items") or [{}])[0]
        return plain(" ".join(str(d.get(k) or "") for k in
                              ("ExternalDescriptionStr", "ExternalQualificationsStr", "ExternalResponsibilitiesStr")))
    if j["key"].startswith("wd:"):
        return plain((data.get("jobPostingInfo") or {}).get("jobDescription", ""))
    return ""


# %% Cell 4: the list of sites, and adding a Workday site from a job link
def load_sites() -> list[dict]:
    rows = []
    for path in (SITES_FILE, DISCOVERED_FILE, CRAWL_FILE):
        if path.exists():
            with path.open() as f:
                rows += [r for r in csv.DictReader(f) if r.get("ats") in READERS or r.get("ats") in BOARD_TYPES]
    return rows


# Links we know how to read: job system -> pattern that finds the board's short name in a link
LINK_PATTERNS = {
    "greenhouse": r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/(?:embed/\w+\?(?:[^#]*&)?for=)?(?!embed\b)([\w-]+)",
    "lever": r"jobs\.lever\.co/([\w.-]+)",
    "ashby": r"jobs\.ashbyhq\.com/([\w.%-]+)",
    "smartrecruiters": r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)",
    "workable": r"apply\.workable\.com/(?!j/|api/)([\w-]+)",
}


def site_from_link(url: str, company: str) -> dict | None:
    """Any job link (or career page link) -> the row to save in career_sites.csv, or None if unknown."""
    m = re.match(r"https?://(([\w-]+)\.wd\d+\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)", url)
    if m:
        host, tenant, name = m.groups()
        return {"company": company, "ats": "workday", "slug": f"{host}|{tenant}|{name}", "uiuc_hires": 0}
    m = re.match(r"https?://([\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/\w+/sites/([\w-]+)", url)
    if m:                                                        # Oracle Cloud career sites (JPMorgan, Oracle...)
        return {"company": company, "ats": "oracle", "slug": f"{m.group(1)}|{m.group(2)}", "uiuc_hires": 0}
    for ats, pattern in LINK_PATTERNS.items():
        m = re.search(pattern, url)
        if m:
            slug = m.group(1) if ats == "smartrecruiters" else m.group(1).lower()
            return {"company": company, "ats": ats, "slug": slug, "uiuc_hires": 0}
    return None


def add_site(url: str, company: str) -> None:
    """Add a company from any job link: Workday, Oracle, Greenhouse, Lever, Ashby, SmartRecruiters or Workable.
    The site is read once as a test before it is saved."""
    import fetch_jobs                                            # reads Greenhouse / Lever / Ashby / ... boards
    site = site_from_link(url, company)
    if not site:
        raise SystemExit("I don't know this kind of link yet. Known: Workday, Oracle, Greenhouse, Lever, Ashby, "
                         "SmartRecruiters, Workable.")
    known = {(r["ats"], r["slug"].lower()) for r in load_sites()}
    for name in ("boards.csv", "removed_boards.csv"):
        if (SITES_FILE.parent / name).exists():
            with (SITES_FILE.parent / name).open() as f:
                known |= {(r["ats"], r["slug"].lower()) for r in csv.DictReader(f)}
    if (site["ats"], site["slug"].lower()) in known:
        print(f"Already watched: {site['ats']} {site['slug']}")
        return
    jobs = fetch_jobs.fetch_board(site)                          # test it before saving (raises if it fails)
    yours = [j for j in jobs if fetch_jobs.right_role(j["title"]) and fetch_jobs.in_us(j)]
    with SITES_FILE.open("a", newline="") as f:
        csv.DictWriter(f, fieldnames=["company", "ats", "slug", "uiuc_hires"]).writerow(site)
    print(f"Added {company} ({site['ats']}: {site['slug']}): {len(jobs)} open jobs, {len(yours)} are your roles "
          f"in the US. Push to GitHub to start watching it.")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "add":
        add_site(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 3 and sys.argv[1] == "test":
        import fetch_jobs                                        # for the same title and US filters
        want = sys.argv[2].lower()
        for s in load_sites():
            if want not in ("all", s["ats"], s["company"].lower()):
                continue
            try:
                jobs = fetch_jobs.fetch_board(s)
            except Exception as e:  # noqa: BLE001
                print(f"{s['company']}: FAILED ({str(e)[:80]})")
                continue
            yours = [j for j in jobs if fetch_jobs.right_role(j["title"]) and fetch_jobs.in_us(j)]
            groups = ", ".join(f"{g} {n}" for g, n in __import__("collections").Counter(
                fetch_jobs.role_group(j["title"]) for j in yours).most_common())
            print(f"{s['company']}: {len(jobs)} jobs found, {len(yours)} are your roles in the US ({groups})")
            for j in sorted(yours, key=lambda j: j["posted_at"], reverse=True)[:3]:
                print(f"  {j['posted_at'][:10]}  {j['title'][:60]}  |  {j['location'][:35]}")
    else:
        print('Usage: python career_sites.py add "<any job link>" "<Company>"  |  python career_sites.py test <all, ats or company>')
