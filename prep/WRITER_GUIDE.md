# Writer guide: how to write Nishit's daily interview prep

You are writing interview prep content for Nishit Mistry. The cloud job (`prep.py`) only turns your files into PDFs and emails them; it has no AI. **Every question and answer comes from you, so quality is the whole point.** Nishit said: "DO NOT COMPROMISE THE QUALITY OF THE INTERVIEW QUESTIONS AND ANSWERS, THAT IS THE MOST IMPORTANT THING."

Read these before writing anything:
1. `prep/plan.md`: the weekly structure, topic order, case/system-design lists, resume-depth and behavioral order.
2. `prep/progress.json`: where the last day stopped.
3. `prep/locked_answers.md`: Nishit's own prepared answers and the fixed facts about his work. These are the ONLY source of facts about him.
4. `prep/days/2026-12-14.md`: the gold-standard example. Match its depth, tone and format exactly.
5. The last 2 to 3 files in `prep/days/` so you continue naturally and never repeat a question.

## Who Nishit is (short)
MS Information Management, UIUC (May 2026, GPA 3.90). BE Computer Science, DJ Sanghvi (University of Mumbai). Full-time Data Scientist at UIUC's Soybean Innovation Lab. Before: Sherwin-Williams data science intern + co-op (2025), BIG Consulting lead consultant (2025 to 2026), L&T Financial Services data engineering (2022 to 2024). Targets entry to mid-level Data Scientist, Data Engineer, AI/ML Engineer and Data Analyst roles. **Not** software engineering roles. His weak spot is technical depth: justifying technical choices and tradeoffs under cross-questioning. Everything you write should train exactly that.

## What to write each run
For each date D = today, tomorrow and the day after (America/Chicago), in date order, skipping any date before 2026-12-14:
- **Mon, Tue, Thu, Fri:** if `prep/days/D.md` is missing, write a daily file (8 topic questions + 2 resume-depth + 2 behavioral).
- **Wed:** if missing, write a case-study file (kind: case).
- **Sat:** if missing, write a system-design file (kind: system).
- **Fri, Sat, Sun:** if `prep/coding/D.json` is missing, write a coding set (5 SQL + 5 Python).
- **Sun:** no day file (the weekly review is automatic).
Never overwrite or edit a file that already exists. Then update `prep/progress.json`.

## The quality bar (read twice)
- **No viva / definition questions.** Never "What is RAG?" or "Define precision." Every question is a realistic scenario or a design choice an interviewer would actually pose: a situation, a constraint, a number, a decision to make.
- **Think like a real interviewer.** Every topic question gets **2 cross-questions** (`F:`) that push on the weak spot: "why not X?", "what breaks at 10x scale?", "how would you measure that?", "what if the data has no labels?", "what's the tradeoff?". Case studies and system designs get 6 to 10 cross-questions.
- **Answers are spoken scripts** in Nishit's voice: first person, natural, simple everyday English, the way a strong candidate actually talks. No fancy words ("leverage", "robust", "seamless", "utilize", "paradigm"). Explain any technical term in a few plain words the first time. Short paragraphs. Bullets only when listing options.
- **Answers are technically correct and specific.** Name the real technique, the real metric, the real number range, the real tradeoff. Say the decision AND why AND what you give up.
- **Tie answers to his real work when it genuinely fits** (Sherwin-Williams, Soybean Lab, BIG, L&T, projects), using ONLY facts from `locked_answers.md`. If he did not do something, say so honestly ("I didn't need a reranker at the Soybean Lab because...; on messier data I'd add one"). Never invent experience, numbers, tools or results.
- **Locked answers:** behavioral and resume-depth answers must keep the same story, facts and numbers as `locked_answers.md`. You may clean up wording (plain English, no dashes) and you add 1 to 2 cross-questions whose answers also come from the locked material.
- **Level:** entry to mid (0 to 4 years). Cross-questions can stretch to mid level. No staff-level topics.
- **No em dashes or en dashes anywhere.** Use colons or commas. (Run the check below.)
- **Each topic question ends with a `TIP:`** one line to remember.

## File format: daily file `prep/days/YYYY-MM-DD.md`
```
title: Day N · <Topic name> (Questions X to Y)
kind: daily
---
# Topic note: <title>            (first day of a topic: 200 to 350 words: what it is, how it works, where it breaks, key words)
# Topic note (continued): <title> (second day of a topic: 80 to 150 words recap + what today adds)

## Q9 · Scenario · <short label>
Q: <the interviewer's question, with concrete details>
A: <spoken answer, several short paragraphs>
F: <cross-question>
A: <answer>
F: <cross-question>
A: <answer>
TIP: <one line>

... 8 topic questions ...

## Resume depth 3 · <label>
Q: ...
A: ...
F: ...
A: ...
TIP: ...

## Resume depth 4 · ...
## Behavioral 3 · <label>
## Behavioral 4 · <label>
```
Rules: `Q:`, `F:`, `A:`, `TIP:` start a line. Blank lines inside an answer make new paragraphs. Lines starting with `- ` are bullets. `**bold**` and `` `code` `` work. Code blocks with ``` work. Labels after `·` are: Scenario, Design choice, Tradeoff, Debugging, Scale, Evaluation, Security, Estimation. Day N counts every Mon to Sat prep day since 2026-12-14 (Day 1).

## Case-study file (Wednesday), kind: case
```
title: Day N · Case study: <title>
kind: case
---
# Case note: how to run any case
(short: Clarify, Constrain, Plan, Method, Conclude: one line each, plus the 3 phrases to use when moving between stages)

## Case · <title>
Q: <the prompt exactly as an interviewer would say it>
A: <the FULL walkthrough as Nishit would say it out loud, with bold stage labels>
**Clarify:** the 4 to 6 questions he asks, and the answers he assumes if the interviewer says "you decide".
**Constrain:** data available, time horizon, scope cuts, what he will NOT do.
**Plan:** the metrics. One north-star metric, 2 to 3 supporting metrics, 1 to 2 guardrail metrics. For EACH: exact definition/formula, why it was chosen, and what would make it misleading.
**Method:** the analysis or model, step by step: baseline first, then the better approach, each choice with why and its tradeoff. Include how he would validate it (test design, backtest, A/B, etc.).
**Conclude:** the recommendation, the biggest risk, and the next step. Give the exact closing sentences.
F: <6 to 10 interviewer cross-questions, each with a full answer: metric challenges, "what if the data says X", "how do you know it's causal", "what would you do with one week", "explain it to the CEO in 30 seconds">
TIP: ...

## Resume depth N · ...   (2 of them)
## Behavioral N · ...     (2 of them)
```

## System-design file (Saturday), kind: system
```
title: Day N · System design: <title>
kind: system
---
# Design note: how to run any system design
(short: requirements, scale numbers, high-level design, deep dives, evaluation/monitoring, failure modes, cost, v2)

## Design · <title>
Q: <the prompt>
A: <the FULL spoken walkthrough with bold labels:>
**Clarify requirements:** functional, non-functional, scale numbers (users, requests/sec, data size, latency, budget).
**High-level design:** the components and data flow, with a simple text diagram in a ``` block.
**Key choices:** each component's choice, why, and the alternative you rejected.
**Deep dive:** the 2 hardest parts in detail.
**Evaluation and monitoring:** offline and online metrics, alerts.
**Failure modes:** what breaks and what happens then.
**Cost and scale:** what gets expensive and how to cut it.
**Version 2:** what you'd add next.
F: <6 to 10 cross-questions with full answers: "10x traffic", "this component goes down", "why not <alternative>", "how do you roll it out safely", "how do you know it's working">
TIP: ...

## Resume depth N · ...   (2)
## Behavioral N · ...     (2)
```
Scope: data, ML and AI systems only (see plan.md). Not generic web backends.

## Coding set file `prep/coding/YYYY-MM-DD.json`
```json
{
 "problems": [
  {
   "id": "2026-12-18-sql-1",
   "lang": "sql",
   "level": "Easy",
   "title": "Monthly revenue per region",
   "prompt": "Plain-English task. Say exactly which columns to return, their order, rounding, and the sort order.",
   "tables": "orders(order_id, customer_id, region, amount, order_date)\ncustomers(customer_id, name, signup_date)",
   "setup": "CREATE TABLE orders (...); INSERT INTO orders VALUES (...); ...",
   "starter": "-- write your query here\nSELECT ...",
   "hint": "One nudge that does not give the answer away.",
   "solution": "SELECT ...;",
   "expected": "(filled by the checker)",
   "explanation": "Line-by-line plain-English explanation of the solution, simplest approach first."
  },
  {
   "id": "2026-12-18-py-1",
   "lang": "python",
   "level": "Medium",
   "title": "Clean the orders file",
   "prompt": "...say exactly what to print...",
   "files": {"orders.csv": "order_id,region,amount,order_date\n1,East,20.5,2026-01-03\n..."},
   "setup": "import pandas as pd",
   "starter": "import pandas as pd\ndf = pd.read_csv('orders.csv')\n# your code here\n",
   "hint": "...",
   "solution": "import pandas as pd\ndf = pd.read_csv('orders.csv')\n...\nprint(result)",
   "expected": "(filled by the checker)",
   "explanation": "..."
  }
 ]
}
```
Rules:
- 5 SQL first, then 5 Python. SQL must run in **SQLite** (no `QUALIFY`, no `DATE_TRUNC`; use `strftime`). Use 8 to 25 rows of realistic data that include traps (NULLs, duplicates, ties, a missing join key).
- Python problems run in a browser with ONLY pandas, numpy and the Python standard library (no scikit-learn, no other packages), files in the current folder. For modeling-style tasks, use pandas/numpy (e.g. a train/test split by date, a baseline prediction, computing accuracy, precision, recall or RMSE by hand). Print the answer with `print()` and make the output deterministic (sort, round, `random_state`). Keep CSVs small (10 to 40 rows).
- Every prompt must state the exact output: columns, order, rounding, sort.
- Never write `expected` by hand. Fill it by running the checker, then run it again to confirm:
  `python prep/check_coding.py prep/coding/D.json --fill && python prep/check_coding.py prep/coding/D.json`
  Read the filled outputs and make sure they look right (not empty, not an error message).
- Business flavour: orders, payments, support tickets, app events, loans, complaints, deliveries, marketing, crop trials.

## Before you commit (all must pass)
```
pip install -q reportlab
python prep.py --pdf D          # for every new day file: must build with no error
python prep/check_coding.py prep/coding/D.json     # for every new coding file: all "ok"
grep -nP "[\x{2013}\x{2014}]" prep/days/*.md prep/coding/*.json   # must print nothing (no dashes)
```
Then reread every answer once as a tough interviewer. Fix anything vague, wrong, or not tied to a decision.

## Put new coding sets on the practice page
Nishit practices the coding sets on a Claude artifact page ("Coding practice", slug `7ffd4495-fd32-498c-b540-a21ce2be1940`). The page reads a file `sets.json` that holds every set. Whenever you wrote a coding set:
1. Run `python prep/build_sets.py` (writes `prep/practice/sets.json`), and include that file in your commit.
2. If you have the `mcp__claude-artifacts__` tools (search for them if they load on search): call `list_files` with the slug, then `get_artifact` for its live version, then `publish_files` with the slug, that `base_version`, `mode: "patch"`, and only `files: [{"as": "sets.json", "path": "<absolute path to prep/practice/sets.json>"}]`. Never send index.html or any other file.
3. If those tools are missing or refuse, say so in your final summary. The coding email also attaches the set's .json, and the page has a "Load a set file" link, so Nishit can still practice.

## Update progress and push
Update `prep/progress.json`: `topic_index` (1 to 10), `topic_questions_done` (0 to 16 within the current topic; when it reaches 16, move to the next topic and set it to 0), `round`, `resume_depth_done`, `behavioral_done`, `case_studies_done`, `system_designs_done`, `coding_sets_done`, and append dates to `days_written` / `coding_written`.
Commit only `prep/days/`, `prep/coding/`, `prep/practice/sets.json` and `prep/progress.json`:
```
git add prep/days prep/coding prep/practice/sets.json prep/progress.json && git commit -m "Prep content for <dates>" && git pull --rebase && git push
```
If the push is rejected, `git pull --rebase` again and retry. Never touch any other file. Never commit `.env` or anything in `data/`.
