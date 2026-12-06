# File 1: build the company watch list.
#
# What it does, in plain words:
#   1. Downloads the US Department of Labor's public H-1B filings (LCA data) for the last 8 quarters (2 years).
#   2. Keeps only filings for data, analytics and AI job titles.
#   3. Groups them by company, so you get one row per company that has sponsored those roles.
#   4. Adds Y Combinator startups based in the US (most use Greenhouse, Lever or Ashby).
#   5. Adds companies that hired UIUC international students on CPT/OPT (lists from the UIUC Career Center,
#      saved in data/uiuc/), and marks every company with how many UIUC students it hired.
#   6. Saves everything to data/companies.csv.
#
# Run it from the project folder:
#   python build_companies.py
#
# First run: downloads ~640 MB and takes about 10 to 15 minutes. After that each quarter is cached,
# so re-running only downloads new quarters. Re-run it every 3 months when the DOL posts new data.

# %% Cell 1: imports and settings
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

import openpyxl
import requests

DATA_DIR = Path(__file__).parent / "data"
RAW_DIR = DATA_DIR / "raw"              # big downloads live here (ignored by git)
OUT_FILE = DATA_DIR / "companies.csv"   # the result (small, saved to git)

DOL_PAGE = "https://www.dol.gov/agencies/eta/foreign-labor/performance"
YC_URL = "https://raw.githubusercontent.com/yc-oss/api/main/companies/all.json"
UIUC_DIR = DATA_DIR / "uiuc"                # CPT/OPT hiring lists from the UIUC Career Center (Excel files)

# Majors close to yours. A company that hired a UIUC student in one of these is worth watching.
UIUC_MAJORS = {"Computer Science", "Information Science/Studies", "Management Sciences and Quantitative Methods",
               "Statistics", "Business Analytics", "Computer Engineering", "Computer and Information Sciences",
               "Mathematics and Computer Science", "Data Science", "Operations Research", "Financial Analytics",
               "Econometrics and Quantitative Economics", "Mathematics", "Financial Mathematics",
               "Engineering/Industrial Management", "Industrial Engineering", "Electrical and Electronics Engineering",
               "Systems Engineering", "Bioinformatics"}
QUARTERS_TO_KEEP = 8                    # 8 quarters = 2 years
HEADERS = {"Accept": "*/*"}               # plain headers: the DOL site blocks unusual browser names

# Job titles that count as "data, analytics or AI" when we look at H-1B filings.
# This is wider than your target roles on purpose: a company that sponsored a Data Analyst
# is likely to sponsor a Data Scientist too. The job filter later is stricter.
ROLE_WORDS = re.compile(
    r"data scien|data engineer|machine learning|\bml\b|\bai\b|artificial intelligence|analytics engineer|"
    r"applied scien|decision scien|business intelligence|\bbi\b|data analyst|data architect|mlops|\bnlp\b|"
    r"deep learning|computer vision|\bllm\b|generative|forward deployed|quantitative analyst|statistician",
    re.I,
)
DATA_SCIENTIST_SOC = "15-2051"          # the government's job code for "Data Scientists"

# Universities, colleges and hospitals file lots of H-1Bs, but they're cap-exempt jobs you said
# you don't want long term. We keep them in the file but mark them, so later steps can skip them.
UNIVERSITY_WORDS = re.compile(r"universit|college|institute of technology|school of|board of regents|"
                              r"medical center|hospital|research foundation", re.I)


# %% Cell 2: find the download links for the latest quarters
def latest_quarter_links() -> list[tuple[str, str]]:
    """Reads the DOL page and returns [(file_name, url), ...] for the newest 8 quarterly files."""
    page = requests.get(DOL_PAGE, headers=HEADERS, timeout=60).text
    found = {}
    for href in re.findall(r'href="([^"]*LCA_Disclosure_Data_FY(\d{4})_Q(\d)\.xlsx)"', page):
        url, year, quarter = href
        if url.startswith("/"):
            url = "https://www.dol.gov" + url
        found[(int(year), int(quarter))] = url
    if not found:
        raise SystemExit("Couldn't find the H-1B files on the DOL page. The page may have changed: send me the error.")
    newest = sorted(found, reverse=True)[:QUARTERS_TO_KEEP]
    return [(f"FY{y}_Q{q}", found[(y, q)]) for y, q in newest]


# %% Cell 3: download one quarter and keep only data/AI filings
KEEP_COLUMNS = ["EMPLOYER_NAME", "JOB_TITLE", "SOC_TITLE", "EMPLOYER_CITY", "EMPLOYER_STATE",
                "DECISION_DATE", "H_1B_DEPENDENT"]


def download(url: str, dest: Path) -> None:
    """Downloads a big file in chunks and prints progress, so you can see it working."""
    with requests.get(url, headers=HEADERS, stream=True, timeout=120) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        done = 0
        with dest.open("wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):     # 1 MB at a time
                f.write(chunk)
                done += len(chunk)
                if total:
                    print(f"\r    downloading {done / 1e6:.0f} / {total / 1e6:.0f} MB", end="", flush=True)
    print()


def extract_quarter(name: str, url: str) -> Path:
    """Returns a small CSV of only the data/AI H-1B filings for one quarter (cached after the first time)."""
    small_csv = RAW_DIR / f"{name}.csv"
    if small_csv.exists():
        print(f"  {name}: already done, skipping")
        return small_csv

    xlsx = RAW_DIR / f"{name}.xlsx"
    if not xlsx.exists():                                   # reuse a download left over from a crashed run
        print(f"  {name}: downloading")
        download(url, xlsx)

    print(f"  {name}: reading (about 1 minute)")
    wb = openpyxl.load_workbook(xlsx, read_only=True)     # read_only = streams rows, uses little memory
    rows = wb.active.iter_rows(values_only=True)
    header = next(rows)
    # Older files spell some column names differently ("H-1B_DEPENDENT" vs "H_1B_DEPENDENT"),
    # so we turn every dash into an underscore before looking them up.
    col = {str(c).replace("-", "_"): i for i, c in enumerate(header)}

    kept = 0
    temp_csv = small_csv.with_suffix(".partial")             # write here first, rename only when finished,
    with temp_csv.open("w", newline="") as f:                # so a crash never leaves a half-done file behind
        out = csv.writer(f)
        out.writerow(KEEP_COLUMNS)
        for row in rows:
            status = row[col["CASE_STATUS"]] or ""
            if not status.startswith("Certified") or row[col["VISA_CLASS"]] != "H-1B":
                continue                                    # only approved H-1B filings
            title = row[col["JOB_TITLE"]] or ""
            soc = str(row[col["SOC_CODE"]] or "")
            if not (ROLE_WORDS.search(title) or soc.startswith(DATA_SCIENTIST_SOC)):
                continue                                    # only data / analytics / AI titles
            values = [row[col[c]] for c in KEEP_COLUMNS]
            values[5] = values[5].strftime("%Y-%m-%d") if values[5] else ""     # DECISION_DATE as text
            out.writerow(values)
            kept += 1
    wb.close()
    temp_csv.rename(small_csv)
    xlsx.unlink()                                           # delete the 80 MB file, keep the small CSV
    print(f"  {name}: kept {kept:,} data/AI filings")
    return small_csv


# %% Cell 4: one row per company
def company_key(name: str) -> str:
    """'Meta Platforms, Inc.' and 'META PLATFORMS INC' -> 'meta platforms' (so they count as one company)."""
    n = name.lower().replace("&", " and ")
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = re.sub(r"\b(inc|llc|l l c|llp|lp|ltd|limited|corp|corporation|co|company|plc|pllc|pc|na|"
               r"n a|usa|us|the)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def combine(quarter_files: list[Path]) -> list[dict]:
    names, titles, places = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    filings, last_filed, dependent = Counter(), {}, Counter()
    for path in quarter_files:
        with path.open() as f:
            for r in csv.DictReader(f):
                key = company_key(r["EMPLOYER_NAME"] or "")
                if not key:
                    continue
                filings[key] += 1
                names[key][r["EMPLOYER_NAME"].strip()] += 1
                titles[key][r["JOB_TITLE"].strip().title()] += 1
                places[key][f'{(r["EMPLOYER_CITY"] or "").title()}, {r["EMPLOYER_STATE"]}'] += 1
                last_filed[key] = max(last_filed.get(key, ""), r["DECISION_DATE"])
                dependent[key] += r["H_1B_DEPENDENT"] == "Yes"

    companies = []
    for key, count in filings.most_common():
        name = names[key].most_common(1)[0][0]
        companies.append({
            "company": name,
            "key": key,
            "source": "h1b",
            "h1b_data_ai_filings": count,                           # data/AI H-1Bs in the last 2 years
            "top_titles": " | ".join(t for t, _ in titles[key].most_common(3)),
            "hq": places[key].most_common(1)[0][0],
            "last_filed": last_filed[key],
            "h1b_dependent": "yes" if dependent[key] > count / 2 else "no",   # legal flag: 15%+ of staff on H-1B (many IT consultancies, some big tech)
            "is_university": "yes" if UNIVERSITY_WORDS.search(name) else "no",
            "website": "",
            "yc_hiring": "",
            "uiuc_hires": 0,
        })
    return companies


# %% Cell 5: add Y Combinator startups in the US
def add_yc(companies: list[dict]) -> int:
    data = requests.get(YC_URL, headers=HEADERS, timeout=120).json()
    by_key = {c["key"]: c for c in companies}
    added = 0
    for yc in data:
        if yc.get("status") not in ("Active", "Public"):
            continue
        if "United States of America" not in (yc.get("regions") or []):
            continue
        key = company_key(yc["name"])
        if key in by_key:                      # already on the list from H-1B data: just add its website
            by_key[key]["website"] = by_key[key]["website"] or (yc.get("website") or "")
            by_key[key]["yc_hiring"] = "yes" if yc.get("isHiring") else "no"
            continue
        row = {"company": yc["name"], "key": key, "source": "yc", "h1b_data_ai_filings": 0,
               "top_titles": yc.get("one_liner") or "", "hq": (yc.get("all_locations") or "").split(";")[0],
               "last_filed": "", "h1b_dependent": "", "is_university": "no",
               "website": yc.get("website") or "", "yc_hiring": "yes" if yc.get("isHiring") else "no", "uiuc_hires": 0}
        companies.append(row)
        by_key[key] = row
        added += 1
    return added


# %% Cell 6: add companies that hired UIUC students on CPT / OPT
def same_company_key(a: str, b: str) -> bool:
    """'amazon' matches 'amazon services' and 'amazon development center' (one name starts the other)."""
    short = min(a, b, key=len)
    return a == b or (len(short) >= 4 and (a.startswith(b + " ") or b.startswith(a + " ")))


def add_uiuc(companies: list[dict]) -> tuple[int, int]:
    """Counts UIUC hires (in majors like yours) per company, marks companies already on the list,
    and adds the ones that aren't. Returns (companies marked, companies added)."""
    hires, names = Counter(), defaultdict(Counter)
    for path in sorted(UIUC_DIR.glob("*.xlsx")):
        wb = openpyxl.load_workbook(path, read_only=True)
        for sheet in wb.worksheets:
            rows = sheet.iter_rows(values_only=True)
            next(rows, None)                                     # skip the header row
            for row in rows:
                if not row or not row[1] or str(row[0] or "").strip() not in UIUC_MAJORS:
                    continue
                key = company_key(str(row[1]))
                if key:
                    hires[key] += 1
                    city, state = (row[2] or ""), (row[3] or "")
                    names[key][(str(row[1]).strip(), f"{str(city).title()}, {state}")] += 1
        wb.close()

    by_key = {c["key"]: c for c in companies}
    by_first = defaultdict(list)                                 # quick lookup by first word
    for c in companies:
        if c["key"]:                                             # some names have no letters at all
            by_first[c["key"].split()[0]].append(c)
    marked = added = 0
    for key, count in hires.items():
        match = by_key.get(key)
        if not match:                                            # "amazon services" -> "amazon" (biggest one)
            options = [c for c in by_first[key.split()[0]] if same_company_key(key, c["key"])]
            match = max(options, key=lambda c: int(c["h1b_data_ai_filings"] or 0)) if options else None
        if match:
            match["uiuc_hires"] = int(match.get("uiuc_hires") or 0) + count
            marked += 1
            continue
        (name, place), _ = names[key].most_common(1)[0]
        row = {"company": name, "key": key, "source": "uiuc", "h1b_data_ai_filings": 0, "top_titles": "",
               "hq": place, "last_filed": "", "h1b_dependent": "",
               "is_university": "yes" if UNIVERSITY_WORDS.search(name) else "no",
               "website": "", "yc_hiring": "", "uiuc_hires": count}
        companies.append(row)
        by_key[key] = row
        by_first[key.split()[0]].append(row)
        added += 1
    return marked, added


# %% Cell 7: run everything
def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    print("Step 1: finding the latest H-1B data files")
    links = latest_quarter_links()
    print(f"  using {', '.join(n for n, _ in links)}")

    print("Step 2: downloading and filtering each quarter")
    quarter_files = [extract_quarter(name, url) for name, url in links]

    print("Step 3: grouping by company")
    companies = combine(quarter_files)
    print(f"  {len(companies):,} companies sponsored data/AI roles")

    print("Step 4: adding Y Combinator startups")
    print(f"  added {add_yc(companies):,} US YC startups")

    print("Step 5: adding companies that hired UIUC students on CPT/OPT")
    marked, added = add_uiuc(companies)
    print(f"  {marked:,} were already on the list (now marked), {added:,} new companies added")

    with OUT_FILE.open("w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(companies[0]))
        out.writeheader()
        out.writerows(companies)
    print(f"\nDone. Saved {len(companies):,} companies to {OUT_FILE}")
    print("Top 10 sponsors of data/AI roles:")
    for c in companies[:10]:
        print(f"  {c['h1b_data_ai_filings']:>5}  {c['company']}")


if __name__ == "__main__":
    main()
