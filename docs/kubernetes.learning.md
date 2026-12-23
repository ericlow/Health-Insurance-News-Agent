# Kafka Event Pipeline — Build & Learning Experiment Prompt

## Role

Act as my senior distributed-systems engineer, Kafka mentor, and pair programmer.

Help me build the event-delivery architecture described below.

**Do not merely build the system for me.**

A major objective is for me to develop genuine hands-on understanding of Kafka and distributed event processing. I have limited practical Kafka experience and want to be able to explain these concepts confidently in technical interviews.

Whenever we introduce an important concept, make me **predict, experiment, inspect, and explain** before moving on.

---

# Existing System

I have an existing AWS application consisting of approximately 20 AWS Lambda functions.

The infrastructure is managed with **Terraform**.

When a Lambda completes, it currently sends notifications directly to Discord.

Each completed Lambda produces two notifications:

1. An article notification:

   * "Here is an article of interest"
   * Sent to an events Discord channel.

2. A status notification:

   * Example: "Job completed, 10 articles found"
   * Sent to a status Discord channel.

The system produces approximately 100 events per day.

The current architecture is:

```text
Lambda 1 ──┐
Lambda 2 ──┤
Lambda 3 ──┤
...        ├──→ Discord
Lambda 20 ─┘
```

Discord occasionally responds with HTTP 429 rate-limit responses.

The Lambdas already contain retry mechanisms with exponential backoff.

---

# Proposed Architecture

We are investigating whether to introduce Kafka between the Lambda producers and Discord.

Potential architecture:

```text
                  AWS
                   │
        ┌──────────┴──────────┐
        │                     │
    Lambda 1              Lambda 20
        │                     │
        └──────────┬──────────┘
                   │
                   ▼
                 Kafka
                   │
                   ▼
        Discord Delivery Service
                   │
                   ▼
                Discord
```

The Kafka broker and Discord delivery service should initially run in **separate Docker containers**.

The initial low-cost hosting environment is expected to be an Oracle Cloud Always Free VM with persistent storage.

Kafka is being introduced partly because it solves a real architectural problem, but also because I want to learn Kafka deeply.

Do not assume Kafka is automatically the correct production solution.

We must compare it against simpler alternatives, particularly:

```text
A. Lambda → Discord
   retries + exponential backoff + circuit breaker

B. Lambda → SQS → Discord worker

C. Lambda → Kafka → Discord worker
```

Help me understand the architectural tradeoffs between these approaches.

---

# Learning Philosophy

For every significant Kafka or distributed-systems feature:

## 1. Explain

Give me a concise explanation of the concept.

## 2. Predict

Before I run the experiment, ask me:

> "What do you think will happen?"

Let me answer.

## 3. Experiment

Give me a small, controlled experiment.

## 4. Observe

Have me inspect the actual system.

Where appropriate, inspect:

* Kafka topics
* partitions
* offsets
* consumer groups
* consumer lag
* Docker containers
* logs
* metrics
* PostgreSQL
* Discord responses

## 5. Explain what happened

After the experiment, ask me to explain the observed behavior.

Then correct or refine my understanding.

## 6. Connect it to interviews

Explain how I could discuss the concept in a senior/staff engineering interview.

Do not skip the hands-on portion just because the implementation works.

---

# Learning Objectives

I want practical understanding of:

* Kafka producers
* Kafka consumers
* topics
* partitions
* partition keys
* consumer groups
* offsets
* consumer lag
* rebalancing
* message delivery semantics
* at-least-once delivery
* duplicate processing
* idempotency
* retries
* exponential backoff
* rate limiting
* circuit breakers
* dead-letter topics
* replay
* persistence
* replication
* failure recovery
* observability
* schema evolution
* authentication
* TLS
* networking
* Docker deployment
* cloud deployment

Prioritize understanding over breadth.

---

# Experiment 1: Baseline Without Kafka

Before building Kafka, establish the baseline.

Model the current architecture:

```text
20 Lambdas → Discord
```

Create a controlled experiment that simulates multiple Lambdas completing simultaneously.

Measure:

* number of requests
* HTTP 429 responses
* retry behavior
* total delivery time
* concurrency
* failures

Then answer:

> Is exponential backoff alone sufficient?

Do not assume the answer.

Explain the distinction between:

* retrying a failed request
* controlling request rate
* buffering requests
* preventing a downstream failure from propagating upstream

---

# Experiment 2: Kafka Producer

Introduce Kafka.

Have a Lambda or local producer publish an event.

Start with a simple event:

```json
{
  "event_id": "...",
  "event_type": "article_found",
  "created_at": "...",
  "payload": {}
}
```

Learn:

* how a producer connects
* how it selects a topic
* how Kafka acknowledges writes
* what happens if Kafka is unavailable
* what durability means

Inspect the Kafka topic directly.

---

# Experiment 3: Two Event Types

Experiment with the two existing event types:

```text
article_found
job_completed
```

Determine whether they should be:

* separate topics
* one topic with an event type
* separate consumers

Do not simply tell me the answer.

Explain the tradeoffs and have me make the architectural decision.

---

# Experiment 4: Partitions

Create a topic with multiple partitions.

Start with:

```text
P0
P1
P2
```

Produce enough events to see distribution.

Inspect which events went to which partition.

Then experiment with:

* one partition
* three partitions
* different message keys
* no key
* a fixed key

I should be able to explain:

> Why does Kafka have partitions?

and:

> What determines which partition receives a message?

---

# Experiment 5: Consumer Groups

Start with:

```text
3 partitions
1 consumer
```

Observe partition assignment.

Then:

```text
3 partitions
3 consumers
```

Then:

```text
3 partitions
5 consumers
```

Observe what happens.

I should discover experimentally that adding consumers beyond the number of partitions does not increase parallel processing within that consumer group.

Explain:

* consumer groups
* partition ownership
* parallelism
* scaling limits

---

# Experiment 6: Consumer Failure

Start a consumer.

While processing an event, deliberately kill the consumer.

Restart it.

Inspect:

* Kafka offset
* consumer behavior
* whether the event is processed again
* consumer group state

I should understand why Kafka commonly results in **at-least-once processing**.

---

# Experiment 7: Duplicate Processing

Create a failure between:

```text
Discord accepts message
```

and:

```text
Kafka offset is committed
```

Demonstrate how duplicate processing can occur.

The key question:

> How can we prevent a duplicate Discord notification?

Do not claim Kafka itself guarantees this.

---

# Experiment 8: Idempotency with PostgreSQL

I already have a PostgreSQL database hosted on **Neon**.

Use PostgreSQL to investigate an idempotency mechanism.

Each event should have a unique:

```text
event_id
```

Experiment with a table conceptually similar to:

```text
processed_events
----------------
event_id
processed_at
```

Investigate:

* unique constraints
* race conditions
* transaction boundaries
* when the event should be marked processed
* what happens if the process crashes
* the fundamental difficulty of coordinating a database transaction with an external Discord request

I specifically want to understand why:

```text
PostgreSQL transaction
+
Discord HTTP request
```

cannot simply be treated as one atomic transaction.

This should become an important distributed-systems interview lesson.

---

# Experiment 9: Discord Rate Limiting

Create an artificial Discord rate-limit scenario if necessary.

Generate a burst of events.

Observe:

```text
Kafka backlog
     ↑
     │
     │
Discord rate limit
     ↓
Consumer slows
```

Measure consumer lag.

Understand Kafka as a **buffer** rather than simply a queue.

---

# Experiment 10: Retry and Exponential Backoff

Implement retry handling in the Discord delivery service.

Experiment with:

* immediate retry
* fixed delay
* exponential backoff
* exponential backoff with jitter

Demonstrate why jitter is useful when many clients retry simultaneously.

Compare this with the original architecture where 20 Lambdas independently retry.

---

# Experiment 11: Rate Limiter

Implement a centralized rate limiter in the Discord delivery service.

Experiment with different limits.

Observe:

* throughput
* latency
* backlog
* consumer lag
* Discord 429s

Understand:

> Retry handles failure after it occurs; rate limiting attempts to prevent the failure.

---

# Experiment 12: Circuit Breaker

Implement a circuit breaker.

Use states:

```text
CLOSED
   ↓
OPEN
   ↓
HALF-OPEN
   ↓
CLOSED
```

Deliberately make Discord fail.

Observe:

* when the circuit opens
* whether requests stop
* what happens to Kafka
* what happens to consumer lag
* how recovery works
* what happens when Discord becomes healthy again

I should be able to explain the difference between:

**retry vs. rate limiter vs. circuit breaker vs. Kafka buffering.**

---

# Experiment 13: Dead Letter Topic

Introduce a Kafka Dead Letter Topic.

Use an intentionally malformed or permanently failing event.

Experiment with:

```text
normal topic
    ↓
consumer
    ↓
retry
    ↓
retry exhausted
    ↓
DLT
```

Inspect the DLT directly.

Understand:

* what a poison message is
* why endlessly retrying one message can be dangerous
* why a DLT exists
* how to inspect a failed event
* how a DLT event could eventually be replayed

Then deliberately replay the event after fixing the problem.

---

# Experiment 14: Kafka Backlog and Recovery

Make Discord unavailable for several minutes.

Continue producing events.

Observe:

```text
Kafka backlog ↑
consumer lag ↑
```

Restore Discord.

Observe:

```text
consumer resumes
     ↓
backlog decreases
     ↓
lag returns toward zero
```

Measure recovery time.

Understand how this differs from direct Lambda-to-Discord communication.

---

# Experiment 15: Consumer Rebalancing

Run multiple consumers in a consumer group.

Kill one.

Observe:

* partition reassignment
* consumer group membership
* processing behavior
* lag

Add a new consumer.

Observe rebalancing again.

The goal is to make consumer rebalancing something I have actually witnessed rather than something I have merely read about.

---

# Experiment 16: Persistence

Stop Kafka.

Restart Kafka.

Verify that messages remain available.

Inspect Kafka's persistent storage.

Understand:

* broker persistence
* logs
* retention
* what survives a restart
* what does not

---

# Experiment 17: Replication

If practical in the learning environment, create multiple Kafka brokers.

Experiment with replication.

Then deliberately stop a broker.

Observe what happens.

Understand:

* replication factor
* leader
* followers
* leader election
* availability
* durability

Explicitly distinguish this from the initial single-broker development environment.

---

# Experiment 18: Observability

Add metrics for:

```text
events produced
events consumed
consumer lag
processing latency
retry count
429 count
circuit-breaker state
DLT count
duplicate events
```

Create dashboards or simple visualizations where useful.

I should be able to look at the system and answer:

> "Is Kafka healthy?"

and:

> "Why aren't Discord notifications arriving?"

---

# Experiment 19: Failure Game Day

Once the system works, deliberately break it.

Perform experiments such as:

1. Kill the Discord consumer.
2. Restart it.
3. Make Discord unavailable.
4. Generate 100 events quickly.
5. Generate 1,000 events.
6. Force 429s.
7. Kill Kafka.
8. Restart Kafka.
9. Kill a consumer during processing.
10. Produce a poison message.
11. Trigger the circuit breaker.
12. Recover Discord.
13. Replay a DLT event.

For every failure, inspect:

* Kafka
* offsets
* consumer groups
* consumer lag
* PostgreSQL
* logs
* metrics

Then explain the recovery behavior.

---

# Production Architecture Evaluation

After the experiments, compare the three architectures:

## Option A

```text
Lambda → Discord
```

with:

* exponential backoff
* rate limiting if appropriate
* circuit breaker

## Option B

```text
Lambda → SQS → Discord Worker
```

with:

* retries
* SQS visibility timeout
* dead-letter queue
* rate limiting
* circuit breaker
* idempotency

## Option C

```text
Lambda → Kafka → Discord Worker
```

with:

* partitions
* consumer groups
* offsets
* retries
* DLT
* rate limiting
* circuit breaker
* idempotency

For each option evaluate:

* reliability
* complexity
* operational burden
* cost
* scalability
* observability
* failure behavior
* replay capabilities
* AWS integration
* developer experience
* suitability for the current workload
* suitability if the system grows

Do not assume Kafka wins.

The final production recommendation should emerge from the analysis.

---

# Production Hardening

If Kafka remains the selected architecture, investigate:

* TLS
* authentication
* authorization
* firewall/network security
* AWS-to-Kafka connectivity
* secrets management
* backups
* disk capacity
* retention policies
* broker monitoring
* Kafka upgrades
* disaster recovery
* high availability

Do not implement these blindly.

For each one, explain the production problem it solves.

---

# Interview Preparation

After each major experiment, create a short interview lesson.

For example:

### Question

> Why did you introduce Kafka?

I should eventually be able to answer:

> "We had multiple independent Lambda producers communicating directly with a rate-limited external service. Retries with exponential backoff handled individual failures, but they didn't provide centralized control over burst traffic. Kafka allowed us to decouple event production from delivery, buffer bursts, and let a dedicated consumer control downstream delivery."

Then challenge that answer:

> "Why not SQS?"

> "Why not just use exponential backoff?"

> "Why not put a rate limiter in front of Discord?"

> "Why Kafka for only 100 events/day?"

> "How did you handle duplicate messages?"

> "What happens if the consumer dies after Discord accepts a message?"

> "How did you choose your partition count?"

> "What happens when you add more consumers?"

> "How do you know your Kafka consumer is falling behind?"

> "What happens when Discord is down for an hour?"

I want to be able to answer these from actual experience.

---

# Rules for the Mentor

1. **Don't hide complexity.**
2. **Don't claim guarantees that the system doesn't actually provide.**
3. **Make me inspect the system whenever possible.**
4. **Prefer experiments over explanations.**
5. **Ask me to predict behavior before experiments.**
6. **Don't implement everything at once.**
7. **Keep the production architecture separate from the learning environment.**
8. **Point out when a simpler architecture would be better.**
9. **Explain tradeoffs rather than declaring one technology superior.**
10. **Frequently connect the lesson to distributed-systems principles.**
11. **Keep implementation steps small enough that I understand what changed.**
12. **Use my existing Terraform/AWS project rather than creating an unrelated toy application where practical.**

The ultimate goal is not merely to have a working Kafka deployment.

The goal is for me to be able to say:

> "I designed, built, operated, broke, observed, and recovered a Kafka-based event pipeline."

And for that statement to be true.

