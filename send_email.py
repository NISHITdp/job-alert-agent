# File 4: email you the new jobs.
#
# What it does, in plain words:
#   Reads data/new_jobs.json (made by fetch_jobs.py). If there are new jobs, it sends you one email
#   with all of them: title (clickable), company, location, how long ago it was posted, and the
#   sponsorship tag with the exact sentence from the job post. If there are no new jobs, it sends nothing.
#
# It sends from your own Gmail using an "app password" (a special password just for this program).
# The password is read from a file called .env on your Mac (never uploaded), and later from
# GitHub's secret storage when it runs in the cloud.
#
# Run it from the project folder:
#   python send_email.py --preview   make data/email_preview.html to look at (sends nothing)
#   python send_email.py --test      send a test email even if there are no new jobs
#   python send_email.py             send the email if there are new jobs
#
# Quiet hours (11 PM to 5 AM Central): new jobs are saved in data/pending_jobs.json instead of emailed,
# and the first run after 5 AM sends them all in one "overnight" email, each with its real posting time.

# %% Cell 1: imports and settings
import html
import json
import os
import smtplib
import sys
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT = Path(__file__).parent
NEW_JOBS_FILE = PROJECT / "data" / "new_jobs.json"
PREVIEW_FILE = PROJECT / "data" / "email_preview.html"
PENDING_FILE = PROJECT / "data" / "pending_jobs.json"   # jobs found during quiet hours, waiting for morning
LOCAL_TIME = ZoneInfo("America/Chicago")      # times in the email are shown in Central time
QUIET_START, QUIET_END = 23, 5                # quiet hours: 11 PM to 5 AM, Central time


def load_env() -> None:
    """Reads KEY=value lines from .env into the environment (only on your Mac; GitHub uses its secrets)."""
    env = PROJECT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def is_quiet_time() -> bool:
    hour = datetime.now(LOCAL_TIME).hour
    return hour >= QUIET_START or hour < QUIET_END


def read_jobs(path: Path) -> list[dict]:
    return json.loads(path.read_text()) if path.exists() else []


# %% Cell 2: small helpers for the email text
def ago(posted_at: str, day_only: bool = False) -> str:
    """'2026-12-05T18:30:00+00:00' -> '12 min ago' / '3 h ago' / '' if unknown."""
    if not posted_at:
        return "posted time unknown"
    if day_only:                                              # the site only says which day
        return "posted " + datetime.fromisoformat(posted_at).astimezone(LOCAL_TIME).strftime("%b %-d")
    minutes = (datetime.now(timezone.utc) - datetime.fromisoformat(posted_at)).total_seconds() / 60
    if minutes < 60:
        return f"posted {max(minutes, 0):.0f} min ago"
    if minutes < 48 * 60:
        return f"posted {minutes / 60:.0f} h ago"
    return f"posted {minutes / 1440:.0f} days ago"


TAG_COLORS = {"✅": "#1a7f37", "⚠️": "#9a6700", "🚫": "#6e7781"}


def job_card(j: dict) -> str:
    """One job as a small block of HTML."""
    e = html.escape
    tag = ""
    if j.get("sponsorship"):
        color = next((c for k, c in TAG_COLORS.items() if j["sponsorship"].startswith(k)), "#333")
        quote = f'<br><span style="color:#57606a">"{e(j["sponsorship_quote"][:300])}"</span>' \
            if j.get("sponsorship_quote") else ""
        tag = f'<div style="margin-top:4px;font-size:13px"><b style="color:{color}">{e(j["sponsorship"])}</b>{quote}</div>'
    uiuc = ""
    if int(j.get("uiuc_hires") or 0):
        uiuc = (f'<div style="margin-top:4px;font-size:13px;color:#e84a27"><b>🎓 Hired {j["uiuc_hires"]} UIUC '
                f'student{"s" if int(j["uiuc_hires"]) > 1 else ""} on CPT/OPT</b></div>')
    return (
        '<div style="padding:12px 0;border-bottom:1px solid #d0d7de">'
        f'<a href="{e(j["url"])}" style="font-size:16px;font-weight:600;color:#0969da;text-decoration:none">'
        f'{e(j["title"])}</a><br>'
        f'<span style="font-size:14px"><b>{e(j["company"])}</b> · {e(j["location"] or "location not listed")}</span><br>'
        f'<span style="font-size:13px;color:#57606a">{ago(j.get("posted_at", ""), j.get("day_only", False))}</span>'
        f'{tag}{uiuc}</div>'
    )


# %% Cell 3: build the whole email
def build_email(jobs: list[dict], overnight: bool = False) -> tuple[str, str, str]:
    """Returns (subject, html_body, plain_text_body)."""
    now_local = datetime.now(LOCAL_TIME).strftime("%-I:%M %p")
    main = [j for j in jobs if not j.get("sponsorship", "").startswith("🚫")]
    blocked = [j for j in jobs if j.get("sponsorship", "").startswith("🚫")]
    top = (main or blocked)[0]
    more = f" +{len(jobs) - 1} more" if len(jobs) > 1 else ""
    subject = f"{len(jobs)} new job{'s' if len(jobs) > 1 else ''}: {top['title']} at {top['company']}{more} ({now_local})"
    if overnight:
        subject = "Overnight: " + subject

    body = ['<div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;max-width:680px">',
            f'<p style="font-size:14px;color:#57606a">{len(jobs)} new job{"s" if len(jobs) > 1 else ""} '
            f'found at {now_local} (Central). Newest first.</p>']
    body += [job_card(j) for j in main]
    if blocked:
        body.append('<p style="margin-top:24px;font-size:14px;color:#6e7781"><b>Citizens only / security clearance</b>'
                    ' (listed so you know they exist; you probably can\'t apply)</p>')
        body += [job_card(j) for j in blocked]
    body.append('<p style="margin-top:24px;font-size:12px;color:#8c959f">Sent by your job-alert-agent. '
                '⚠️ = the post says no sponsorship. ✅ = the post says it sponsors. No tag = it doesn\'t say. '
                '🎓 = this company hired UIUC international students on CPT/OPT.</p></div>')

    text = [f"{len(jobs)} new jobs found at {now_local} (Central)\n"]
    for j in main + blocked:
        text.append(f"{j['title']} | {j['company']} | {j['location']} | {ago(j.get('posted_at', ''), j.get('day_only', False))}"
                    f"{' | ' + j['sponsorship'] if j.get('sponsorship') else ''}\n{j['url']}\n")
    return subject, "".join(body), "\n".join(text)


# %% Cell 4: send it through Gmail
def send(subject: str, html_body: str, text_body: str, sender_name: str = "Job Alert Agent") -> None:
    address = os.environ.get("GMAIL_ADDRESS")
    password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")   # Google shows it with spaces
    to = os.environ.get("EMAIL_TO") or address
    if not address or not password:
        raise SystemExit("Missing GMAIL_ADDRESS or GMAIL_APP_PASSWORD. Put them in the .env file (see the guide).")

    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, f"{sender_name} <{address}>", to
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(address, password)
        server.send_message(msg)


# %% Cell 5: run
def main() -> None:
    load_env()
    new_jobs = read_jobs(NEW_JOBS_FILE)
    pending = read_jobs(PENDING_FILE)
    testing = "--test" in sys.argv or "--preview" in sys.argv

    # Quiet hours: save the new jobs for the morning email instead of sending now
    if is_quiet_time() and not testing:
        known = {j["key"] for j in pending}
        added = [j for j in new_jobs if j.get("key") not in known]
        pending += added
        PENDING_FILE.write_text(json.dumps(pending, indent=1, ensure_ascii=False))
        print(f"Quiet hours: saved {len(added)} new jobs for the morning ({len(pending)} waiting).")
        return

    # Outside quiet hours: send anything waiting from the night together with the new jobs
    jobs, seen_keys = [], set()
    for j in pending + new_jobs:
        if j.get("key") not in seen_keys:
            seen_keys.add(j.get("key"))
            jobs.append(j)
    jobs.sort(key=lambda j: j.get("posted_at") or "", reverse=True)          # newest first
    jobs.sort(key=lambda j: j.get("sponsorship", "").startswith("🚫"))       # citizens-only at the bottom

    if "--test" in sys.argv and not jobs:          # a fake job, just to check the email arrives
        jobs = [{"title": "Test: Data Scientist", "company": "Job Alert Agent", "location": "Urbana, IL",
                 "url": "https://github.com/NISHITdp/job-alert-agent", "posted_at": datetime.now(timezone.utc).isoformat(),
                 "sponsorship": "✅ sponsors", "sponsorship_quote": "This is a test email. If you see it, sending works."}]
    if not jobs:
        PENDING_FILE.write_text("[]")
        print("No new jobs, so no email.")
        return

    subject, html_body, text_body = build_email(jobs, overnight=bool(pending))
    if "--preview" in sys.argv:
        PREVIEW_FILE.write_text(html_body)
        print(f"Preview saved to {PREVIEW_FILE} (open it in your browser). Subject would be:\n  {subject}")
        return
    send(subject, html_body, text_body)
    PENDING_FILE.write_text("[]")                      # the night's jobs are delivered: clear the waiting list
    print(f"Email sent: {subject}")


if __name__ == "__main__":
    main()
