# S1 requirements mapping

This table maps student workflows to the engine that owns the primary responsibility. FR-01 registration data validation and persistence are implemented. Email verification/OTP is not part of the current requirements; all other feature behavior remains **PLANNED — NOT IMPLEMENTED**.

| S1 requirement | Primary engine | Supporting engines |
|---|---|---|
| FR-01 registration data (implemented; no OTP) | E4 | E3 |
| FR-02 login | E4 | E3 |
| FR-03 sports dashboard | E4 | E3 |
| FR-04 court selector and calendar | E4 | E2, E3 |
| FR-05 seven-day calendar | E2 | E4, E3 |
| FR-06 free/booked boxes | E2 | E4, E3 |
| FR-07 time selection | E4 | E2 |
| FR-08 player count | E2 | E4 |
| FR-09 optional equipment | E2 | E3, E4 |
| FR-10 concurrency-safe confirmation | E4 orchestration | E1, E2, E3 |
| FR-11 split boxes | E2 | E3 |
| FR-12 booking confirmation | E4 | E3 |
| FR-13 booking student's calendar update | E4 | E2, E3 |
| FR-14 other students' live update | E4 | E3 |
| FR-18 cancellation | E4 orchestration | E1, E2, E3 |
| FR-15, FR-16, FR-17 admin requirements | Deferred | Not removed from S1 |

E1 supports FR-10, NFR-01, and NFR-04. The detailed S1 wording and any additional engine mappings are **TO BE FINALIZED** against the approved requirements source.
