# Interview Story: Research Agent

## Context

This is one of two interview stories for a health care company technical interview. The project is a multi-agent health insurance intelligence system built on AWS Lambda. It monitors insurer-provider relationship changes (acquisitions, network exits, TPA switches) and delivers analysis via Discord.

The interviewer wants to assess technical competency in AI system design. This story focuses on the **research agent** — a tool-use loop that autonomously searches, reads, and synthesizes primary sources before writing an analysis.

---

## The Story

The research agent is a tool-use loop that mirrors how a human analyst would approach a question: start with what you know (regulatory context), then find the relevant news, then read the primary sources. The key design constraint is that the model doesn't get to choose its own starting point — the system prompt mandates a regulatory rules lookup first, before any web calls.

---

## How It Works

Three tools, ordered by intent:

**1. `lookup_regulatory_rules`**
Loads a static markdown document of known mechanisms — AEP windows, network adequacy rules, CMS deadlines — into the model's context before it touches the web. This is grounding: the model can't misremember that the Annual Enrollment Period ends December 7th if it read the document two messages ago.

**2. `search_web`**
Jina Search returns titles, URLs, and snippets. The engine posts results to Discord in real-time so the user sees exactly what sources the agent is working from. The model picks which URLs to read based on the snippets.

**3. `fetch_url`**
Two-stage fallback. Standard HTTP + BeautifulSoup strips nav/footer/scripts and returns clean text. If that fails (403, paywalled, PDF), it retries through Jina Reader, which renders the page server-side. Both paths cap at 50,000 characters to stay within context window limits.

---

## Design Choices

**The `MAX_TOOL_CALLS` guard.**
The loop runs until the model stops requesting tools. Without a ceiling, a model that decides to keep researching will run until Lambda's 600-second timeout — burning API credits and never posting a result. At 20 calls, the tools parameter is stripped from the next API call. Claude can't invoke tools it isn't offered, so it's forced to synthesize with whatever it has.

**The tool dispatch table.**
A dict maps tool name to a function. Adding a new tool is two lines: one entry in the tool schema the model sees, and one entry in the dispatch table. No branching logic to maintain.

**Conversation persistence.**
After the loop completes, the full message history — every tool call and result — is written to Postgres with a conversation ID. The user can pass that ID in a follow-up command to continue the analysis. The model picks up mid-conversation with full context of what it already researched.

**Real-time status to Discord.**
Every tool call posts a status line before executing: `Searching: "Elevance SCAN Medicare Advantage"`, `Reading: https://...`, `Retrieved 18,432 chars`. This is not just UX — it's an audit log. If the analysis is wrong, you can see exactly which URLs were read and which searches were run.

---

## Key Question: Why didn't you use an agent framework like LangChain or LlamaIndex?

I looked at them and decided the abstraction wasn't worth it for this use case. The Anthropic SDK's native tool-use loop is three things: send messages, check `stop_reason`, dispatch tool calls. That's 30 lines of code I fully control. LangChain would have added a dependency with its own abstractions over those same three things, its own prompt formatting opinions, and a debugging experience where you're reading framework stack traces instead of your own logic.

The tradeoff changes when you have dozens of tools, complex routing between specialized agents, or a team that needs the framework's conventions to stay aligned. Here I have three tools and two agents. The overhead of a framework would have exceeded the overhead of the loop itself.

There's also a debugging argument. When the fact-checker posts a wrong result to Discord, I can read the engine top to bottom and trace exactly what happened. With a framework, the same investigation goes through multiple abstraction layers before I get to the actual API call. At 3am that matters.

---

## Practice Questions

Use these to drill the story:

1. Walk me through how the research agent decides what to do next.
2. Why does the regulatory rules lookup happen first, before any web search?
3. What happens when the agent hits a paywalled article?
4. How do you prevent the agent from looping forever?
5. Why didn't you use LangChain or a similar framework?
6. How does conversation persistence work and why does it matter?
7. What's the risk of capping at 50,000 characters per fetch?
8. How would you scale this if 50 analysts were using it simultaneously?
9. How do you know the agent is actually reading the right sources and not just searching and ignoring results?
10. What would you add to make the agent more reliable?
