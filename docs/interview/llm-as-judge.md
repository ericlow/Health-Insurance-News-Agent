# Interview Story: LLM as a Judge

## Context

This is one of two interview stories for a health care company technical interview. The project is a multi-agent health insurance intelligence system built on AWS Lambda. It monitors insurer-provider relationship changes (acquisitions, network exits, TPA switches) and delivers analysis via Discord.

The interviewer wants to assess technical competency in AI system design. This story focuses on the **LLM as a judge pattern** — using a second independent LLM invocation to verify and correct the first.

---

## The Story

The core problem with a single LLM pass on high-stakes analysis is that the model is motivated to be coherent, not correct. It will confidently cite numbers it inferred rather than verified, and it can't catch its own blind spots. The judge pattern addresses this by running a second independent LLM invocation — same model, completely different system prompt — whose only job is to disprove the first one.

---

## How It Works

The analyst agent produces a draft analysis after a multi-step research loop. Before that draft ever reaches the user, a fact-checker runs with a clean message history — it does not inherit the analyst's conversation, so it has no stake in the conclusions being right.

The system prompt is explicitly adversarial:

> "You did not write this analysis and have no stake in it being correct. Your job is to disprove it."

The judge receives the draft and the analyst's source URLs, then runs its own tool loop — the same web search and URL fetch tools — looking for contradicting evidence. It posts structured results to a separate Discord thread so the user can audit what was checked. Output format is rigid: ✓, ✗, or ⚠ per claim, then a corrected analysis with only the specific wrong words changed.

A third LLM call handles citation insertion: it takes the corrected analysis and the fetched URLs and inserts inline citation numbers. This is also a judge pattern — a bounded, verifiable task delegated to a separate LLM call.

---

## Design Choices

**Why a separate message history?**
If you pass the judge the full analyst conversation, it anchors to the same reasoning chain. Isolation is the point — the judge needs to start from the claim, not the reasoning that produced it.

**Why structured output format from the judge?**
The judge's output feeds a downstream citation step. Structured output from LLMs is only reliable when enforced at the prompt level with exact format examples. The ✓/✗/⚠ format makes the judge's reasoning auditable without parsing prose.

**Why a third LLM call for citations?**
Delegating narrow, verifiable tasks to separate LLM calls — rather than doing everything in one pass — is the core principle. Citation insertion is checkable: did it put a (2) next to the claim that came from source 2? That's something you can verify programmatically.

---

## Key Question: How do you know the judge is actually independent and not just agreeing with the analyst?

Two mechanisms.

First, isolation — the judge gets no conversation history, only the claim and the URLs. Second, the adversarial framing in the system prompt is explicit: "your job is to disprove it." Research on LLM evaluation shows that neutral prompts produce much higher agreement rates than explicitly adversarial ones. You're not just running the same model twice; you're running it in a fundamentally different mode.

The audit trail in the Discord thread is how you verify it's actually working — if the judge posts nothing but checkmarks, that's a signal the prompt needs tuning, not a sign the analysis is perfect.

---

## Practice Questions

Use these to drill the story:

1. What is the LLM as a judge pattern and why did you use it?
2. Why not just ask the same model to review its own output in the same conversation?
3. How do you enforce structured output from the judge?
4. What happens if the judge disagrees with a claim but can't find a source to back up the correction?
5. How does the citation step work and why is it a separate LLM call?
6. How do you know the fact-checker is doing real verification and not hallucinating checkmarks?
7. What would you change about this design if accuracy requirements were higher?
8. How does this pattern relate to RLHF or constitutional AI?
