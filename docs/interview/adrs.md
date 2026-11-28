# Interview Story: Architecture Decision Records

## Context

This document covers four ADRs from the Health Insurance News Agent project worth discussing in a technical interview. Each ADR represents a real architectural decision with tradeoffs the interviewer may probe.

---

## ADR-005 — Decoupling Event Production from Discord Delivery

### The problem

20 Lambda functions complete around the same time and all hit Discord simultaneously. Discord returns 429s. Exponential backoff was already in place — but 20 independent retry mechanisms don't coordinate. Each Lambda decides on its own when to retry, so bursts keep happening.

### The key insight

> "Exponential backoff answers 'what should *this* request do after a rejection.' It doesn't answer 'how fast should *we* collectively send to Discord.' Those are different problems. I had the first solution but not the second."

These are four distinct mechanisms that people often conflate:
- **Retry with backoff** — what should this request do after a rejection?
- **Rate limiter** — how fast should we collectively send to Discord?
- **Circuit breaker** — should we stop calling Discord because it appears unhealthy?
- **Queue/buffer** — where should events wait while the downstream system cannot process them?

### The decision

Investigate Kafka as an intermediary: Lambdas publish events and stop caring about Discord. One consumer controls delivery rate, handles retries, circuit breaking, and idempotency.

**But:** SQS is the production-right answer. Fully managed, native Lambda integration, dead-letter queues included, no broker to operate. Kafka was chosen deliberately as a learning exercise — to gain hands-on experience with partitions, consumer groups, consumer lag, and failure recovery. The ADR is explicit about this distinction.

### The exactly-once delivery problem

Kafka gives at-least-once semantics. If the consumer crashes after Discord accepts a message but before the Kafka offset is committed, the event is redelivered and Discord gets a duplicate.

The fix is idempotency: store a delivered `event_id` in Postgres, check before sending. But "Discord accepted the message" and "this event is marked delivered in Postgres" are in two different systems and cannot be made one atomic transaction. The implementation must explicitly handle the failure window between those two operations.

### Practice questions

1. Why doesn't exponential backoff solve the burst problem on its own?
2. What's the difference between a rate limiter and a circuit breaker?
3. Why would you choose SQS over Kafka for this problem in production?
4. Why did you choose Kafka anyway?
5. Explain the exactly-once delivery challenge and how you'd address it.
6. What does a dead-letter topic buy you that retries don't?

---

## ADR-003 — Analysis Agent Tool Design (The SB-260 Incident)

### The original design

Program-specific tool wrappers: `get_enrollment_by_region`, `get_sb260_default_carrier`, `get_ra_transfers` — one function per known dataset. Seemed clean and explicit.

### Why it failed

SB-260 is a 2019 California statute that auto-enrolls Medi-Cal leavers into the county's lowest-cost Silver plan. It generates no headlines. It appears in no dataset. A data-only retrieval strategy is completely blind to it — the agent would produce an analysis missing a key regulatory mechanism simply because no one writes about settled law anymore.

### The fix

A mandatory `lookup_regulatory_rules` call before any web search or data fetch. A curated markdown document of standing regulatory mechanisms maintained by the domain expert. The agent cannot skip it — enforced at the system prompt level, not as a suggestion.

The broader design shift: five generic tools instead of 28 program-specific wrappers. Adding a new state or program means updating a markdown file, not shipping code.

### The quotable principle

> "The agent's research tools can find anything that's been written about. They can't find a standing mechanism that no one writes about anymore because it's been settled law for seven years. That's domain knowledge and it has to be explicitly encoded, not retrieved."

### Practice questions

1. What is the SB-260 incident and what did it change about the architecture?
2. Why can't a web search tool substitute for the regulatory rules layer?
3. Who maintains the rules layer and why does that matter?
4. Why replace program-specific tools with a generic downloader?

---

## ADR-002 — Compute Platform

### The decision

AWS Lambda with EventBridge Scheduler for cron and API Gateway for HTTP endpoints.

### Two things worth knowing cold

**Cloudflare Workers eliminated:** C-extension packages including psycopg2 won't run. Workers looks appealing on cost and simplicity until you hit a package that needs a compiled binary. That's a real trap.

**Google Cloud Functions was the stronger free-tier option:** 2M invocations/month vs Lambda's 1M, no API Gateway equivalent needed, Cloud Scheduler is simpler than EventBridge. It was eliminated on ecosystem familiarity — Lambda was chosen as a close call, not a clear winner.

### Why Lambda fits the conversational agent use case

The Claude API is stateless by design. Each user message is one Lambda invocation: read conversation history from Neon, call Claude with full context, save the new turn, return the response. No persistent process needed. Lambda's execution model matches the workload exactly.

### Practice questions

1. Why was Cloudflare Workers eliminated?
2. What was the strongest alternative to Lambda and why wasn't it chosen?
3. Why does Lambda's stateless model fit a conversational agent?

---

## ADR-004 — No Agentic Framework

### The decision

No framework — direct Anthropic SDK throughout.

### The rationale

The coordination patterns are simple: a schedule triggers a monitor, flagged stories spawn parallel analysis agents, agents write results to Postgres. That maps to a loop, some `asyncio.gather` calls, and clean function boundaries. None of the problems frameworks solve — durable execution, complex graph traversal, human-in-the-loop approval gates — appear in the current design.

### The framework churn argument

AutoGen went to maintenance mode in Q1 2026 mid-project. Framework churn is a real operational risk. A framework that's the standard today may be abandoned in 18 months, leaving you maintaining a dependency with no upstream support.

### Why the decision is reversible

MCP (Model Context Protocol) is now the universal standard for agent-to-tool connectivity. Tools and prompts stay framework-independent. Adopting LangGraph later doesn't require a rewrite — just wrapping existing components.

### When to revisit

- **LangGraph** if: durable execution with checkpointing is needed, human-in-the-loop approval gates are added, or orchestration code grows past ~100 lines
- **CrewAI** if: rapidly prototyping a new agent role where the role-based mental model fits better than graph nodes

### Practice questions

1. Why didn't you use LangChain or LlamaIndex?
2. What is the framework churn argument and why does it matter?
3. Under what conditions would you adopt LangGraph?
4. What does MCP portability mean for this decision?
