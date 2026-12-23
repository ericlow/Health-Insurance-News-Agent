# ADR-007: Agentic Framework

**Date:** 2026-12-10
**Status:** Draft — decision pending spikes (AGE-192, AGE-193)
**Supersedes:** ADR-004 (Agentic Framework — no framework)

---

## Context

ADR-004 chose no framework (direct Anthropic SDK) in September 2026 because the pipeline's coordination patterns were simple enough not to justify the overhead. It explicitly named LangGraph as the first framework to revisit if complexity grew, and listed one trigger condition: agent coordination logic exceeding ~100 lines.

That condition has been met. The tool loop in `engine.py` now handles multi-turn conversation, tool dispatch, streaming, and error recovery — all hand-rolled. More importantly, the goal of this evaluation is not just to pick a tool but to build **expert working knowledge of both frameworks**. That knowledge has independent value: it informs architectural decisions, makes the codebase easier to reason about, and allows an informed preference to be articulated clearly.

The Claude SDK was not available as a mature option in September 2026 and was not evaluated in ADR-004. It enters this evaluation as an equal candidate.

---

## Decision

_Pending. To be filled in after both spikes (AGE-192, AGE-193) produce working agents._

---

## Evaluation Criteria

Both spikes implement the same thing: a fully working analyst agent (Discord webhook → tool loop → progressive streaming → Neon persistence). The comparison is experiential — what it feels like to build, run, and debug each — not theoretical.

### 1. Boilerplate
How much code is required to wire a working tool loop? Does the framework remove repetitive plumbing or just add a new layer of it?

### 2. Streaming
How naturally does each framework expose Claude's token stream? Is progressive Discord PATCH easy to wire in, or does it require fighting the framework's abstractions?

### 3. Debuggability
When the agent does something unexpected, how easy is it to understand what happened and why? Can you trace the agent's reasoning from logs or framework tooling?

### 4. State management
How does each framework handle conversation history across turns? Does it simplify the current Neon persistence pattern or require working around it?

### 5. Explainability
Can you clearly explain how the framework works — its core abstractions, its execution model, its failure modes — to someone who hasn't used it? This is a first-class criterion: expert knowledge, not just a working demo.

---

## Frameworks

### Claude SDK (Anthropic)
Anthropic's native agent SDK. Thin abstraction over the Anthropic API — tool definitions, tool dispatch, and conversation management are handled by the SDK, with the developer staying close to the underlying API semantics. Likely lowest friction for a Claude-only system.

### LangGraph (LangChain ecosystem)
Graph-based state machine for agents. The agent is modeled as a directed graph of nodes (functions) and edges (transitions). Explicit state passing between nodes; built-in support for checkpointing, human-in-the-loop, and durable execution. Provider-agnostic — works with Claude via the LangChain Anthropic integration.

---

## Spike deliverables

Each spike (AGE-192 for Claude SDK, AGE-193 for LangGraph) must produce:

1. A working agent: Discord webhook → tool loop → progressive streaming → Neon persistence
2. A short written evaluation scored against the five criteria above
3. A stated preference with reasoning

The decision in this ADR is written after both evaluations are complete.

---

## Open Questions

1. Does the chosen framework replace the current `engine.py` tool loop directly, or run alongside it during a transition period?
2. Does the framework choice affect the relay server architecture decided in ADR-006? (Expected: no — the relay server invokes Lambda B regardless of what runs inside it.)
