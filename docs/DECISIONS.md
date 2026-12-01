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
- **Scope discipline:** registration data validation and persistence are implemented. Other planned features must not be represented as implemented.
- **Time policy:** external timestamps must include an offset; shared interval contracts normalize them to UTC. Intervals are half-open.
- **Pending rules:** booking duration, court hours/count, equipment stock, sport player limits, overnight booking, persistence schema, and index definitions remain **TO BE FINALIZED**.
