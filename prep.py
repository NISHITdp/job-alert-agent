# File: prep.py — your daily interview prep, as a PDF in your inbox.
#
# What it does, in plain words (all times Central):
#   Mon to Sat, 8:30 PM : "📘 Interview prep, Day N" with that day's PDF (12 questions: 8 from the current topic,
#                         2 technical-depth questions on your resume, 2 behavioral / resume questions).
#                         Wednesday = a full case study, Saturday = a full system design.
#   Fri, Sat, Sun, 7 PM : "💻 Coding set" with 5 SQL + 5 Python problems (PDF + link to your practice page).
#   Sunday, 8:30 PM     : no new questions: one weekly PDF with every question, answer and coding solution of the week.
#
#   The questions and answers are written ahead of time (by Claude) as files in prep/days/ (one file per date) and
#   prep/coding/ (one file per coding day). This file only picks today's file, turns it into a PDF and emails it,
#   so the same question always gets the same answer and it costs nothing to run.
#
# Run it from the project folder:
#   python prep.py                         # sends whatever is due now (the cloud runs this every 5 minutes)
#   python prep.py --pdf 2026-12-14        # just build the PDF for that date into data/prep_preview/ (no email)
#   python prep.py --week 2026-12-20       # just build the weekly PDF for the week ending that Sunday

# %% Cell 1: imports and settings
import html
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from send_email import LOCAL_TIME, load_env, send

ROOT = Path(__file__).parent
DAYS_DIR = ROOT / "prep" / "days"
CODING_DIR = ROOT / "prep" / "coding"
FONTS = ROOT / "prep" / "fonts"
OUT_DIR = ROOT / "data" / "prep_preview"
STATE_FILE = ROOT / "data" / "prep_state.json"

DAILY_AT, CODING_AT = (20, 30), (19, 0)       # 8:30 PM and 7:00 PM Central
CODING_DAYS = {4, 5, 6}                       # Friday, Saturday, Sunday (Monday = 0)
PRACTICE_URL = "https://claude.ai/artifact/GofuMRkwN6uHHbZfB6DhfM"   # your coding practice page
START_DATE = date(2026, 12, 14)               # first prep email: Monday, December 14

# Carlito = a free font that looks and measures the same as Calibri (Calibri itself can't be shared in a public repo)
pdfmetrics.registerFont(TTFont("Sans", str(FONTS / "Carlito-Regular.ttf")))
pdfmetrics.registerFont(TTFont("Sans-Bold", str(FONTS / "Carlito-Bold.ttf")))
pdfmetrics.registerFont(TTFont("Sans-Italic", str(FONTS / "Carlito-Italic.ttf")))
pdfmetrics.registerFont(TTFont("Sans-BoldItalic", str(FONTS / "Carlito-BoldItalic.ttf")))
pdfmetrics.registerFont(TTFont("Mono", str(FONTS / "DejaVuSansMono.ttf")))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans-Italic", boldItalic="Sans-BoldItalic")

INK, MUTED, BLUE, SOFT = colors.HexColor("#1f2328"), colors.HexColor("#57606a"), colors.HexColor("#0969da"), \
    colors.HexColor("#f6f8fa")
S = {
    "title": ParagraphStyle("title", fontName="Sans-Bold", fontSize=19, leading=24.5, textColor=INK, spaceAfter=4),
    "sub": ParagraphStyle("sub", fontName="Sans", fontSize=11, leading=15.5, textColor=MUTED, spaceAfter=10),
    "h1": ParagraphStyle("h1", fontName="Sans-Bold", fontSize=15, leading=19.5, textColor=INK, spaceBefore=10,
                         spaceAfter=6),
    "h2": ParagraphStyle("h2", fontName="Sans-Bold", fontSize=12.5, leading=16.5, textColor=BLUE, spaceBefore=12,
                         spaceAfter=4),
    "body": ParagraphStyle("body", fontName="Sans", fontSize=11.5, leading=16.5, textColor=INK, spaceAfter=6,
                           alignment=TA_LEFT),
    "q": ParagraphStyle("q", fontName="Sans-Bold", fontSize=11.5, leading=16.5, textColor=INK, spaceBefore=4,
                        spaceAfter=3),
    "f": ParagraphStyle("f", fontName="Sans-Bold", fontSize=11.5, leading=16.5, textColor=INK, spaceBefore=6,
                        spaceAfter=3, leftIndent=12),
    "a": ParagraphStyle("a", fontName="Sans", fontSize=11.5, leading=17, textColor=INK, spaceAfter=5,
                        leftIndent=12),
    "bullet": ParagraphStyle("bullet", fontName="Sans", fontSize=11.5, leading=16.5, textColor=INK, leftIndent=24,
                             bulletIndent=12, spaceAfter=2),
    "tip": ParagraphStyle("tip", fontName="Sans-Italic", fontSize=10.5, leading=15, textColor=MUTED, leftIndent=12,
                          spaceBefore=2, spaceAfter=8),
    "list": ParagraphStyle("list", fontName="Sans", fontSize=11.5, leading=16.5, textColor=INK, leftIndent=14,
                           spaceAfter=2),
    "code": ParagraphStyle("code", fontName="Mono", fontSize=9.8, leading=13, textColor=INK, leftIndent=12,
                           backColor=SOFT, borderPadding=6, spaceBefore=4, spaceAfter=8),
}


# %% Cell 2: read a day file
# Format of prep/days/YYYY-MM-DD.md:
#   title: Day 1 · LLM apps & RAG in production (Questions 1 to 8)
#   kind: daily            (daily / case / system)
#   ---
#   # Topic note: ...      (optional: short learning note, plain paragraphs and "- " bullets)
#   ## Q1 · Scenario · Debugging wrong answers
#   Q: the interviewer's question
#   A: your answer (more lines / paragraphs until the next marker)
#   F: a cross-question
#   A: your answer
#   TIP: one line to remember
def read_day(path: Path) -> dict:
    head, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
    meta = dict(line.split(":", 1) for line in head.strip().splitlines() if ":" in line)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    blocks, current = [], None
    for raw in body.splitlines():
        line = raw.rstrip()
        if line.startswith("# ") and not line.startswith("## "):
            current = {"kind": "note", "title": line[2:].strip(), "items": []}
            blocks.append(current)
            continue
        if line.startswith("## "):
            current = {"kind": "question", "title": line[3:].strip(), "items": []}
            blocks.append(current)
            continue
        if current is None:
            continue
        m = re.match(r"^(Q|F|A|TIP):\s?(.*)$", line)
        if m:
            current["items"].append([m.group(1), m.group(2)])
        elif current["items"] and current["kind"] == "question":
            current["items"][-1][1] += "\n" + line
        else:
            current["items"].append(["TEXT", line])
    return {"meta": meta, "blocks": blocks, "date": path.stem}


# %% Cell 3: text -> PDF pieces
def inline(text: str) -> str:
    """Escape for the PDF and turn **bold** and `code` into PDF markup."""
    t = html.escape(text, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`([^`]+)`", r'<font face="Mono" size="9.5">\1</font>', t)
    return t


def paragraphs(text: str, style: str) -> list:
    """Split a text into paragraphs, bullet lists and ``` code blocks."""
    out, code, buf = [], None, []
    for line in text.strip("\n").split("\n"):
        if line.strip().startswith("```"):
            if code is None:
                if buf:
                    out.append(Paragraph(inline(" ".join(buf)), S[style]))
                    buf = []
                code = []
            else:
                out.append(Preformatted("\n".join(code), S["code"]))
                code = None
            continue
        if code is not None:
            code.append(line)
        elif line.strip().startswith(("- ", "• ")):
            if buf:
                out.append(Paragraph(inline(" ".join(buf)), S[style]))
                buf = []
            out.append(Paragraph(inline(line.strip()[2:]), S["bullet"], bulletText="•"))
        elif not line.strip():
            if buf:
                out.append(Paragraph(inline(" ".join(buf)), S[style]))
                buf = []
        else:
            buf.append(line.strip())
    if buf:
        out.append(Paragraph(inline(" ".join(buf)), S[style]))
    if code:
        out.append(Preformatted("\n".join(code), S["code"]))
    return out


def day_story(day: dict, with_cover: bool = True) -> list:
    meta, story = day["meta"], []
    when = datetime.strptime(day["date"], "%Y-%m-%d").strftime("%A, %B %-d")
    if with_cover:
        story += [Paragraph(inline(meta.get("title", "Interview prep")), S["title"]),
                  Paragraph(f"{when} · Answer each question out loud first, then check the answer.", S["sub"])]
    else:
        story += [Paragraph(inline(meta.get("title", "")), S["h1"]), Paragraph(when, S["sub"])]
    notes = [b for b in day["blocks"] if b["kind"] == "note"]
    questions = [b for b in day["blocks"] if b["kind"] == "question"]
    for note in notes:
        story.append(Paragraph(inline(note["title"]), S["h1"]))
        story += paragraphs("\n".join(t for _, t in note["items"]), "body")
    if questions and with_cover:                                 # 1) questions only: try them first
        story.append(Paragraph("Questions: say your answer out loud before you look", S["h1"]))
        for b in questions:
            asks = [t for k, t in b["items"] if k in ("Q", "F")]
            lines = [f"<b>{inline(b['title'])}</b>"] + [
                ("" if i == 0 else "→ ") + inline(" ".join(a.split())) for i, a in enumerate(asks)]
            story.append(Paragraph("<br/>".join(lines), S["list"]))
            story.append(Spacer(1, 6))
        story.append(PageBreak())
    story.append(Paragraph("Answers" if with_cover else "Questions and answers", S["h1"]))
    for b in questions:                                          # 2) the answers
        story.append(Paragraph(inline(b["title"]), S["h2"]))
        for kind, text in b["items"]:
            if kind == "Q":
                story.append(Paragraph(inline(" ".join(text.split())), S["q"]))
            elif kind == "F":
                story.append(Paragraph("→ " + inline(" ".join(text.split())), S["f"]))
            elif kind == "A":
                story += paragraphs(text, "a")
            elif kind == "TIP":
                story.append(Paragraph("Remember: " + inline(" ".join(text.split())), S["tip"]))
            elif text.strip():
                story += paragraphs(text, "a")
    return story


def coding_story(day: dict, solutions: bool) -> list:
    when = datetime.strptime(day["date"], "%Y-%m-%d").strftime("%A, %B %-d")
    story = [Paragraph(f"Coding set · {when}", S["title"] if not solutions else S["h1"]),
             Paragraph(f"{len(day['problems'])} problems · solve them on your practice page"
                       + (f": {PRACTICE_URL}" if PRACTICE_URL and not solutions else ""), S["sub"])]
    for i, p in enumerate(day["problems"], 1):
        block = [Paragraph(inline(f"{i}. [{p['lang'].upper()} · {p['level']}] {p['title']}"), S["h2"])]
        block += paragraphs(p["prompt"], "body")
        if p.get("tables"):
            block.append(Preformatted(p["tables"], S["code"]))
        if p.get("expected"):
            block.append(Paragraph("Expected output:", S["q"]))
            block.append(Preformatted(p["expected"], S["code"]))
        if solutions:
            block.append(Paragraph("Solution:", S["q"]))
            block.append(Preformatted(p["solution"], S["code"]))
            if p.get("explanation"):
                block += paragraphs(p["explanation"], "a")
        story.append(KeepTogether(block[:3]))
        story += block[3:]
    return story


def build_pdf(story: list, out: Path, footer: str) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)

    def page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Sans", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(0.8 * inch, 0.5 * inch, footer)
        canvas.drawRightString(LETTER[0] - 0.8 * inch, 0.5 * inch, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(out), pagesize=LETTER, leftMargin=0.8 * inch, rightMargin=0.8 * inch,
                            topMargin=0.75 * inch, bottomMargin=0.8 * inch, title=footer, author="Interview prep agent")
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return out


# %% Cell 4: what's due today
def load_state() -> dict:
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {"sent": {}}


def day_file(d: date) -> Path:
    return DAYS_DIR / f"{d.isoformat()}.md"


def coding_file(d: date) -> Path:
    return CODING_DIR / f"{d.isoformat()}.json"


def read_coding(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["date"] = path.stem
    return data


def daily_pdf(d: date) -> Path:
    day = read_day(day_file(d))
    return build_pdf(day_story(day), OUT_DIR / f"Interview_prep_{d.isoformat()}.pdf",
                     f"Interview prep · {day['meta'].get('title', '')}")


def coding_pdf(d: date) -> Path:
    data = read_coding(coding_file(d))
    return build_pdf(coding_story(data, solutions=False), OUT_DIR / f"Coding_set_{d.isoformat()}.pdf",
                     f"Coding set · {d.isoformat()}")


def weekly_pdf(sunday: date) -> Path:
    monday = sunday - timedelta(days=6)
    story = [Paragraph(f"Week of {monday.strftime('%B %-d')}: everything you practiced", S["title"]),
             Paragraph("All questions with answers, then every coding problem with its solution.", S["sub"])]
    trends = ROOT / "data" / "skill_trends.json"
    if trends.exists():
        t = json.loads(trends.read_text())
        rows = [["Skill asked in your jobs this week", "Share of jobs"]] + \
               [[k, f"{v}%"] for k, v in list(t.get("shares", {}).items())[:12]]
        table = Table(rows, colWidths=[3.6 * inch, 1.4 * inch])
        table.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Sans", 9.5), ("FONT", (0, 0), (-1, 0), "Sans-Bold", 9.5),
                                   ("BACKGROUND", (0, 0), (-1, 0), SOFT), ("GRID", (0, 0), (-1, -1), 0.3, MUTED)]))
        story += [table, Spacer(1, 10)]
    for i in range(6):
        d = monday + timedelta(days=i)
        if day_file(d).exists():
            story += day_story(read_day(day_file(d)), with_cover=False) + [PageBreak()]
    for i in range(7):
        d = monday + timedelta(days=i)
        if coding_file(d).exists():
            story += coding_story(read_coding(coding_file(d)), solutions=True) + [PageBreak()]
    return build_pdf(story, OUT_DIR / f"Weekly_review_{sunday.isoformat()}.pdf",
                     f"Weekly review · week of {monday.isoformat()}")


def email_body(lines: list[str]) -> tuple[str, str]:
    body = ('<meta charset="utf-8"><div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;'
            'max-width:640px;font-size:15px;line-height:1.5">' + "".join(f"<p>{l}</p>" for l in lines) + "</div>")
    return body, "\n\n".join(re.sub(r"<[^>]+>", "", l) for l in lines)


def run() -> None:
    load_env()
    now = datetime.now(LOCAL_TIME)
    today, hm, wd = now.date(), (now.hour, now.minute), now.weekday()
    if today < START_DATE:
        print(f"Interview prep starts {START_DATE}.")
        return
    state = load_state()
    sent = state["sent"]
    key = today.isoformat()

    # Coding set: Fri / Sat / Sun at 7 PM
    if wd in CODING_DAYS and hm >= CODING_AT and f"coding:{key}" not in sent and coding_file(today).exists():
        data = read_coding(coding_file(today))
        sql = sum(1 for p in data["problems"] if p["lang"] == "sql")
        body, text = email_body([
            f"<b>{len(data['problems'])} problems today:</b> {sql} SQL + {len(data['problems']) - sql} Python, "
            "easy to medium. The PDF has the problems (no solutions).",
            (f'Solve them on your practice page: <a href="{PRACTICE_URL}">{PRACTICE_URL}</a>' if PRACTICE_URL else
             "Solve them on your practice page in Claude."),
            "If today's set isn't on the page yet, use the page's \"Load a set file\" link with the .json file attached here.",
            "Solutions come in Sunday's weekly PDF."])
        send(f"💻 Coding set for {now.strftime('%a %b %-d')}: {sql} SQL + {len(data['problems']) - sql} Python",
             body, text, sender_name="Interview Prep", attachments=[coding_pdf(today), coding_file(today)])
        sent[f"coding:{key}"] = now.isoformat(timespec="seconds")
        print("Coding set sent.")

    # Daily questions: Mon to Sat at 8:30 PM. Sunday: the weekly review instead.
    if hm >= DAILY_AT and f"daily:{key}" not in sent:
        week = [today - timedelta(days=i) for i in range(7)]
        if wd == 6 and not any(day_file(d).exists() or coding_file(d).exists() for d in week):
            print("Nothing from this week to review.")
        elif wd == 6:
            pdf = weekly_pdf(today)
            body, text = email_body([
                "<b>Your weekly review is attached:</b> every question and answer from Monday to Saturday, the case "
                "study, the system design, and every coding problem with its solution.",
                "No new questions tonight. Skim the ones you marked shaky, then rest."])
            send(f"🗂️ Weekly review: week of {(today - timedelta(days=6)).strftime('%b %-d')}", body, text,
                 sender_name="Interview Prep", attachments=[pdf])
            sent[f"daily:{key}"] = now.isoformat(timespec="seconds")
            print("Weekly review sent.")
        elif day_file(today).exists():
            day = read_day(day_file(today))
            n = sum(1 for b in day["blocks"] if b["kind"] == "question")
            body, text = email_body([
                f"<b>{html.escape(day['meta'].get('title', ''))}</b>",
                f"{n} questions in the PDF. Read the questions page first and answer each one <b>out loud</b> "
                "before you look at the answer. That is the whole trick.",
                "Tomorrow continues exactly where today stops."])
            send(f"📘 Interview prep: {day['meta'].get('title', '')}", body, text, sender_name="Interview Prep",
                 attachments=[daily_pdf(today)])
            sent[f"daily:{key}"] = now.isoformat(timespec="seconds")
            print("Daily prep sent.")
        else:
            print(f"No prep file for {key} yet (prep/days/{key}.md).")

    STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True))


if __name__ == "__main__":
    if "--pdf" in sys.argv:
        print(daily_pdf(date.fromisoformat(sys.argv[sys.argv.index("--pdf") + 1])))
    elif "--week" in sys.argv:
        print(weekly_pdf(date.fromisoformat(sys.argv[sys.argv.index("--week") + 1])))
    elif "--send" in sys.argv:                  # test: email that day's PDF now, without marking it as sent
        load_env()
        d = date.fromisoformat(sys.argv[sys.argv.index("--send") + 1])
        day = read_day(day_file(d))
        body, text = email_body([f"<b>{html.escape(day['meta'].get('title', ''))}</b>", "Test send."])
        send(f"📘 Interview prep (test): {day['meta'].get('title', '')}", body, text, sender_name="Interview Prep",
             attachments=[daily_pdf(d)])
        print("Test email sent.")
    elif "--coding" in sys.argv:
        print(coding_pdf(date.fromisoformat(sys.argv[sys.argv.index("--coding") + 1])))
    else:
        run()
