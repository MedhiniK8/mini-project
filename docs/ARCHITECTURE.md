# Architecture

The backend is one FastAPI application with four internal engines. E4 is the HTTP boundary and coordinates the engines; it does not own locking algorithms, allocation rules, or persistence.

## Engine responsibilities

- **E1 — Concurrency (Operating Systems):** one shared `ConcurrencyService` will provide `acquire(interval, resource_id)`, `acquire_with_wait(interval, resource_id, timeout=3.0)`, and `release(token)`. M1–M4 and the M5 watchdog are not implemented; no lock is granted by this skeleton. FR-10, NFR-01, and NFR-04 depend on E1.
- **E2 — Allocation & Conflict (Data Structures & Algorithms):** owns court operating-hour checks, seven-day availability, half-open interval containment, player-count checks, equipment availability previews, free/booked/blocked interval representation, splitting after booking, and merging after cancellation. E2 returns validation/availability results and does not perform synchronization or database writes. Business rules remain **TO BE FINALIZED**.
- **E3 — Data Persistence (DBMS):** owns asynchronous MongoDB client lifecycle, student registration persistence, atomic booking transactions, unique slot-claim protection, transaction-safe equipment allocation, cancellation/inventory release, and future authentication persistence. Student registration writes and unique indexes are implemented; other repositories and writes are planned.
- **E4 — Communication (Web & Networks):** owns HTTP routes, registration validation, future login/session handling, student catalog/calendar/booking/cancellation orchestration, HTTP error mapping, live updates, and logout. Student registration, health, and readiness routes are implemented. Email OTP/verification is not part of registration.

## Planned booking control flow

1. E4 authenticates the student and parses the shared `BookingRequest`.
2. E4 asks E2 for preliminary validation.
3. E4 acquires an E1 lock for the court and interval.
4. E4 asks E3 to create the booking and related allocations in one transaction.
5. E4 releases the lock, then asks E2 to synchronize derived availability.
6. E4 returns confirmation and publishes a live calendar update.

Failure paths, idempotency, lock recovery, notification delivery, and final business rules are **TO BE FINALIZED**. No steps above are implemented by this skeleton.

## Time and identity policy

Intervals are non-empty, half-open `[start, end)` intervals. Inputs must include a timezone offset and are normalized to UTC in the shared contract. Court, sport, booking, and equipment public identities use UUIDs; user identity is a campus-style string and is supplied by future server-side authentication context, never by a booking request.

The database/repository boundary will explicitly serialize UUIDs to a chosen MongoDB representation and deserialize them back to domain UUIDs. ObjectId is not a public API identity.
