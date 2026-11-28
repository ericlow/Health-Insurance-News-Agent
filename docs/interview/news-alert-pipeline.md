# Interview Story: News Alert Pipeline — Model Selection by Task

## Context

This is one of three interview stories for a health care company technical interview. The project is a multi-agent health insurance intelligence system built on AWS Lambda. It monitors insurer-provider relationship changes (acquisitions, network exits, TPA switches) and delivers alerts via Discord.

The interviewer wants to assess technical competency in AI system design. This story focuses on the **news alert pipeline** — a three-stage funnel that uses different models for different tasks, deliberately matched to the complexity and cost of each stage.

---

## The Story

The pipeline ingests articles from 14 health industry sources every day. Most are noise. The job is to surface the handful that signal a real relationship change — a provider exiting a network, an insurer acquiring a competitor, a large employer switching its TPA. The design question was: how do you run LLM classification at scale without burning your API budget on articles that are obviously irrelevant?

The answer is a funnel. Three stages, each only processing what survived the previous one, with model complexity matched to what each stage actually requires.

---

## The Three Stages

**Stage 1 — Title triage (Haiku)**
Screen the headline only. The model returns a JSON object: flag (`yes`, `uncertain`, `no`), confidence score, geographic scope, and the reason code from a numbered list of 16 signal types. If the title is clearly irrelevant — "Q3 earnings beat estimates" — the article is eliminated without ever reading the body. Most articles die here.

**Stage 2 — Full article triage (Haiku)**
Only articles that survived the title screen reach this stage. The model reads the full article body (first 2,000 characters) and produces the same classification plus a two-sentence plain-English summary. Articles flagged `no` are discarded. Articles flagged `yes` or `uncertain` advance.

**Stage 3 — Briefing (Sonnet)**
Only flagged articles reach Sonnet. It produces a structured four-field briefing: what happened, who the key entities are, the impact in concrete numbers, and why it matters strategically. This is the output that reaches the analyst.

---

## Why This Model Cascade

Triage is a classification task with a constrained output format — a JSON object with an enum field. That is firmly within Haiku's capabilities. Using Sonnet or Opus for title classification would be 10-30x more expensive with no quality gain on a yes/no decision.

Sonnet is reserved for the briefing because that task is qualitatively different — it requires entity extraction, quantitative impact assessment, and a strategic "why it matters" judgment. Those are reasoning tasks where the more capable model earns its cost.

The result: the vast majority of API spend goes to articles that actually matter. Haiku handles the volume; Sonnet handles the value.

---

## Design Choices Worth Explaining

**"When in doubt, FLAG IT."**
The triage prompt is explicitly biased toward false positives. A missed hit can't be recovered — the analyst never sees it. A false positive costs the analyst five seconds to dismiss. That asymmetry is built directly into the prompt instruction and into the threshold: both `yes` and `uncertain` advance to Stage 3.

**Structured JSON output at every stage.**
Every LLM call returns a constrained JSON schema, not prose. The model is told exactly which fields to return and what values are valid. This makes the pipeline deterministic to parse and makes prompt failures easy to detect — a malformed JSON response is caught and logged, not silently treated as a dismissal.

**The model is recorded in the database.**
Both the triage results table and the briefings table store the model that produced them. This is not vanity — it means you can run a model upgrade, compare outputs for the same articles side by side, and measure regression or improvement before committing to the new model in production.

**Two-sentence summary at Stage 2, not Stage 3.**
The triage summary is intentionally brief and written at Stage 2, not in the Sonnet briefing pass. It serves as a human-readable audit trail for why an article was flagged — separate from the structured briefing. If the briefing looks odd, you can check whether the triage summary already showed the article was marginal.

---

## Key Question: Why not just run everything through Sonnet?

> "Cost, mostly. We're ingesting from 14 sources on a daily schedule. On a heavy news day that might be 200 articles. Running all 200 through Sonnet for classification would cost roughly 10x more than running them through Haiku. And Haiku is genuinely sufficient for a binary classification task on a news headline — it's not a hard reasoning problem, it's pattern matching against a list of 16 signal types. Sonnet's reasoning depth only pays off at Stage 3, where the task is actually complex. Matching model capability to task complexity is the discipline — using the biggest model everywhere is expensive and lazy."

---

## Key Question: How do you know Haiku isn't missing things Sonnet would catch?

> "The triage prompt is calibrated to prefer false positives. The confidence score and the `uncertain` bucket exist precisely for borderline cases — if Haiku isn't sure, the article advances. The real risk is a definitive `no` on something that should have been flagged. To check that, you periodically pull a sample of `no`-flagged articles and review them manually, or run a subset through Sonnet and compare. The model field in the database makes that comparison straightforward — you can audit by model version without rebuilding history."

---

## Practice Questions

1. Walk me through how an article moves through the pipeline from ingestion to analyst alert.
2. Why use two separate Haiku calls instead of one call with the full article?
3. How did you decide where to put the model upgrade — at triage or at briefing?
4. What happens when Haiku returns malformed JSON?
5. Why not use Sonnet for everything?
6. How do you know Haiku isn't missing signals that Sonnet would catch?
7. What does the confidence score buy you?
8. How would you evaluate whether a model upgrade to the triage stage actually improved results?
9. What would you add to this pipeline if the analyst needed real-time alerts instead of daily batch?
10. How do you handle duplicate articles from different sources covering the same story?
