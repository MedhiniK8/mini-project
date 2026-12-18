# S1 requirements mapping

“Implemented” identifies code and evidence. Most unit tests use fakes; the Atlas/browser evidence below used temporary isolated MongoDB databases with synthetic operating values and did not modify the development bookings.

| Requirement | Primary engine | Implementation and evidence | Remaining limitation |
|---|---|---|---|
| FR-01 Registration; no OTP | E4/E3 | Validation, unique USN/email indexes, Argon2id; live isolated Atlas registration returned only the generated email | No OTP by design |
| FR-02 Login/logout/session | E4/E3 | HttpOnly cookie and CSRF flow exercised through the real browser and isolated Atlas | No production identity provider |
| FR-03 Public sports/catalog | E4/E3 | Development API and browser return all six MongoDB sports, 12 courts, and seeded equipment | None for catalog reads |
| FR-04 Court selection/calendar | E4/E2/E3 | Browser selects MongoDB sports/courts and loads the configured calendar; approved limits/capacities are persisted on existing records | None for the current approved development configuration |
| FR-05 Seven-day calendar | E2/E4 | Development API returns today plus six days in `Asia/Kolkata`; each unreserved day has one FREE interval from 06:00 to 20:00 | None for the approved schedule |
| FR-06 Calendar states | E2/E3 | Isolated Atlas integration verified FREE, BOOKED, MY_BOOKING, BLOCKED, and free-interval merge after cancellation | No real development reservations or admin blocks exist |
| FR-07 Time selection | E2/E4 | Isolated Atlas transaction stored 10:00–10:30 local time as 30 UTC-normalized minute claims | No DST-specific Atlas scenario |
| FR-08 Player count | E2/E3 | Positive minimum, maximum >= minimum, and per-court capacity are validated from MongoDB by E2/E3; protected facility APIs persist editable values | No full administration dashboard yet |
| FR-09 Optional equipment | E2/E3/E4 | Isolated Atlas tests verified equipment reservation, stock conflict, rollback, and release on cancellation | None for the current configured development facility |
| FR-10 Concurrent confirmation | E1/E3/E4 | Isolated Atlas transactions, duplicate-claim rollback, idempotency, and unique per-minute indexes verified | No high-load concurrent stress test |
| FR-11 Split/merge intervals | E2 | Isolated calendar split at a booking and merged its free portions after cancellation | None for tested paths |
| FR-12 Confirmation | E4/E3 | Browser received confirmation only after MongoDB persisted the booking | Test used isolated database |
| FR-13/14 Calendar refresh/live updates | E4 | Browser calendar refreshed to MY_BOOKING and then FREE after cancellation | WebSocket is process-local; multi-process delivery not tested |
| FR-18 Cancellation | E1/E3/E4 | Browser cancellation updated My Bookings and removed minute/equipment claims in Atlas | Test used isolated database |
| Settings | E4/E3 | Name/mobile update; identity fields read-only; password change revokes other sessions | Not verified against Atlas in this run |
| About Us | Frontend | Public page without invented institutional details | None |
| FR-15/16/17 Administration | E4/E3/React | Protected session-based Admin pages cover the dashboard, announcements, read-only bookings, blockouts, sport limits, court configuration, and equipment management; legacy bearer-token facility endpoints remain available | Replica-set startup, transaction, and concurrency integration tests require `TEST_MONGODB_URI` and were skipped during this audit |

## Facility setup state

The development database has six sports, 12 courts, and five approved equipment records with initial stock: Basketball 9, Badminton sets 2, Table Tennis sets 3, Squash sets 2, Volleyball 1, and no Kabaddi equipment. The approved `Asia/Kolkata` 06:00–20:00 schedule is configured for every day on all courts. Approved player limits and individual court capacities are stored in the existing MongoDB records and can be changed through the protected facility configuration API described in [docs/DATABASE_DESIGN.md](./DATABASE_DESIGN.md).

## Verification state

Latest verification: backend tests **117 passed, 0 failed**; frontend tests **55 passed, 0 failed**; Vite production build succeeded (one existing Starlette/httpx deprecation warning in backend tests). Protected configuration API writes and public catalog reads verified all six approved sport limits and all 12 court capacities. E3 and E4 checks accepted each sport's minimum/maximum and rejected out-of-range players; E4 separately rejected a count above court capacity while below the sport maximum. Before/after MongoDB fingerprints confirmed users, bookings, equipment, equipment allocations, operating hours, sports identities, court identities, and collection list were preserved; no booking or user data was written.
