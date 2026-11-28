# ADR-005: Decouple Event Production from Discord Delivery

**Status:** Draft
**Date:** 2026-09-09

## Context

The system currently consists of approximately 20 AWS Lambda functions deployed using Terraform.

When a Lambda completes work, it sends notifications directly to Discord.

Each Lambda currently produces two kinds of notifications:

1. An article notification containing an article of interest, sent to an events Discord channel.
2. A job-status notification such as "job completed, 10 articles found," sent to a status Discord channel.

The current architecture is approximately:

```text
Lambda 1 ──┐
Lambda 2 ──┤
Lambda 3 ──┤
...        ├──→ Discord
Lambda 20 ─┘
```

The system currently experiences HTTP 429 responses from Discord.

The immediate problem is not overall throughput. The system produces approximately 100 events per day. The problem is that multiple Lambdas can complete at approximately the same time, creating bursts of requests against a rate-limited external service.

The existing system already has retry mechanisms, including exponential backoff.

The architectural question is therefore:

> Is retrying from each Lambda sufficient, or should event production be decoupled from Discord delivery?

## Decision

We will investigate and prototype an asynchronous event-delivery architecture in which Lambda functions publish events to an intermediary messaging system and a dedicated Discord delivery service consumes those events.

The initial technology under consideration is Apache Kafka.

The proposed architecture is:

```text
                         AWS
┌─────────────────────────────────────────────────────┐
│                                                     │
│ Lambda 1 ──┐                                        │
│ Lambda 2 ──┤                                        │
│ Lambda 3 ──┤──→ Kafka ──→ Discord Delivery Service │
│ ...        │                         │               │
│ Lambda 20 ─┘                         ▼               │
│                                      Discord         │
└─────────────────────────────────────────────────────┘
```

The producer Lambdas will be responsible only for publishing an event representing completed work.

The Discord delivery service will own:

* Discord communication
* rate limiting
* retries
* exponential backoff
* circuit breaking
* delivery failure handling
* idempotency
* Kafka offset management

This separates the concerns of **producing an event** and **delivering an external notification**.

## Why introduce an intermediary?

Direct Lambda-to-Discord communication has an important architectural property:

> Every producer independently participates in managing the downstream service's availability and rate limits.

For example, if 20 Lambdas complete simultaneously:

```text
20 Lambdas
    │
    ├── request
    ├── request
    ├── request
    ...
    └── request
          ↓
       Discord
          ↓
        429
          ↓
20 independent retry mechanisms
```

Exponential backoff reduces the problem but does not provide centralized coordination.

The retry behavior of one Lambda is independent of the other 19 Lambdas.

An intermediary allows the architecture to become:

```text
20 Lambdas
     │
     ▼
   Kafka
     │
     ▼
One controlled delivery service
     │
     ▼
   Discord
```

Kafka can absorb bursts while the consumer controls the rate at which Discord receives requests.

However, this benefit must be weighed against the substantial additional complexity introduced by Kafka.

## Important distinction: rate limiting vs. buffering

These are separate concerns.

### Retry with exponential backoff

Answers:

> "What should this request do after Discord temporarily rejects it?"

### Rate limiter

Answers:

> "How fast should we send requests to Discord?"

### Circuit breaker

Answers:

> "Should we stop calling Discord because it appears to be unhealthy?"

### Kafka/SQS

Answers:

> "Where should events wait while the downstream system cannot process them?"

These mechanisms can be combined.

Kafka is therefore **not a replacement for retries or circuit breaking**.

A Kafka-based architecture would still require those mechanisms in the Discord consumer.

## Event types

The system currently produces two categories of Discord notification:

* Article events
* Job-status events

These do not necessarily need to become separate Kafka topics.

They can initially be represented as different event types within the same event stream.

For example:

```json
{
  "event_id": "...",
  "event_type": "article_found",
  "created_at": "...",
  "payload": {}
}
```

and:

```json
{
  "event_id": "...",
  "event_type": "job_completed",
  "created_at": "...",
  "payload": {
    "article_count": 10
  }
}
```

The distinction matters because the consumer may eventually want different handling, routing, retry policies, or monitoring for different event types.

The initial design will avoid unnecessary topic proliferation unless a concrete requirement emerges.

## Ordering

Ordering is not currently a requirement.

Events may therefore be processed independently.

Kafka partitions will primarily be used to experiment with:

* parallelism
* consumer groups
* consumer assignment
* rebalancing
* consumer lag

If ordering requirements emerge later, a Kafka message key can be introduced to ensure related events are assigned to the same partition.

## Delivery semantics

The system has an important requirement:

> Events must not be lost.

However, duplicate Discord notifications are **not acceptable**.

This creates a distributed-systems challenge.

Kafka consumers generally use at-least-once processing semantics.

A failure can occur after Discord accepts a message but before Kafka records that the message was successfully processed:

```text
Kafka
  ↓
Consumer
  ↓
Discord ✓
  ↓
consumer crashes
  ↓
offset not committed
  ↓
event delivered again
  ↓
Discord
```

Therefore, simply using Kafka does not guarantee exactly-once Discord delivery.

The system will use an explicit idempotency mechanism.

Each event will have a globally unique `event_id`.

The PostgreSQL database hosted on Neon will be considered as the initial location for durable idempotency state.

A possible implementation is:

```text
event_id
   ↓
PostgreSQL
   ↓
already delivered?
   │
   ├── yes → do not send again
   │
   └── no → send to Discord
```

The exact transactional strategy will be determined during implementation because there is an important limitation:

> Recording "Discord accepted the message" and recording "this event has been delivered" are two separate systems and cannot automatically be made one atomic transaction.

The implementation must therefore explicitly address failures between those operations.

This is an area for experimentation rather than assuming that Kafka provides exactly-once external side effects.

## Retry and backoff

The Discord delivery service will use retries with exponential backoff for transient failures.

Discord HTTP 429 responses will be handled according to Discord's rate-limit response information.

Retries should not continue indefinitely without a policy.

The system will eventually distinguish between:

* transient failures
* rate-limit failures
* permanent failures
* malformed/unprocessable events

## Circuit breaker

A circuit breaker will be investigated as a complementary mechanism.

The intended states are:

```text
             failures
 CLOSED ─────────────────→ OPEN
    ▲                        │
    │                        │ cooldown
    │                        ▼
    └──── success ←──── HALF-OPEN
```

When Discord is repeatedly failing, the consumer should stop making requests for a period rather than continuing to hammer the downstream service.

Events remain buffered while the circuit is open.

The circuit breaker will be implemented and deliberately tested as part of the learning exercise.

## Dead Letter Topic

A Dead Letter Topic (DLT) will be investigated for events that cannot successfully be processed after the configured retry policy.

For example:

```text
Kafka
  ↓
Discord Consumer
  │
  ├── success → commit offset
  │
  ├── transient failure → retry
  │
  └── permanent/repeated failure
             ↓
          DLT
```

A DLT prevents one problematic event from repeatedly blocking normal processing.

The DLT event should retain enough information to diagnose the problem and potentially replay the event after the underlying problem is fixed.

## Partitioning and consumer groups

Kafka will initially use multiple partitions so the system can be used to experimentally understand Kafka's scaling model.

Experiments will include:

* one partition / one consumer
* multiple partitions / one consumer
* multiple partitions / multiple consumers
* more consumers than partitions
* consumer failure
* consumer rebalancing
* consumer lag

The production design will not automatically equate "more partitions" with "better."

Partition count will be treated as an architectural scaling decision.

## Hosting

The initial Kafka deployment will prioritize low cost and hands-on operational experience.

The proposed development/prototype environment is:

```text
Oracle Cloud Always Free VM
        │
        └── Docker
             ├── Kafka
             └── Discord Delivery Service
```

Kafka and the Discord delivery service will be placed in separate containers to maintain separation of concerns.

Kafka will use persistent storage.

The architecture should eventually be evaluated for production suitability, including:

* VM failure
* Kafka broker failure
* disk failure
* backups
* authentication
* TLS
* network security
* monitoring
* upgrades
* high availability

A single-broker deployment is not considered highly available and is appropriate initially for experimentation, not as a production availability architecture.

## AWS integration

The existing application remains AWS-based.

AWS Lambda functions will publish events to Kafka hosted outside AWS.

This introduces an additional architectural concern:

```text
AWS Lambda
     │
     │ Internet/network
     ▼
Kafka
```

Connectivity, authentication, encryption, and network security must therefore be addressed before the system is considered production-ready.

## Observability

The system will monitor at least:

* events produced
* events consumed
* consumer lag
* processing latency
* retry count
* Discord 429 responses
* Discord failures
* circuit-breaker state
* DLT events
* duplicate/idempotency detections

The objective is not merely to make the system work, but to make its behavior observable during failure and recovery.

## Alternatives considered

### Alternative A: Direct Lambda → Discord with retries

```text
Lambda → Discord
           ↑
           └── retry + exponential backoff
```

This is the simplest solution.

Advantages:

* no additional infrastructure
* lowest cost
* very low operational complexity
* existing retry mechanism can be extended
* appropriate for low-volume workloads

Disadvantages:

* each Lambda independently interacts with Discord's rate limit
* concurrent retries can still create bursts
* Discord concerns remain coupled to every producer
* no centralized buffering
* more difficult to implement centralized rate control

This remains a legitimate production option.

Kafka should not be introduced merely because Discord returns occasional 429 responses.

### Alternative B: Centralized Discord delivery service

A middle ground is to create a dedicated Discord delivery service without Kafka:

```text
Lambda
  ↓
Delivery mechanism
  ↓
Discord Worker
  ↓
Discord
```

The worker could implement:

* centralized rate limiting
* exponential backoff
* circuit breaking
* idempotency
* retry handling

This addresses the distributed retry problem without introducing Kafka's full complexity.

This option should be evaluated before committing to Kafka as production infrastructure.

### Alternative C: AWS SQS

```text
Lambda
   ↓
SQS
   ↓
Discord Worker
   ↓
Discord
```

SQS is an AWS-native durable queue and is particularly well suited to this problem.

Advantages:

* fully managed by AWS
* durable
* simple operational model
* native Lambda integration
* retry handling
* dead-letter queues
* inexpensive at this workload
* no Kafka broker to operate

Disadvantages:

* fewer Kafka-specific concepts to learn
* less suitable if the goal is to gain hands-on Kafka experience
* different semantics and capabilities from an event-streaming platform

SQS may ultimately be the preferred production technology if the only business requirement is reliable asynchronous Discord delivery.

### Alternative D: Kafka

```text
Lambda
   ↓
Kafka
   ↓
Discord Worker
   ↓
Discord
```

Advantages:

* durable event buffer
* partitions
* consumer groups
* replay
* consumer lag
* scalable event streaming
* strong learning value
* allows producers and consumers to evolve independently

Disadvantages:

* significantly more operational complexity
* requires persistent infrastructure
* requires Kafka expertise
* network/security considerations
* substantially more infrastructure than required by current traffic
* requires additional work to achieve production-grade availability

Kafka is therefore justified only if its additional capabilities and/or architectural value outweigh its operational cost.

## Decision rationale

The immediate problem can probably be solved without Kafka.

The reason for investigating Kafka is that the system presents a useful real-world event-streaming problem:

* multiple independent producers
* bursty production
* rate-limited downstream service
* asynchronous processing
* durable delivery requirement
* retries
* failure recovery
* consumer scaling
* observability

The project will therefore use Kafka as a **deliberate architectural experiment**, while explicitly comparing it against simpler production alternatives.

The final production decision will be based on the results of that comparison rather than assuming Kafka is inherently the correct solution.

## Learning objective

Every major infrastructure feature introduced by this project must have a corresponding hands-on learning exercise.

The objective is not simply to implement Kafka features, but to deliberately manipulate the system and observe their behavior.

Experiments should include:

* changing partition counts
* adding/removing consumers
* observing consumer lag
* killing consumers during processing
* restarting consumers
* forcing Discord 429 responses
* making Discord unavailable
* triggering the circuit breaker
* allowing the Kafka backlog to grow
* restoring Discord and observing backlog recovery
* generating duplicate processing scenarios
* inspecting PostgreSQL idempotency records
* sending poison messages to the DLT
* replaying DLT events
* examining Kafka offsets
* observing consumer rebalancing

For each experiment, the engineer should inspect the relevant Kafka state, application logs, metrics, and PostgreSQL records and document what actually happened.

This hands-on experimentation is considered a first-class deliverable of the project.

## Future decisions

The following remain open:

1. Kafka versus SQS versus a simpler centralized delivery service.
2. Exact Kafka partition count.
3. Kafka authentication and TLS.
4. AWS-to-Kafka network architecture.
5. Exact idempotency implementation.
6. Retry limits and backoff strategy.
7. Circuit-breaker thresholds and cooldown.
8. DLT retry and replay policy.
9. Kafka backup and recovery strategy.
10. Production high-availability architecture.
11. Kafka monitoring and alerting.
12. Event schema and schema evolution.
13. Whether Kafka remains the permanent event backbone or is ultimately replaced by a simpler AWS-native solution.

## Expected outcome

The project should produce both:

1. A working production-oriented asynchronous notification architecture.
2. Demonstrable hands-on understanding of distributed event-processing concepts.

The resulting system should allow the engineer to explain not only **how Kafka works**, but also **why Kafka might or might not be the appropriate architectural choice for a given problem**.

