# Decisions

- **Development restart:** implementation begins with a clean project skeleton; no code or database setup is carried over from the earlier MySQL-based implementation.
- **Persistence:** MongoDB Atlas is selected instead of MySQL. The official asynchronous PyMongo client will be used.
- **Architecture:** the four-engine separation remains: E1 concurrency, E2 allocation/conflicts, E3 persistence, and E4 communication/orchestration.
- **Implementation order:** deliver the student workflow first. Admin requirements FR-15, FR-16, and FR-17 remain in S1 but are deferred.
- **E1 watchdog:** M5 watchdog work is intentionally deferred.
- **Ownership:** one developer owns implementation; feedback from other team members does not imply they are implementing separate code.
- **Scope discipline:** this initial task provides contracts, health/readiness, app setup, frontend route placeholders, tests, and documentation only. Planned features must not be represented as implemented.
- **Time policy:** external timestamps must include an offset; shared interval contracts normalize them to UTC. Intervals are half-open.
- **Pending rules:** booking duration, court hours/count, equipment stock, sport player limits, overnight booking, persistence schema, and index definitions remain **TO BE FINALIZED**.
