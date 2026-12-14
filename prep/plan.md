# Interview prep plan (the writer follows this order; progress is tracked in prep/progress.json)

Target roles: Data Scientist, Data Engineer, AI / ML Engineer, Data Analyst (entry to mid level, 0 to 4 years).
NOT software-engineering interviews: no LeetCode trees/graphs, no frontend, no generic backend system design.

## The week
| Day | Content (8:30 PM PDF) | Coding (7 PM) |
|---|---|---|
| Mon | 8 topic questions (continue the current topic) + 2 resume-depth + 2 behavioral | |
| Tue | 8 topic questions (continue) + 2 resume-depth + 2 behavioral | |
| Wed | 1 full CASE STUDY (replaces the 8) + 2 resume-depth + 2 behavioral | |
| Thu | 8 topic questions (continue) + 2 resume-depth + 2 behavioral | |
| Fri | 8 topic questions (continue) + 2 resume-depth + 2 behavioral | 5 SQL + 5 Python |
| Sat | 1 full SYSTEM DESIGN (replaces the 8) + 2 resume-depth + 2 behavioral | 5 SQL + 5 Python |
| Sun | nothing new (prep.py builds the weekly review PDF by itself) | 5 SQL + 5 Python |

Topics are continuous: finish one topic fully (16 questions = 2 days) before starting the next, and pick up exactly where the last day stopped.
A topic's first day starts with a "# Topic note" (short lesson). Its second day starts with a shorter "# Topic note (continued)".

## Topic order (16 questions each). Question seeds: cover these angles, in roughly this order
1. **LLM apps & RAG in production.** ALL 16 DONE (2026-12-14 and 2026-12-15). Q1-8: wrong answers debugging, chunking, exact codes/hybrid, top-k/rerank, freshness, cost/latency, evaluation, permissions/prompt injection. Q9-16: multi-hop/comparison questions across documents (query decomposition); messy and scanned PDFs (parsing, OCR quality, BIG's Tesseract); follow-up questions in a chat ("what about Plan C?": query rewriting, chat memory); no-answer cases (abstain, retrieval score cutoff, "I don't know"); numbers questions ("total claims last quarter": text-to-SQL or a tool vs RAG, routing); many clients in one system (one index per client vs metadata filter); prompt design for grounded answers (citations, JSON output, temperature); running RAG in production (what to log, feedback loop, alerts, drift in questions).
2. **AI agents & tool calling.** agent vs fixed workflow (when NOT to use an agent); designing tools (PartSelect's 6 tools); agent stuck in a loop (max steps, stop conditions); a tool call fails or times out; guardrails + human approval for risky actions; evaluating agents (task success, step traces); cost and latency of multi-step agents; memory and state; one agent vs several; structured outputs and validation (Pydantic, retries on bad JSON); prompt injection through tool results; escalation to a human (PartSelect); planning patterns (ReAct) in plain words; tracing/observability; deterministic code vs LLM for each step; rolling out an agent safely (shadow mode).
3. **Evaluating & monitoring AI/ML.** golden test sets; LLM-as-judge done right; metrics for 14-class imbalanced classification (confusion matrix, per-class recall); picking a threshold from business cost (75% cutoff story); ranking metrics (precision@k, Spearman, NDCG); offline vs online metrics disagree; data drift vs prediction drift; regression tests for prompt changes; A/B testing two prompts; human review sampling; label noise; calibration; alerting and dashboards; cost monitoring; business vs technical metrics.
4. **Python & APIs for data/AI.** slow pandas on 5M rows (vectorize, dtypes, chunks); calling the OpenAI API for 100K records (rate limits, retries, backoff, batching, async); FastAPI service for a model; input validation with Pydantic; error handling and logging; testing with pytest and mocking an API; secrets and config; Docker basics for a Python service; idempotent scripts; timezone/datetime bugs; nested JSON to tables; caching; memory problems; reading big files (generators); packaging and environments; code review red flags in data code.
5. **ML system design & deployment.** batch vs real-time scoring; serving a model behind an API; train/serve skew; model registry and versioning; when to retrain; shadow, canary and rollback; latency budgets; containers and scaling basics; monitoring a deployed model; feature stores in plain words; cold start; leakage that only shows up in production; cost control; CI/CD for ML; reproducibility.
6. **SQL & data modeling.** fact/dimension design and grain; slowly changing dimensions (type 2); keep the latest record per key (window functions); MERGE/upsert (Sherwin story); slow query in Snowflake (pruning, clustering, partitions); late-arriving data; NULL traps; join fan-out double counting; retention/cohort query design; incremental models in dbt; data tests; event table design; one metric defined two ways; OLTP vs OLAP; deleting/correcting bad data safely; query cost.
7. **Core ML & model evaluation.** leakage (GroupKFold story); imbalanced classes; choosing a metric from the cost of errors; overfitting diagnosis; feature engineering; trees vs linear (and when simple wins); explaining a model to a non-technical boss (SHAP in plain words); threshold tuning; time-series cross-validation; missing data; calibration; baselines first; tuning cost vs gain; tiny datasets; ranking problems (variety ranking story); class definitions changing.
8. **Data pipelines.** batch vs streaming; Airflow DAG design (retries, backfills, sensors); idempotency (Sherwin batch table); CDC; upstream schema change broke the pipeline; data quality checks; late data; partitioning; when Spark is needed (50M rows question); small files problem; LLM calls inside pipelines; lineage; SLAs and alerting; cost; ELT vs ETL; backfilling 12 months safely.
9. **Statistics & A/B testing.** sample size and power in plain words; choosing primary and guardrail metrics; peeking; novelty effect; network effects; sample ratio mismatch; many metrics at once; skewed metrics (revenue) and bootstrap; when you can't A/B test (diff-in-diff, pre/post with a control); significant but tiny; metrics disagree; Simpson's paradox; explaining a p-value to a PM; confidence intervals; test ran too short.
10. **NLP & fine-tuning.** TF-IDF vs embeddings vs LLM; no labels (LLM labels then a small model); prompt vs RAG vs fine-tune; LoRA in plain words; fine-tuning data quality; multilingual text (XLM-RoBERTa story); classifying millions of texts cheaply; NER for extraction (BIG story); judging summaries (ROUGE vs humans); tokenization surprises; domain shift; picking few-shot examples; distilling to a small model; hallucinated fields in extraction; PII redaction.
After topic 10: start Round 2 from topic 1 with HARDER scenarios (more constraints, more numbers, nastier cross-questions). Before Round 2, re-order topics by what Nishit's job alerts ask for most (DE/DS/AI roles only).

## Case studies (Wednesdays, in order). Framework: Clarify, Constrain, Plan, Method, Conclude
1. A grocery delivery company throws away too many perishables but also runs out of stock. Fix it. (real case he struggled with: C3 AI)
2. Tesla is relaunching its employee referral bonus. Should it, and how do you measure if it works? (real case he struggled with)
3. A fintech app launched "get paid 2 days early". Did it increase engagement and retention?
4. A support team rolled out an AI chatbot. Did it actually reduce tickets and keep customers happy?
5. Delivery-time estimates in a food delivery app are often wrong. Improve them.
6. Checkout conversion dropped 10% last week. Find out why.
7. A bank's fraud alerts annoy customers with false positives. Fix the tradeoff.
8. Marketing wants to know which channels actually drive sign-ups and how to split next quarter's budget.
9. A seed company wants to recommend soybean varieties to farmers in a new country with little trial data.
10. A subscription app wants to test a price increase.

## System designs (Saturdays, in order). Data / ML / AI systems only
1. A RAG customer-support assistant for a bank (accounts, policies, escalation, compliance).
2. An AI agent that handles customer refund requests using tools (order lookup, refund API, human approval).
3. A pipeline that classifies and summarizes 1M support tickets a month with an LLM, with dashboards and monitoring.
4. Real-time fraud scoring for card transactions.
5. A product recommendation system for a shopping app.
6. An analytics warehouse for app events (ingestion, Snowflake, dbt, dashboards).
7. An evaluation and monitoring platform for a company's LLM features.
8. Daily demand forecasting for 10,000 stores.
9. A contract / invoice extraction pipeline with human review.
10. Model serving + features for delivery ETA predictions.

## Resume-depth questions (2 per day, in order). Use Part A/B of locked_answers.md for facts
DONE: (1) Soybean chatbot end to end, (2) why RAG not fine-tuning, (3) Sherwin pipeline tables, (4) MERGE vs INSERT.
Next: GPT-4o vs GPT-4o-mini · temperature choices · BIG 75% confidence cutoff · Dataiku vs Airflow · Sherwin preprocessing steps · Sherwin in real time instead of monthly · 50M records instead of 500K (Spark) · open-source Llama vs GPT-4o-mini · Python vs SQL/dbt for transforms · prompt structure for 14 categories (rules, format, fallback, few-shot) · confusion matrix for 14 categories · A/B test two prompt versions · GroupKFold · Spearman vs RMSE · LDA / Gensim · TF-IDF vs embeddings · BIG hybrid extraction (regex + NER + LLM) · L&T Flow Builder vs Apex · L&T 1M-record consolidation · L&T API with audit logging · PartSelect agent: tools and guardrails · Pantry Lens latency and ingredient resolution · XLM-RoBERTa for low-resource languages · rate limits at scale · schema validation · data lineage. Then repeat with harder cross-questions.
Only use facts that are in locked_answers.md. If a project has too few facts for a deep question (e.g. TransactIQ), skip it.

## Behavioral questions (2 per day, in order). Answers come from locked_answers.md (Parts A, C, D)
DONE: (1) Tell me about yourself (+ why are you looking), (2) something you built didn't work the first time, (3) walk me through your resume, (4) your Sherwin-Williams project.
Next: influence without authority · working with a non-technical team · biggest mistake · disagreeing with someone senior · critical feedback · a skeptical user of your AI tool · competing priorities · ambiguity with no playbook · learning something new fast (Dataiku) · values tested (honest midpoint) · coordinating multiple teams · your BIG Consulting project · your L&T work · how teammates describe you · how you measure if an AI tool works · what makes AI tools get adopted · documentation and handoff · a change people resisted · human-centered AI · staying current · something you taught yourself · environment that brings out your best · why this company (template) · AI ethics in operations · your Pantry Lens project · your XLM-RoBERTa research. Then repeat from the top.

## Coding sets (Fri, Sat, Sun at 7 PM): 5 SQL + 5 Python, easy to medium
SQL themes to rotate: filtering + aggregation, joins (and join traps), window functions (rank, running totals, latest row per key, lag), dates (by week/month, gaps), CTEs, conditional aggregation (CASE), dedupe, retention/cohorts, top N per group, percent of total.
Python themes to rotate: pandas on a CSV (groupby, merge, pivot, cleaning nulls/dupes/types, dates, window-like ops with rolling/shift/rank), simple feature engineering, a train/test split + a simple baseline and a metric computed with pandas/numpy (no scikit-learn on the practice page), plain Python data wrangling (dicts, lists, Counter, parsing JSON/logs), data-quality checks, a small "pipeline" function (validate, transform, dedupe). Level: Friday mostly easy, Saturday easy/medium, Sunday medium.
