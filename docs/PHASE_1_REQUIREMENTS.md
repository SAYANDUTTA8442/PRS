# Phase 1 — Requirements Baseline

**Project:** RAIL-PRS  
**Version:** 0.2.0  
**Status:** Baseline approved for prototype development  
**Purpose:** Academic software engineering project  
**Deployment:** Local Docker  
**Interfaces:** Passenger portal and administrator dashboard  
**Load-test target:** 1,000 simulated concurrent users

## 1. Problem statement

The prototype will demonstrate how a railway reservation application can search scheduled train runs, expose availability, allocate physical berths across non-overlapping journey segments, create PNR-backed reservations, and provide administrative management functions.

The system is an educational simulation. It does not reproduce every Indian Railways rule and does not integrate with official railway infrastructure.

## 2. Stakeholders and actors

- Passenger: searches trains, checks availability, creates and views bookings, requests cancellation.
- Reservation administrator: manages stations, trains, schedules, coaches, berths, and operational data.
- System administrator: manages application configuration, access and audit.
- Simulated payment provider: returns deterministic success/failure outcomes for development.
- Developer/tester: seeds data, runs tests and load scenarios.

## 3. Scope

### In scope
- Station and train master data.
- Dated train runs and ordered stops.
- Coach and berth inventory.
- Train search and availability enquiry.
- Passenger booking and PNR.
- Segment-based berth occupancy.
- Basic cancellation workflow.
- Passenger and admin UI shells.
- Local Docker deployment.
- Automated tests and load-test scenario.

### Out of scope for initial milestone
- Live IRCTC/CRIS/Indian Railways integration.
- Real payment collection or refunds.
- Aadhaar or government identity verification.
- Production Tatkal policy, quota policy and concessions.
- Real-time railway operations, charting integrations, ticket printing.
- Production HA/DR and multi-region deployment.

## 4. Functional requirements

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---|---|
| FR-01 | Passenger registration/authentication | High | Auth tests and protected endpoints |
| FR-02 | Search trains by source, destination and date | High | API integration test |
| FR-03 | Maintain station/train/stop master data | High | Admin CRUD tests |
| FR-04 | Maintain dated train runs and run stops | High | Schedule tests |
| FR-05 | Maintain coaches and physical berths | High | Inventory tests |
| FR-06 | Query class/segment availability | Critical | Segment overlap tests |
| FR-07 | Allocate berth without overlapping occupancy | Critical | DB exclusion constraint test |
| FR-08 | Create booking and PNR | Critical | Reservation integration test |
| FR-09 | Support multiple passengers per booking | High | Group booking tests |
| FR-10 | Support RAC and waiting list | High | Queue policy tests (later milestone) |
| FR-11 | Cancel reservation and release eligible occupancy | High | Cancellation transaction tests |
| FR-12 | Simulate payment outcomes | High | Payment state-machine tests |
| FR-13 | Prepare versioned reservation chart | Medium | Chart snapshot tests |
| FR-14 | Provide admin dashboard | High | UI/API smoke tests |
| FR-15 | Maintain audit trail | High | Audit event tests |

## 5. Non-functional requirements

- NFR-01 Consistency: overlapping confirmed allocations of one berth on one run must be rejected by the database.
- NFR-02 Concurrency: correctness must hold across multiple API processes; in-process locks are not an integrity mechanism.
- NFR-03 Idempotency: booking/payment retry semantics must prevent duplicate business effects.
- NFR-04 Security: passwords must be hashed; privileged routes require role checks; secrets must be externalized.
- NFR-05 Privacy: collect minimum passenger data and avoid storing sensitive identity documents in the prototype.
- NFR-06 Observability: structured logs, health checks, request IDs and measurable latency.
- NFR-07 Maintainability: modular code, migrations, typed schemas and automated tests.
- NFR-08 Reproducibility: local environment starts from documented Docker Compose commands.
- NFR-09 Performance: provide a Locust scenario for up to 1,000 simulated users; report measured results rather than assuming the target is achieved.
- NFR-10 Recovery: database volume persistence and documented backup/restore procedure.

## 6. Core business rules

1. A train run is a particular train operating on a particular journey date.
2. A station's route position is represented by a sequence number.
3. A passenger journey occupies a half-open segment `[source_sequence, destination_sequence)`.
4. Two passengers may use the same physical berth only if their occupied segments do not overlap.
5. The database is the authority for berth ownership; cache results are advisory only.
6. A booking can contain multiple passengers; each passenger receives an individual reservation status.
7. RAC and waiting-list passengers do not occupy a confirmed physical berth until promoted/allocated.
8. Cancellation and occupancy release must be atomic with the reservation state transition.
9. Payment callbacks must be idempotent; external payment calls must not be made while holding a long-running database transaction.
10. PNRs are unique, non-guessable enough for the prototype and must not expose sequential internal database IDs.

## 7. Primary use cases

- UC-01 Search trains between two stations on a date.
- UC-02 View class availability for a requested segment.
- UC-03 Book one or more passengers.
- UC-04 Retrieve booking by PNR.
- UC-05 Cancel an eligible passenger reservation.
- UC-06 Admin creates train/run/coach/berth master data.
- UC-07 Admin inspects bookings and operational inventory.

## 8. Acceptance gates

The prototype is not accepted until:
- migrations run on a clean database;
- seed script is repeatable or safely detects existing seed records;
- API and UI start using documented commands;
- overlapping berth allocations are rejected under concurrent transactions;
- non-overlapping allocations on the same berth are allowed;
- cancellation releases only the cancelled passenger's occupancy;
- tests cover success, failure and retry paths;
- the 1,000-user load target is measured on a documented machine and results are recorded.

## 9. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Incorrect segment model | Use route sequence and half-open ranges consistently |
| Race conditions | PostgreSQL exclusion constraint and transaction retries |
| Payment/booking split-brain | Explicit state machine, idempotency and reconciliation |
| Overclaiming railway policy fidelity | Label all rules as prototype assumptions |
| Local hardware limits | Report actual load-test capacity and bottlenecks |
| Sensitive passenger data | Data minimization and hashed credentials |

## 10. Baseline change control

Any change to scope, business rules, schema or API contracts must update this document and the corresponding design/test artefacts. The approved baseline is version 0.1.0.
