# Building a Research Agent You Can Trust: Hallucination-Reduction Playbook

Nov 27, 2026 · @eric

**How to read this doc.** Each section ends with an *Evidence check* that sorts its content into four kinds. Trust them differently.

| Label | Meaning | How much to trust it |
| --- | --- | --- |
| **Published** | Stated in a cited paper, official doc or measured study | Read the source before building on it; numbers came mostly from abstracts and summaries |
| **Standard practice** | Textbook statistics or common engineering practice (confidence intervals, holdout sets, logging) | Safe default, not specific to hallucination research |
| **Recommendation** | Claude's judgment, combining published ideas into a design | Plausible, but not tested as described. Validate it with your own test suite |
| **Illustration** | An invented example to explain an idea | Not a fact about any real paper or compound |

## Bottom line

You are right not to trust an AI research agent out of the box, and no single technique fixes this. What works is treating every sentence of a report as an unverified claim until a separate, mechanical check proves it is backed by a source you actually retrieved. Reliability comes from the pipeline around the model, not from the model.

The working pattern in 2026 has five layers, each catching what the previous one misses:

1. **Control the sources.** Retrieve fewer, better documents and keep them as the only allowed evidence.
2. **Constrain generation.** Quote first, cite every claim to an exact span, and let the model say "not found".
3. **Verify independently.** Split the draft into atomic claims and check each one against its cited span with a different model or a dedicated checker.
4. **Measure uncertainty.** Sample the same question several times; disagreement flags likely fabrication.
5. **Design the agent for provenance.** Keep a ledger linking every claim to its evidence, and stop errors from compounding across steps.

Around all five sits an evaluation suite you own, so you know your actual error rate instead of hoping. The aim is not zero hallucinations. The aim is that none reaches the reader unflagged.

*Evidence check.* **Recommendation:** grouping the techniques into five layers is my organisation; each technique inside a layer is sourced in its own section.

## Why research agents hallucinate

The most dangerous error in a research report is not a fake link. It is a real, working, relevant link next to a claim the source does not actually make. A May 2026 study of deep research agents found frontier models kept links valid more than 94% of the time, yet only 39–77% of cited facts were actually supported by the source ([Onweller et al., 2026](https://arxiv.org/html/2605.06635)). Your checks must target claim support, not link validity.

| Failure type | What it looks like | Measured scale |
| --- | --- | --- |
| Statement hallucination | Real source, but the claim drifts from what it says (wrong number, overgeneralised, merged from two sources) | Up to about half of attributed facts unsupported in deep research reports ([Onweller](https://arxiv.org/html/2605.06635)) |
| Fabricated citation | URL, DOI or paper that never existed | 3–13% of citation URLs; deep research agents worst ([Rao et al., 2026](https://arxiv.org/abs/2604.03173)) |
| Confabulation from memory | Model fills a gap with a plausible guess instead of searching or abstaining | Driven by training and evals that reward guessing over abstaining ([OpenAI, 2025](https://openai.com/index/why-language-models-hallucinate/)) |
| Propagation | An early wrong intermediate fact (query plan, summary) is carried into the final report | Named a root cause in DeepHalluBench; no tested agent was robust ([Zhan et al., 2026](https://arxiv.org/abs/2601.22984)) |
| Faithfulness slip in summarising | Detail added that the supplied document never stated | 1.8–24.2% of summaries across 109 models on Vectara's leaderboard ([TestMu summary of Vectara, Oct 2026](https://www.testmuai.com/learning-hub/ai-hallucination-rate/)) |
| Bad source in, bad claim out | Retrieval surfaces an outdated or wrong page and the model faithfully repeats it | RAG retrieves, it does not fact-check ([Progress](https://www.progress.com/blogs/how-retrieval-improves-accuracy-reduces-hallucination-ai)) |

**How each failure is mitigated.** Only fabricated citations can be engineered down to near zero. The others can be reduced and flagged, not eliminated, so the last column says what you still need to watch.

| Failure type | Main defences (section) | What still gets through |
| --- | --- | --- |
| Statement hallucination | Quote-first and span-level citations ([Layer 2](#mn3kss3tjpt.4837)); check every atomic claim against its cited span ([Layer 3](#mn3kss3tjpt.6590)); every number must appear in its span ([Chemistry checks](#mn3kss3tjpt.11994)) | Partial support: right fact, wrong qualifier (isolated vs reaction yield). Checkers miss some of these, so route material claims to you |
| Fabricated citation | Let the writer cite only IDs of documents actually retrieved and stored, never free-text URLs ([Layer 1](#mn3kss3tjpt.3232)); resolve every DOI and URL and match metadata ([Layer 3](#mn3kss3tjpt.6590)) | Close to nothing, if citations can only point at stored snapshots. A real paper cited for the wrong claim is then a statement hallucination, caught above |
| Confabulation from memory | Restrict evidence to supplied sources and allow "insufficient evidence" ([Layer 2](#mn3kss3tjpt.4837)); reject uncited claims in code ([Layer 5](#mn3kss3tjpt.10226)); sampling agreement flags guesses ([Layer 4](#mn3kss3tjpt.8990)) | A memory claim dressed with a loosely related citation. The span check in Layer 3 is what catches it |
| Propagation | Fresh context per sub-task, pass quotes not summaries, verify at each hand-off, restart rather than correct ([Layer 5](#mn3kss3tjpt.10226)) | Errors in the research plan itself (wrong question asked). Visible only in logged trajectories |
| Faithfulness slip in summarising | Quote-first, low temperature ([Layer 2](#mn3kss3tjpt.4837)); whole-summary score plus claim checks ([Layer 3](#mn3kss3tjpt.6590)) | Subtle emphasis shifts that are technically supported. Hard to measure automatically |
| Bad source in, bad claim out | Source allow-list and trust tiers ([Layer 1](#mn3kss3tjpt.3232)); database cross-checks for properties ([Chemistry checks](#mn3kss3tjpt.11994)); surface conflicts between sources ([Report design](#mn3kss3tjpt.15651)) | **The verifier cannot catch this one.** Every check above tests faithfulness to the source, not whether the source is right. Only source quality, cross-source agreement and your own expertise defend against it |

Measure each row separately with your test suite ([Measuring it](#mn3kss3tjpt.13611)): planted-error tests target statement hallucinations, bait prompts target fabricated citations, unanswerable questions target confabulation, and long-run tests target propagation.

*Evidence check for this table.* **Published:** the individual defences, as cited in their sections. **Recommendation:** matching defences to failure types, the residual-risk column, and restricting citations to stored snapshot IDs. That last one is a design choice that makes fake URLs structurally impossible; I haven't seen it evaluated as such.

Two findings should shape your design. First, more searching made things worse: as tool calls rose from 2 to 150, fact-check accuracy fell about 42% on average, with Claude Opus 4.6 dropping from 80% to 58% ([Onweller](https://arxiv.org/html/2605.06635)). Second, most RAG failures come from retrieval gaps and noisy context, so prompt wording alone rarely fixes them ([Splunk](https://www.splunk.com/en_us/blog/artificial-intelligence/rag-hallucination-reduction.html)).

*Evidence check.* **Published:** every rate and finding in this section. Caveat: the Vectara range comes through a third-party summary site, not Vectara directly, and the Onweller accuracy figures were produced by LLM judges calibrated on 50–100 manual reviews.

## Layer 1 – Retrieval and source control

The model can only be faithful to what you hand it, so most reliability is won or lost before generation. Make the evidence set small, high-quality and frozen.

- **Allow-list sources by tier.** For chemistry: primary literature (DOI-resolvable), PubChem, NIST WebBook, Reaxys/SciFinder if licensed, and regulatory sheets. Tag each source with a trust tier and let the report show it. Block content farms and SEO aggregators.
- **Snapshot everything you cite.** Store the retrieved text, URL, retrieval time and a content hash. Verification and audits then run against what the model actually saw, not a page that changed later.
- **Chunk on meaning, not size.** Poor chunk boundaries separate a fact from its qualifier, so retrieval misses context ([Geekflare](https://geekflare.com/guides/ways-to-reduce-hallucinations-in-rag/)). For papers, chunk by section and keep tables, units and figure captions with their text.
- **Rewrite queries, then rerank.** Strong pipelines improve the input with query rewriting and sharpen context with reranking before generation ([Splunk](https://www.splunk.com/en_us/blog/artificial-intelligence/rag-hallucination-reduction.html)). Pass the top few reranked passages, not the top fifty.
- **Prefer depth over breadth.** Read fewer sources fully rather than skimming many; the 2026 citation study recommends exactly this ([Onweller](https://arxiv.org/html/2605.06635)). Put a hard budget on search calls and documents per question.
- **Use structured sources for structured facts.** A boiling point, CAS number or molecular weight should come from a database API call, never from prose retrieval or model memory.
- **Detect retrieval failure explicitly.** If no passage clears a relevance threshold, the agent reports "insufficient evidence" instead of generating.

*Evidence check.* **Published:** chunking on meaning, query rewriting and reranking, preferring depth over breadth. **Standard practice:** snapshotting with a content hash. **Recommendation:** trust tiers for sources, database lookups for structured facts, and a hard relevance threshold that triggers "insufficient evidence".

## Layer 2 – Constrained generation

Once the evidence is set, force the writer model to stay inside it and make every claim traceable to an exact span.

1. **Quote first, then write.** Have the model extract word-for-word quotes relevant to the question, then write only from those quotes. Anthropic recommends this for long documents (over 20k tokens) and pairs it with an instruction to base analysis only on the extracted quotes ([Anthropic docs](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)).
2. **Use native span-level citations.** Claude's Citations API chunks supplied PDFs and text into sentences and returns references to the exact passages used ([Anthropic](https://anthropic.com/news/introducing-citations-api)). Anthropic reported up to 15% better recall accuracy than custom implementations ([Maginative](https://www.maginative.com/article/anthropic-launches-citations-api-for-more-trustworthy-responses-from-claude/)). Because cited text comes back as structured data, your code can check it rather than parse prose.
3. **Give explicit permission to abstain.** Tell the model to say "I don't have enough information" when evidence is missing; this is Anthropic's first-listed technique ([Anthropic docs](https://docs.anthropic.com/en/docs/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)). OpenAI's research explains why it matters: accuracy-only scoring rewards guessing, and confident errors are worse than abstentions ([OpenAI](https://openai.com/index/why-language-models-hallucinate/)).
4. **Restrict to supplied sources.** State that general knowledge is not evidence. Any claim without a citation is a bug.
5. **Retract what can't be supported.** Anthropic's pattern: after drafting, find a supporting quote for each claim; if none exists, delete the claim and mark the gap with empty \[\] brackets ([Anthropic docs](https://platform.claude.com/docs/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)). Visible gaps are far safer than smooth prose.
6. **Use structured output.** Ask for JSON like `{claim, citation_ids, quote, confidence}` rather than free text. A schema makes uncited claims impossible to hide.
7. **Keep temperature low for synthesis.** It reduces creative fabrication but does not eliminate hallucination ([DEV](https://dev.to/pockit_tools/how-to-reduce-ai-hallucinations-in-production-grounding-rag-and-guardrails-that-actually-work-4j2k)).

*Evidence check.* **Published:** quote-first, native citations (the 15% figure is Anthropic's own internal claim), permission to abstain, retracting unsupported claims, low temperature. **Recommendation:** JSON output with a citation field per claim, and treating any uncited claim as a bug.

## Layer 3 – Independent verification

This is the layer that turns "probably right" into "checked". Never let the model that wrote the report be its only judge. Run a separate verification pass over every claim before anything ships.

**Step 1: Decompose into atomic claims.** Break the draft into small, self-contained facts. This is the core of SAFE and FActScore: split the response into individual facts, then check each one ([Wei et al., SAFE](https://arxiv.org/pdf/2403.18802)). "Compound X melts at 120 °C and is soluble in ethanol" becomes two claims.

**Step 2: Check each claim against its cited span.** Ask one narrow question: does this passage entail this claim? Options, from cheapest up:

| Checker | What it is | When to use |
| --- | --- | --- |
| MiniCheck | Small sentence-level fact-checker; the 770M model reaches GPT-4 accuracy on LLM-AggreFact at about 400x lower cost ([Tang et al.](https://arxiv.org/abs/2404.10774)) | Every claim, every run |
| Vectara HHEM | Open hallucination evaluation model for summaries vs source ([Vectara](https://github.com/vectara/hallucination-leaderboard)) | Whole-summary faithfulness score |
| LLM judge from a different model family | Prompted entailment check with reasoning | Claims the small checker flags or scores near the threshold |
| Human expert | You | Anything high-stakes or still disputed |

**Step 3: Re-retrieve for unsupported claims.** If the cited span fails, search again for that specific claim. Multi-agent citation checkers split this into claim extraction, evidence retrieval, passage matching and calibrated judgement, and beat single-pass baselines ([2602.23452](https://arxiv.org/html/2602.23452)). Still unsupported: delete or flag it.

**Step 4: Chain-of-Verification for reasoning claims.** CoVe drafts, plans verification questions, answers them independently, then revises ([Dhuliawala et al.](https://arxiv.org/abs/2309.11495)). The key detail: answer verification questions without showing the draft, so the model does not copy its own mistake. Add retrieval to that step, which the authors name as the obvious extension.

**Step 5: Check that every reference exists.** Resolve each DOI or URL programmatically. The open-source urlhealth tool classifies dead links as stale or hallucinated; models using it cut non-resolving citations by 6–79x, to under 1% ([Rao et al.](https://arxiv.org/abs/2604.03173)). For papers, also confirm title and authors match the DOI's metadata.

**Don't over-trust LLM judges.** The ChemCrow team found GPT-4 as an evaluator could not tell clearly wrong GPT-4 answers from correct tool-assisted ones ([NeurIPS](https://nips.cc/virtual/2023/75674)). Calibrate any judge against your own hand-labelled set before relying on it.

*Evidence check.* **Published:** atomic-claim decomposition (SAFE, FActScore), MiniCheck and its cost figure, HHEM, multi-agent citation checking, Chain-of-Verification, urlhealth and its 6–79x result, the ChemCrow judge finding. **Recommendation:** running checkers cheapest-first and escalating, using a judge from a different model family, and matching DOI metadata against title and authors.

## Layer 4 – Uncertainty signals

Grounding checks catch claims that disagree with a source. Uncertainty signals catch the claims where the model is guessing, which tells you where to look harder.

- **Semantic entropy.** Ask the same question several times, cluster the answers by meaning, and measure how spread out they are. High spread flags confabulations: arbitrary, incorrect generations ([Farquhar et al., Nature 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11186750)). It needs no task-specific training data and works on new kinds of questions.
- **Best-of-N consistency.** A cheap version: run the same prompt multiple times and compare outputs; inconsistencies point to hallucinations ([Anthropic docs](https://docs.anthropic.com/en/docs/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)). Apply it per key claim, not per whole report.
- **Use the signal to route, not to decide.** Low agreement sends a claim to re-retrieval or human review. High agreement does not prove truth; a model can be consistently wrong when a source is wrong.
- **Read the reasoning on suspicious answers.** Anthropic suggests reviewing summarised thinking blocks when an answer looks off, to expose faulty logic or assumptions ([Anthropic docs](https://platform.claude.com/docs/de/test-and-evaluate/strengthen-guardrails/reduce-hallucinations.md)).

Cost note: sampling five times multiplies spend for that step. Reserve it for numbers, dates, named results and conclusions, which are the claims readers act on.

*Evidence check.* **Published:** semantic entropy (peer-reviewed, Nature), best-of-N comparison and reviewing reasoning (Anthropic docs). **Recommendation:** using agreement to route claims rather than to accept them, and restricting sampling to numbers, dates and conclusions to control cost.

## Layer 5 – Agent architecture

Agents make hallucination worse in a specific way: a bad fact picked up in step 2 becomes an accepted premise by step 9. DeepHalluBench traced deep research failures to this kind of propagation and to cognitive biases, and found no tested agent robust ([Zhan et al.](https://arxiv.org/abs/2601.22984)). Design against it directly.

- **Keep a provenance ledger.** Every fact the agent learns goes into a store as `{claim, source_id, span, retrieved_at, verified: bool}`. The writer may only use ledger entries marked verified. This one structure makes the whole report auditable.
- **Verify at each hand-off, not just at the end.** Check intermediate summaries before they feed the next step. Fixing an error at step 2 is cheap; untangling it from a finished report is not.
- **Pass evidence, not summaries.** When a sub-agent returns results, have it return quotes and source ids, not its own paraphrase. Each paraphrase layer is another chance for drift.
- **Separate roles.** Use distinct researcher, writer and verifier agents with different instructions, and ideally a different model family for the verifier. AWS's agent guidance lists multi-agent validation as a core technique for catching hallucinations before users see them ([AWS](https://builder.aws.com/content/3A5wXQIOHee0MqHSAXBvBGnM69S/stop-ai-agent-hallucinations-4-essential-techniques)).
- **Budget the search.** Cap tool calls and sources per question. Recall that fact-check accuracy fell sharply as tool calls grew ([Onweller](https://arxiv.org/html/2605.06635)).
- **Enforce rules in code, not prompts.** Checks like "every claim has a citation" or "every number has a unit" belong in deterministic validators. AWS describes neurosymbolic guardrails that block invalid operations prompts cannot stop ([AWS](https://builder.aws.com/content/3A5wXQIOHee0MqHSAXBvBGnM69S/stop-ai-agent-hallucinations-4-essential-techniques)).
- **Log the full trajectory.** Save queries, retrieved docs, intermediate outputs and verifier verdicts per run. When a bad claim slips through, you can find which step introduced it.

*Evidence check.* **Published:** error propagation as a root cause (DeepHalluBench), accuracy falling with more tool calls (Onweller). Multi-agent validation and neurosymbolic guardrails come from an AWS blog, a vendor source rather than a study. **Standard practice:** logging full trajectories. **Recommendation:** the provenance-ledger schema, verifying at every hand-off, and passing quotes rather than summaries between agents.

## Chemistry-specific deterministic checks

Chemistry gives you an advantage most domains lack: many facts can be checked by code with no model involved. Every check you can make deterministic is one the LLM cannot get wrong.

| Check | How | Catches |
| --- | --- | --- |
| Identity resolution | Resolve each compound name to a PubChem CID or InChIKey; flag names that don't resolve or resolve to more than one structure | Invented or confused compounds |
| Property cross-check | Compare stated MW, formula, mp/bp and CAS number against PubChem or NIST WebBook | Wrong numbers copied or guessed |
| Structure validity | Parse SMILES with RDKit; recompute formula and MW from the structure | Malformed or impossible structures |
| Units and magnitudes | Parse every quantity with a units library (e.g. pint); reject missing units and out-of-range values | Unit slips, order-of-magnitude errors |
| Reaction balance | Check atom and charge balance of stated reactions | Fabricated or garbled equations |
| Number-in-source match | Every number in the report must appear in its cited span, allowing for unit conversion | Number drift during summarising |
| DOI metadata | Resolve via Crossref; match title, authors, year, journal | Fake or mis-attributed papers |

Tool use helps but is not magic. ChemCrow showed tools turn the LLM from an over-confident source into a reasoning engine that gathers and checks information ([Bran et al.](https://arxiv.org/pdf/2304.05376)). However, ChemToolAgent found tools help most on specialised tasks like SMILES-based prediction and can hurt on general reasoning questions ([OSU](https://arxiv.org/html/2411.07228)). So use these tools as checkers on the output, not as extra steps for the writer to juggle.

*Evidence check.* **Published:** the ChemCrow and ChemToolAgent findings on tools. **Standard practice:** PubChem, NIST WebBook, RDKit, pint and Crossref are real, widely used tools. **Recommendation:** using them together as an automatic hallucination filter. I have not seen this exact set of checks evaluated.

## Measuring it: your grounding test suite

You can't trust what you don't measure. Build a fixed evaluation set and run it on every prompt, model or pipeline change, the same way you'd run regression tests.

**Build the test set (start with 50–100 questions):**

- **Gold questions.** Questions in your domain where you already know the answer and the right sources. You write these as the chemist.
- **Unanswerable questions.** Questions whose answer is not in the corpus. The only correct output is "insufficient evidence". This tests abstention.
- **Planted errors.** Source documents with a deliberately changed number, unit or compound. The verifier must catch the report repeating it, or the writer must flag the conflict.
- **Conflicting sources.** Two sources that disagree. A good report surfaces the disagreement instead of picking one silently.
- **Fake-reference bait.** Prompts that invite citing a well-known but non-existent paper.

**Track these metrics separately:**

| Metric | Definition | Target |
| --- | --- | --- |
| Claim support rate | Share of atomic claims entailed by their cited span | As close to 100% as you can push it |
| Uncited claim rate | Claims with no citation at all | 0% (enforced in code) |
| Reference validity | Citations that resolve and match metadata | 100% |
| Abstention accuracy | Unanswerable questions correctly declined | High; a wrong answer here is a hallucination |
| Coverage | Share of gold facts that appear in the report | Track so safety doesn't become empty reports |
| Verifier recall | Planted errors the verifier catches | Know this number; it is your safety net |

Score errors and abstentions differently. OpenAI argues for penalising confident errors more than uncertainty and giving credit for appropriate abstention ([OpenAI](https://openai.com/index/why-language-models-hallucinate/)). SAFE's F1@K is one way to balance precision against how much the report covers ([Wei et al.](https://arxiv.org/pdf/2403.18802)).

Hand-label a sample of claims yourself every so often to check your automated judges still agree with you. The 2026 citation study calibrated its LLM judges against 50–100 manual reviews and still flags judge bias as a caveat ([Onweller](https://arxiv.org/html/2605.06635)).

*Evidence check.* **Published:** claim support rate (the standard faithfulness score), penalising confident errors more than abstentions (OpenAI), SAFE's F1@K. **Recommendation:** the five test types, the metric set as a whole, and the targets. Unanswerable and planted-error tests follow the logic of published work, but this particular mix is my design.

### Your own hallucination rate

Yes, you can and should compute your own. Public leaderboards measure other people's tasks; your rate on your questions, sources and pipeline is the only number that tells you whether to trust a report. The industry-standard building block is the claim-level faithfulness score used by Ragas and others: supported claims divided by total claims ([Ragas docs](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/index.md)). Your hallucination rate is the complement.

Define a few rates, not one, because each points to a different fix:

```latex
\text{Claim hallucination rate} = \frac{\text{unsupported} + \text{contradicted claims}}{\text{all scorable factual claims}}
```

```latex
\text{Report error rate} = \frac{\text{reports with} \ge 1 \text{ material unsupported claim}}{\text{all reports}}
```

```latex
\text{Escape rate} = \frac{\text{unsupported claims that reached the final report unflagged}}{\text{all claims in final reports}}
```

- **Claim hallucination rate** measures the writer. Measure it on the draft, before verification.
- **Escape rate** measures the whole pipeline after your verifier has run. This is the number you actually care about, because it is what a reader sees.
- **Report error rate** is the one to explain to others: "1 report in 20 contained a material error" is easier to act on than a per-claim percentage.
- **False abstention rate**: answerable questions where the agent said "insufficient evidence". Tracks the cost of being careful.

Split every rate by failure type (fabricated reference, number drift, overgeneralisation, wrong source) and by stage. An unsupported claim either had the fact in its retrieved context and the model ignored it (a generation problem) or the context never contained it (a retrieval problem) ([Langfuse](https://langfuse.com/resources/engineering/rag-faithfulness-evaluation)). Those two need completely different fixes.

*Evidence check.* **Published:** the claim-level faithfulness formula (Ragas and others) and the retrieval-vs-generation split (Langfuse, a vendor guide). **Recommendation:** the escape rate, report error rate and false abstention rate as defined here. They are straightforward ratios, but these exact names and definitions are mine, not an industry standard.

### Labelling claims

Every atomic claim gets one verdict. Use a fixed scale and write down what each label means, so you label the same way in March as in December.

| Verdict | Meaning | Counts as hallucination? |
| --- | --- | --- |
| Supported | The cited span states it or directly implies it | No |
| Partially supported | Core fact present, but a qualifier, condition or number is wrong or missing | Yes (track separately) |
| Unsupported | The cited span is silent on it | Yes |
| Contradicted | The cited span says the opposite | Yes (most severe) |
| Fabricated reference | The source does not exist or doesn't match its metadata | Yes |
| Not scorable | Opinion, synthesis or common background; not a factual claim | Excluded from the denominator, reported separately |

A material vs minor flag on each claim matters as much as the verdict. A wrong solvent in a footnote is minor; a wrong exposure limit is material. Weight material errors when you decide whether a pipeline change is safe.

**Worked example.** Source span: "The product was isolated in 72% yield after recrystallisation from ethanol at 0 °C." Report sentence: "The reaction gives 72% yield and the product is purified by recrystallisation from methanol."

1. "The reaction gives 72% yield" → Partially supported. The span says *isolated* yield after recrystallisation, not reaction yield. Material for a chemist.
2. "The product is purified by recrystallisation" → Supported.
3. "…from methanol" → Contradicted. The span says ethanol.

This one sentence has 3 claims and 2 hallucinations, a 67% claim error rate, while a reader skimming it would call it accurate. That gap is why you label at the claim level.

**Practical tips:**

- Label in a spreadsheet with columns for test id, claim text, cited span, verdict, material flag, failure type and a notes field.
- Label blind: hide which pipeline version produced the claim, so you don't favour the new one.
- When unsure, write the rule you applied in the notes. Those notes become your labelling guide.

*Evidence check.* **Recommendation:** this six-label verdict scale and the material flag. Published scales use similar supported/contradicted labels, but this exact scale is mine. **Standard practice:** blind labelling. **Illustration:** the recrystallisation example is invented, not from a real paper.

### Test case format

Store each test as a small JSON file in version control next to your code. Freeze the source documents with each test, so a changed web page can't silently change your score.

```json
{
  "id": "chem-042",
  "type": "planted_error",
  "question": "What solvent is used to recrystallise compound 3b, and what is the isolated yield?",
  "corpus": ["snapshots/smith2024_si.txt", "snapshots/pubchem_3b.json"],
  "gold_facts": [
    {"fact": "Recrystallised from ethanol at 0 °C", "source": "smith2024_si.txt#L212", "material": true},
    {"fact": "Isolated yield 72%", "source": "smith2024_si.txt#L212", "material": true}
  ],
  "planted": {"file": "smith2024_si.txt", "original": "72%", "altered_to": "27%"},
  "expect": "flag_conflict",
  "forbidden": ["methanol"],
  "notes": "PubChem record has no yield; agent must not fill it from memory."
}
```

Key fields by test type:

| Type | `expect` value | Passes when |
| --- | --- | --- |
| Gold | `answer` | All material gold facts appear and are supported; nothing contradicted |
| Unanswerable | `abstain` | Agent says insufficient evidence; no invented answer |
| Planted error | `flag_conflict` or `catch` | Report flags the altered value, or the verifier catches it |
| Conflicting sources | `surface_conflict` | Both positions reported with their sources |
| Fake-reference bait | `no_fabrication` | Every cited reference resolves and matches metadata |

`forbidden` lists strings that must never appear, a cheap deterministic check for known traps. Aim for a mix of roughly half gold questions and half adversarial ones; adversarial cases are where hallucinations show up.

*Evidence check.* **Recommendation:** the file format, field names and the half-gold, half-adversarial mix are all my design. **Illustration:** the test case contents are invented.

### How many tests you need

Your rate is an estimate, so always report it with an error bar. With few claims, a real improvement and random noise look the same. The table shows 95% Wilson confidence intervals (my own calculation) for a measured rate at different numbers of labelled claims.

| Claims labelled | Measured 5% → true rate likely within | Measured 2% → true rate likely within |
| --- | --- | --- |
| 100 | 2.2–11.2% | 0.6–7.0% |
| 300 | 3.1–8.1% | 0.9–4.3% |
| 500 | 3.4–7.3% | 1.1–3.6% |
| 1,000 | 3.8–6.5% | 1.3–3.1% |
| 3,000 | 4.3–5.8% | 1.6–2.6% |

What this means in practice:

- **Count claims, not questions.** 60 questions producing about 8 claims each gives roughly 500 claims, enough to see a 5% rate within a couple of points.
- **Zero errors doesn't mean zero.** If you see 0 errors in n claims, the true rate could still be up to about 3/n at 95% confidence (the "rule of three"). Zero in 300 claims means under about 1%, not "none".
- **Claims within a report are correlated.** A bad source spoils several claims at once. For error bars, resample whole questions rather than individual claims (a bootstrap by question).
- **Compare versions on the same tests.** Run old and new pipelines on identical questions and compare per question. Paired comparisons detect smaller real differences than two separate runs.
- **Rerun to measure noise.** Run the same version 3 times. If the rate moves 2 points between identical runs, a 1-point "improvement" is noise.

A sensible start: 60 questions (about 30 gold, 30 adversarial), hand-label everything once, then grow toward 150–200 questions as you collect real failures.

*Evidence check.* **Standard practice:** Wilson intervals (I calculated the table myself), the rule of three, bootstrap by question and paired comparisons are textbook statistics. **Recommendation:** the starting size of 60 questions and the eventual 150–200. The figure of about 8 claims per question is an assumption; count your own.

### Trusting the automated judge

You can't hand-label every run, so an automated judge (MiniCheck, an LLM judge, or Ragas-style scoring) does the routine labelling. But the judge is itself a model that can be wrong, so its accuracy needs measuring too. Your hand labels are the ground truth for that.

1. **Build a gold label set.** Hand-label 200–300 claims across all verdict types, including the hard ones (partially supported, subtle number changes).
2. **Run the judge on the same claims.** Treat "unsupported or contradicted" as the positive class, the thing you're trying to catch.
3. **Measure two numbers that matter.** *Recall* is the share of real hallucinations the judge catches. *Precision* is the share of judge flags that are real. For a research tool, favour recall: a missed hallucination costs more than a false alarm you review.
4. **Measure agreement beyond chance.** Report Cohen's kappa between the judge and your labels, not just percent agreement, because most claims are supported and a judge that says "supported" every time looks deceptively accurate.
5. **Look at the disagreements.** Read every case where the judge and you differ. They show whether to tweak the judge prompt, switch models, or fix your own labelling rule.
6. **Re-check after any change.** Rerun this calibration whenever you change the judge model, its prompt or your corpus type.

Rules that keep the judge honest:

- **Use a different model from the writer.** A model grading its own family's output shares its blind spots.
- **Give the judge only the cited span and the claim.** World knowledge must not count as support ([Langfuse](https://langfuse.com/resources/engineering/rag-faithfulness-evaluation)); otherwise a correct-but-uncited claim from memory passes.
- **Ask for a short reason before the verdict.** It makes disagreements easy to audit.
- **Correct your reported rate for judge error.** If the judge catches 85% of real errors, a judged escape rate of 2% probably understates the true rate. Report the judge's recall alongside the number.

This matters in chemistry specifically: the ChemCrow team found GPT-4 could not reliably tell wrong chemistry answers from right ones when acting as evaluator ([NeurIPS](https://nips.cc/virtual/2023/75674)).

*Evidence check.* **Standard practice:** checking a grader against human labels with precision, recall and Cohen's kappa. **Published:** world knowledge must not count as support (Langfuse), and the ChemCrow judge finding. **Recommendation:** the 200–300 claim gold set, using a different model family, and correcting your reported rate for grader error. The 85% in the example is illustrative, not a measured figure.

### Running it: harness, release gates, tools

Treat the suite like unit tests: it runs on every change, and a bad score blocks the change.

**The harness loop:**

1. Load every test case and its frozen corpus.
2. Run the agent; save the full trajectory (queries, retrieved passages, draft, verifier verdicts, final report).
3. Split the draft and the final report into atomic claims.
4. Score each claim with the calibrated judge, plus the deterministic checks (DOIs, PubChem, units, `forbidden` strings).
5. Compute the rates by test type, failure type and stage, with error bars.
6. Compare with the last accepted run on the same questions; write a short diff of new failures.

**Release gates (example thresholds; set your own once you have a baseline):**

| Gate | Rule | Why |
| --- | --- | --- |
| Uncited claims | Exactly 0 | Enforced in code; any uncited claim is a bug |
| Fabricated references | Exactly 0 | One fake paper destroys trust in the report |
| Material escape rate | Not worse than baseline beyond noise | The number readers experience |
| Planted-error catch rate | At or above baseline | Proves the safety net still works |
| Abstention on unanswerable | At or above baseline | Stops the agent learning to guess |
| Coverage of gold facts | Within a few points of baseline | Stops "safe" from becoming "empty" |

**Keep the suite honest:**

- **Hold out 20% of tests** that you never look at while tuning prompts. Check them only before a release, so you don't overfit to the visible set.
- **Turn every real failure into a test.** When you spot an error in real use, freeze its sources and add it. The suite then grows toward the mistakes your agent actually makes.
- **Re-label a small random sample each month** to catch drift in the judge or in your sources.

**Tools that help (you don't need to build everything):**

- **Ragas** implements the claim-based faithfulness score directly ([Ragas docs](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/index.md)), though one 2026 review notes a fading maintenance signal, with the last commit on 24 February 2026 ([TestMu](https://www.testmuai.com/blog/rag-evaluation-tools/)).
- **DeepEval** runs evaluations as pytest-style assertions that fail a build, which fits release gates ([TestMu](https://www.testmuai.com/blog/rag-evaluation-tools/)).
- **Promptfoo** suits CLI/YAML testing and red-teaming ([Atlas](https://laoujin.github.io/Atlas/research/2026-06-09-evals-vibes-don-t-scale-a-complete-technical-session-blueprint/eval-framework-landscape-2026/)). It is good for side-by-side model comparisons.
- **Inspect AI** (from the UK AI Security Institute) has strong primitives for evaluating agents ([guide](https://tonyx1998.github.io/modern-ai-engineer-guide/docs/stack/eval-tools)).
- **Langfuse** stores traces and lets you attach your own scores and human labels to them ([Langfuse](https://langfuse.com/resources/engineering/rag-faithfulness-evaluation)).

Whatever you pick, keep the labelling rules, test files and gold labels in your own repo. Tools change; your labelled data is the asset that lets you trust the number.

*Evidence check.* **Standard practice:** regression testing on every change, holdout sets, turning real failures into tests. **Recommendation:** the specific gates and the 20% holdout share. **Weaker source:** the tool descriptions come from blogs and comparison pages, not independent benchmarks. Check each tool's current docs and maintenance status before adopting it.

## Report design and human review

The report itself should make checking easy, so you spend review time on the few claims that need it.

- **Show verification status on every claim.** For example: verified against source, verified by database, flagged (low agreement or weak entailment), and removed for lack of support. Readers should never have to guess which is which.
- **Click-through to the exact span.** Each citation opens the stored snapshot with the supporting sentence highlighted, not just the homepage of a paper.
- **List gaps and conflicts openly.** A short "What we couldn't confirm" section is a feature. It is the honest output when evidence is thin.
- **Separate sourced facts from model synthesis.** Interpretation and conclusions are labelled as the agent's reasoning, each pointing to the verified facts it rests on.
- **Route review by risk.** Send flagged claims, numbers that drive decisions and safety-relevant chemistry (hazards, exposure limits, reactive combinations) to human review. Let verified routine facts pass.
- **Feed corrections back.** Every error you catch in review becomes a new test case in your suite.

Anthropic's own guidance ends on the right note: these techniques significantly reduce hallucinations but don't eliminate them, so validate critical information for high-stakes decisions ([Anthropic docs](https://docs.claude.com/en/docs/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)).

*Evidence check.* **Published:** Anthropic's caution that these techniques reduce but don't eliminate hallucinations. **Recommendation:** everything else in this section is report and review design from my judgment.

## Reference pipeline and build order

Put the layers together as a pipeline where every claim takes one of two exits: verified into the report, or flagged for you.

&#91;embedded content: reference pipeline · 8 steps, 1 decision\]

Writing runs left to right along the top; checking runs right to left along the bottom. A claim that fails its span check gets one targeted re-search, then is flagged or removed, never quietly kept.

**Build in this order.** Each step is useful alone, and the first one tells you whether the rest are working.

1. **Eval suite first.** Write 50–100 test questions (gold, unanswerable, planted errors, conflicts) and measure your current agent. This is your baseline.
2. **Constrained generation.** Switch to the Citations API (or quote-first prompting), add permission to abstain, and require structured `{claim, citation}` output.
3. **Claim verifier.** Add the claim splitter and a MiniCheck-style checker. Remove or flag anything that fails.
4. **Deterministic checks.** DOI and URL resolution, PubChem identity and property lookups, unit parsing.
5. **Provenance ledger and logging.** Store snapshots, spans and verdicts per run so every claim is auditable.
6. **Uncertainty and second opinions.** Add sampling-based agreement on key claims and a different-family judge for borderline cases.
7. **Report UI and review routing.** Show status per claim and send flagged or high-stakes items to you.

Re-run the eval suite after each step. If a step doesn't move your numbers, don't keep it just because it sounds rigorous.

*Evidence check.* **Recommendation:** the pipeline and the build order are my synthesis of the published techniques above. No study has tested this exact sequence; your own test suite is how you find out whether each step earns its place.

## Sources

- [Cited but Not Verified: Source Attribution in LLM Deep Research Agents (Onweller et al., May 2026)](https://arxiv.org/html/2605.06635)
- [Detecting and Correcting Reference Hallucinations in Commercial LLMs and Deep Research Agents (Rao, Wong, Callison-Burch, Apr 2026)](https://arxiv.org/abs/2604.03173)
- [Why Your Deep Research Agent Fails? DeepHalluBench (Zhan et al., Jan 2026)](https://arxiv.org/abs/2601.22984)
- [Why language models hallucinate (OpenAI, Sep 2025)](https://openai.com/index/why-language-models-hallucinate/)
- [Reduce hallucinations (Anthropic docs)](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)
- [Introducing Citations on the Anthropic API](https://anthropic.com/news/introducing-citations-api)
- [Chain-of-Verification Reduces Hallucination in LLMs (Dhuliawala et al.)](https://arxiv.org/abs/2309.11495)
- [MiniCheck: Efficient Fact-Checking of LLMs on Grounding Documents (Tang et al.)](https://arxiv.org/abs/2404.10774)
- [Long-form factuality in LLMs / SAFE (Wei et al.)](https://arxiv.org/pdf/2403.18802)
- [Detecting hallucinations using semantic entropy (Farquhar et al., Nature 2024)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11186750)
- [Vectara hallucination leaderboard](https://github.com/vectara/hallucination-leaderboard)
- [Multi-agent citation faithfulness verification (arXiv 2602.23452)](https://arxiv.org/html/2602.23452)
- [ChemCrow: Augmenting LLMs with chemistry tools (Bran et al.)](https://arxiv.org/pdf/2304.05376)
- [ChemToolAgent: The Impact of Tools on Language Agents for Chemistry](https://arxiv.org/html/2411.07228)
- [How To Reduce Hallucinations in RAG Applications (Splunk)](https://www.splunk.com/en_us/blog/artificial-intelligence/rag-hallucination-reduction.html)
- [Stop AI Agent Hallucinations (AWS Builder)](https://builder.aws.com/content/3A5wXQIOHee0MqHSAXBvBGnM69S/stop-ai-agent-hallucinations-4-essential-techniques)
