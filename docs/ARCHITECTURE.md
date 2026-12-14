# Architecture

The backend is one FastAPI application with four internal engines. E4 is the HTTP boundary and coordinates engines; it does not own locking algorithms, allocation rules, or persistence. One E1 registry and one calendar broadcaster are created per FastAPI application process.

## Engine responsibilities

- **E1 — Concurrency:** `InMemoryConcurrencyService` maintains court-specific half-open interval locks under one `asyncio.Lock`. It uses unique UUID tokens, a bounded FIFO waiter queue, a three-second default timeout, cancellation cleanup, and invalid-token protection. It is process-local; unique MongoDB minute claims enforce cross-process correctness.
- **E2 — Allocation & Conflict:** builds seven local-day calendars from configured hours and authoritative reservations; splits intervals into FREE, BOOKED, MY_BOOKING, or BLOCKED; validates free interval containment, player limits, and equipment availability; and merges adjacent compatible intervals. No MongoDB access is performed in E2.
- **E3 — Persistence:** uses official asynchronous PyMongo, creates idempotent indexes, initializes the six required sport documents, persists registration/authentication, reads catalogs and calendars, and owns atomic booking/cancellation transaction code, minute claims, and equipment allocations.
- **E4 — Communication:** exposes public catalog/calendar routes and authenticated profile, password, booking, and cancellation routes. It validates CSRF and same-origin requests, calls E2 before E1, calls E3 while holding an E1 lock, releases locks in `finally`, and publishes calendar changes only after commit.

## Booking control flow

1. E4 authenticates the student from an opaque server-side session cookie.
2. E2/E4 checks the selected court, local seven-day window, currently FREE interval, and configured player rules.
3. E4 acquires the court interval lock in E1 with a bounded wait.
4. E3 revalidates facility configuration in MongoDB and atomically inserts the booking, every UTC minute claim, and requested equipment-unit claims in one transaction.
5. E4 releases the lock in `finally`. Availability is rebuilt from committed MongoDB state, so no derived cache invalidation is required.
6. E4 publishes a best-effort WebSocket notification after commit. Clients also poll every five seconds so other processes remain visible.

Equipment uses unit-minute claims with a unique `(equipment_id, slot_date, minute_index, unit_index)` index. The transaction selects unit indices free for every minute in the requested interval. A final shortage aborts the transaction and returns an explicit equipment-unavailable response.

## Time, identity, and limits

Intervals are non-empty, half-open `[start, end)` intervals with offset-aware inputs normalized to UTC. Booking boundaries must be whole minutes. Cross-midnight bookings are rejected in the court's local timezone; minute claims use UTC dates and minute indexes. Courts require an IANA timezone and configured local opening/closing times. Overnight opening hours are not supported.

Public sport, court, booking, and equipment identifiers are UUID strings. Student ownership is derived from the authenticated USN, never supplied in the booking body.

The implementation requires a MongoDB deployment supporting multi-document transactions. E1 is not a distributed lock, so E3 unique claims remain authoritative. No real Atlas connectivity or transaction run has been verified in this workspace.
