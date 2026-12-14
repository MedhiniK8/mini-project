# Decisions

- **Development restart:** implementation begins with a clean project skeleton; no code or database setup is carried over from the earlier MySQL-based implementation.
- **Persistence:** MongoDB Atlas is selected instead of MySQL. The official asynchronous PyMongo client will be used.
- **Architecture:** the four-engine separation remains: E1 concurrency, E2 allocation/conflicts, E3 persistence, and E4 communication/orchestration.
- **Implementation order:** deliver the student workflow first. Admin requirements FR-15, FR-16, and FR-17 remain in S1 but are deferred.
- **E1 watchdog:** M5 watchdog work is intentionally deferred.
- **Ownership:** one developer owns implementation; feedback from other team members does not imply they are implementing separate code.
- **Registration validation:** USNs are normalized to lowercase and must use prefix `01FE`, a current or preceding-three-year admission code, an approved branch, and a serial from `001` to `999`. The generated address is `<normalized-usn>@gmail.com`; the selected branch must match the USN.
- **Registration fields:** names are 2–100 Unicode letters and permitted spaces/hyphens/apostrophes/periods without leading/trailing whitespace or consecutive spaces. Indian mobile numbers are exactly 10 digits beginning 6–9, without country codes or separators.
- **Password policy:** passwords must be at least eight characters, cannot be empty or whitespace-only, may contain internal spaces and any character classes, and must match confirmation exactly. Argon2id hashes are persisted; plaintext and confirmation are not.
- **Email verification:** OTP and email verification are not used in registration.
- **Student workflow:** registration, server-side sessions, catalog/calendar reads, booking, equipment allocation, cancellation, and student settings are implemented. Admin requirements FR-15, FR-16, and FR-17 and the E1 watchdog remain deferred.
- **Time policy:** external timestamps must include an offset; shared interval contracts normalize them to UTC. Intervals are half-open and bookings must align to whole minutes. Cross-midnight intervals in a court's local timezone are rejected.
- **Booking setup:** booking requires configured courts, capacity, operating hours, sport player limits, and equipment inventory. Approved player limits and capacities are MongoDB data, not code defaults; the catalog seed invents no operational values. Booking duration has no configured minimum or maximum beyond valid whole-minute intervals within operating hours.
- **Persistence status:** MongoDB collections, transaction-backed booking/cancellation, and idempotent indexes are implemented, but Atlas connectivity, transaction support, and real persistence have not been verified against an isolated test database.
