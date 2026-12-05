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
LOCAL_TIME = ZoneInfo("America/Chicago")      # times in the email are shown in Central time


def load_env() -> None:
    """Reads KEY=value lines from .env into the environment (only on your Mac; GitHub uses its secrets)."""
    env = PROJECT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


# %% Cell 2: small helpers for the email text
def ago(posted_at: str) -> str:
    """'2026-12-05T18:30:00+00:00' -> '12 min ago' / '3 h ago' / '' if unknown."""
    if not posted_at:
        return "posted time unknown"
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
    return (
        '<div style="padding:12px 0;border-bottom:1px solid #d0d7de">'
        f'<a href="{e(j["url"])}" style="font-size:16px;font-weight:600;color:#0969da;text-decoration:none">'
        f'{e(j["title"])}</a><br>'
        f'<span style="font-size:14px"><b>{e(j["company"])}</b> · {e(j["location"] or "location not listed")}</span><br>'
        f'<span style="font-size:13px;color:#57606a">{ago(j.get("posted_at", ""))}</span>'
        f'{tag}</div>'
    )


# %% Cell 3: build the whole email
def build_email(jobs: list[dict]) -> tuple[str, str, str]:
    """Returns (subject, html_body, plain_text_body)."""
    now_local = datetime.now(LOCAL_TIME).strftime("%-I:%M %p")
    main = [j for j in jobs if not j.get("sponsorship", "").startswith("🚫")]
    blocked = [j for j in jobs if j.get("sponsorship", "").startswith("🚫")]
    top = (main or blocked)[0]
    more = f" +{len(jobs) - 1} more" if len(jobs) > 1 else ""
    subject = f"{len(jobs)} new job{'s' if len(jobs) > 1 else ''}: {top['title']} at {top['company']}{more} ({now_local})"

    body = ['<div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;max-width:680px">',
            f'<p style="font-size:14px;color:#57606a">{len(jobs)} new job{"s" if len(jobs) > 1 else ""} '
            f'found at {now_local} (Central). Newest first.</p>']
    body += [job_card(j) for j in main]
    if blocked:
        body.append('<p style="margin-top:24px;font-size:14px;color:#6e7781"><b>Citizens only / security clearance</b>'
                    ' (listed so you know they exist; you probably can\'t apply)</p>')
        body += [job_card(j) for j in blocked]
    body.append('<p style="margin-top:24px;font-size:12px;color:#8c959f">Sent by your job-alert-agent. '
                '⚠️ = the post says no sponsorship. ✅ = the post says it sponsors. No tag = it doesn\'t say.</p></div>')

    text = [f"{len(jobs)} new jobs found at {now_local} (Central)\n"]
    for j in main + blocked:
        text.append(f"{j['title']} | {j['company']} | {j['location']} | {ago(j.get('posted_at', ''))}"
                    f"{' | ' + j['sponsorship'] if j.get('sponsorship') else ''}\n{j['url']}\n")
    return subject, "".join(body), "\n".join(text)


# %% Cell 4: send it through Gmail
def send(subject: str, html_body: str, text_body: str) -> None:
    address = os.environ.get("GMAIL_ADDRESS")
    password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")   # Google shows it with spaces
    to = os.environ.get("EMAIL_TO") or address
    if not address or not password:
        raise SystemExit("Missing GMAIL_ADDRESS or GMAIL_APP_PASSWORD. Put them in the .env file (see the guide).")

    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, f"Job Alert Agent <{address}>", to
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(address, password)
        server.send_message(msg)


# %% Cell 5: run
def main() -> None:
    load_env()
    jobs = json.loads(NEW_JOBS_FILE.read_text()) if NEW_JOBS_FILE.exists() else []

    if "--test" in sys.argv and not jobs:          # a fake job, just to check the email arrives
        jobs = [{"title": "Test: Data Scientist", "company": "Job Alert Agent", "location": "Urbana, IL",
                 "url": "https://github.com/NISHITdp/job-alert-agent", "posted_at": datetime.now(timezone.utc).isoformat(),
                 "sponsorship": "✅ sponsors", "sponsorship_quote": "This is a test email. If you see it, sending works."}]
    if not jobs:
        print("No new jobs, so no email.")
        return

    subject, html_body, text_body = build_email(jobs)
    if "--preview" in sys.argv:
        PREVIEW_FILE.write_text(html_body)
        print(f"Preview saved to {PREVIEW_FILE} (open it in your browser). Subject would be:\n  {subject}")
        return
    send(subject, html_body, text_body)
    print(f"Email sent: {subject}")


if __name__ == "__main__":
    main()
