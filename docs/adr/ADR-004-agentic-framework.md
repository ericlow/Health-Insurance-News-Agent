# ADR-004: Agentic Framework

**Date:** 2026-09-03
**Status:** Accepted

---

## Context

The pipeline is a hierarchical multi-agent system: a News Monitor agent flags stories, then spawns Analysis Agents (geographic scope, entity sizing, alternatives research) that run in parallel. The current implementation is hand-rolled against the Anthropic SDK with no orchestration framework.

The question: should we adopt an agentic framework, and if so, which one?

### Frameworks evaluated (September 2026)

| Framework | Model flexibility | Multi-agent | Production maturity | Notes |
|---|---|---|---|---|
| **LangGraph** | High (provider-agnostic) | Strong (graph-of-agents, shared state) | High — production standard, 39M monthly PyPI downloads | Most control; most boilerplate |
| **CrewAI** | High (provider-agnostic) | Strong (role-based crews) | Medium-High | Fastest prototype path; less deterministic sequencing |
| **OpenAI Agents SDK** | Low (GPT-optimized) | Moderate (handoff model) | Medium | Thin abstraction; vendor lock-in to OpenAI |
| **Microsoft Agent Framework** | Medium (Azure-native) | Strong | Medium | Successor to AutoGen (now maintenance mode); .NET/Azure oriented |
| **Google ADK** | Medium (Gemini-native) | Strong | Medium | Best for multimodal/GCP; not relevant here |
| **No framework (current)** | Full (direct Anthropic SDK) | Manual coordination | N/A | Fewest deps; full control |

Key ecosystem development: MCP (Model Context Protocol) is now the universal standard for agent-to-tool connectivity, meaning tool integrations are largely framework-portable.

---

## Decision

**No framework — continue with direct Anthropic SDK.**

---

## Rationale

The coordination patterns in this pipeline are simple:

1. Monitor agent runs on a schedule, emits a list of flagged stories
2. Per-story analysis agents are spawned in parallel (standard `asyncio` / Lambda invocation)
3. Agents write results to Postgres; no inter-agent state passing required

This maps to straightforward Python: a loop, some `asyncio.gather` calls, and clean function boundaries. None of the hard problems that frameworks solve — durable execution, complex graph traversal, human-in-the-loop approval gates, multi-party conversation — appear in our current design.

Adding a framework at this stage would mean:

- A new heavy dependency with its own abstractions to learn and maintain
- Framework-specific debugging when something goes wrong in production
- Potential version churn (AutoGen went to maintenance mode in Q1 2026 mid-project)

The MCP portability guarantee means this decision is revisable: our tools and prompts stay framework-independent, so adopting LangGraph or CrewAI later doesn't require a rewrite — just wrapping existing components.

---

## When to revisit

Adopt **LangGraph** if any of these emerge:

- We need durable execution with checkpointing (e.g., analysis jobs that survive Lambda timeouts or need resume-from-step)
- We add human-in-the-loop approval gates before publishing analysis
- Agent coordination logic grows to more than ~100 lines of custom orchestration code

Adopt **CrewAI** if:

- We want to rapidly prototype a new agent role (e.g., a regulatory-lookup specialist, a source-credibility rater) and the role-based mental model fits better than graph nodes

---

## Rejected alternatives

**LangGraph** — best overall framework for our use case *if* we needed it, but premature given current pipeline simplicity. Revisit first.

**CrewAI** — good for role-based prototyping, but less deterministic sequencing is a liability for an automated pipeline where reproducibility matters.

**OpenAI Agents SDK** — eliminated immediately: we run on Claude, not GPT.

**Microsoft Agent Framework / AutoGen** — Azure-oriented, AutoGen predecessor in maintenance mode.
