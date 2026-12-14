# MongoDB design and facility configuration

MongoDB Atlas is the authoritative database. The application uses one official PyMongo `AsyncMongoClient` per FastAPI lifespan and selects `MONGODB_DATABASE` from Pydantic Settings. The repository default and `.env.example` database name are `mini-project`; an existing private `.env` value takes precedence. The URI is never printed by application responses or logs and `.env` is ignored by Git.

The backend creates collections implicitly through writes and creates indexes idempotently when a related API feature is used. `app.seed_initial_facility` insert-only initializes the approved six sports, 12 courts, and five equipment records with the supplied initial stock values. Stable IDs and `$setOnInsert` preserve existing administrator-edited records. It does not supply court capacity, timezone, opening hours, or player limits; those operational values must be provided from facility-approved data.

The development database stores approved player limits on each existing `sports` document and capacity on each existing `courts` document. These are editable operational data, not code defaults. The approved operating schedule remains stored in `courts.timezone` and `court_operating_hours`: `Asia/Kolkata`, Monday–Sunday, 06:00–20:00.

| Sport | Initial courts | Initial equipment | Initial stock |
|---|---:|---|---:|
| Basketball | 1 | Basketball | 9 |
| Badminton | 2 | Badminton Equipment Set | 2 |
| Table Tennis | 5 | Table Tennis Equipment Set | 3 |
| Squash | 2 | Squash Equipment Set | 2 |
| Volleyball | 1 | Volleyball | 1 |
| Kabaddi | 1 | None | 0 |

## Safe development configuration

First run `python -m app.seed_initial_facility --apply --confirm-database <exact database name>` after verifying the target database. The command dry-runs by default, pings MongoDB before applying, inserts only missing approved sports/courts/equipment, and is safe to repeat.

Copy `backend/facility-config.example.json` to a private working JSON file and enter only approved player limits, court capacity, IANA timezone, local opening hours, and any authorized equipment changes. For an existing court, omit `capacity` and `active` to preserve their current values while configuring timezone and hours; a new court requires an explicit approved capacity. Player limits must satisfy `max_players >= min_players > 0`; this repository does not seed sport-specific limit or capacity defaults. The validator rejects unknown sports, invalid player ranges, duplicate IDs/numbers/weekdays, invalid local-hour ranges, non-IANA timezones, negative stock/capacity, and unknown fields. Run `python -m app.facility_setup <config-file>` (from the repository root with `PYTHONPATH` set to `backend`) to validate without connecting or writing. To apply, require a reachable database and pass `--apply --confirm-database <exact MONGODB_DATABASE value>`. The tool applies only supplied configuration and never deletes users, bookings, or unlisted facility records; transactional guards reject changes that would invalidate current/future reservations or reduce stock below reserved units. Do not apply configuration until the database name and target environment have been verified.

For ongoing edits, set `ADMIN_API_TOKEN` only in the backend environment and use the protected `PUT /api/admin/facility/sports/{sport_id}/player-limits` and `PUT /api/admin/facility/courts/{court_id}/capacity` APIs with a bearer token. Existing catalog reads return the persisted values; booking validation reads the current MongoDB documents for each request.

## Collections

### `users`

```text
full_name, usn (normalized lowercase), email (normalized generated Gmail),
branch, mobile_number, password_hash (Argon2id), created_at
```

`confirm_password` and plaintext passwords are not stored. Unique indexes: `uq_users_email`, `uq_users_usn`.

### `sports`

```text
sport_id (UUID string), name, description, active,
min_players, max_players (facility-approved values, required for booking)
```

Names inserted by the idempotent catalog initializer: Basketball, Badminton, Table Tennis, Squash, Volleyball, Kabaddi. Unique index: `uq_sports_id`.

### `courts`

```text
court_id (UUID string), sport_id (UUID string), court_number,
capacity, timezone (IANA name), active
```

Indexes: unique `uq_courts_id` and `uq_courts_sport_number`.

### `court_operating_hours`

```text
court_id, weekday (0 Monday through 6 Sunday), opens_at, closes_at
```

Times are local `HH:MM`. Overnight hours are not supported. Missing weekday entries are treated as not configured/closed. Unique index: `uq_court_hours_weekday`.

### `equipment_items`

```text
equipment_id (UUID string), sport_id (UUID string), name,
stock (non-negative integer), active, allocation_revision
```

Unique indexes: `uq_equipment_id` and partial `(sport_id, name)`. Equipment is sport-specific; E4 only returns equipment belonging to the selected sport. The allocation revision serializes booking allocations with future stock changes. Stock changes must use the E3 stock repository, which refuses reductions below units reserved by future confirmed bookings.

### `bookings`

```text
booking_id (UUID string), reference, user_id (authenticated USN),
sport_id, court_id, start, end, player_count, equipment,
status, idempotency_key, request_fingerprint, created_at, cancelled_at
```

Indexes include unique `uq_bookings_id`, unique `(user_id, idempotency_key)`, court/status/start lookup, and user/start lookup.

### `slot_claims`

One record for each booked UTC minute. A 09:00–10:00 interval creates exactly 60 claims.

```text
court_id, slot_date (UTC YYYY-MM-DD), minute_index (0–1439),
booking_id, created_at
```

Unique compound index: `uq_slot_claim_court_minute` on `(court_id, slot_date, minute_index)`. This is the cross-process/cross-instance overlap invariant.

### `equipment_allocations`

One claim for each requested physical unit and each booked UTC minute:

```text
equipment_id, slot_date, minute_index, unit_index, booking_id
```

Unique compound index: `uq_equipment_unit_minute` on `(equipment_id, slot_date, minute_index, unit_index)`. A booking assigns the same selected units for every minute in its interval. The index prevents concurrent transactions from reserving the same physical unit and minute, including bookings on different courts.

### `admin_blocks`

```text
court_id, start, end, reason (optional)
```

Calendar lookup index: `ix_admin_blocks_court_interval`. Administrative block management remains unimplemented.

### `sessions`

```text
session_id (UUID string), token_hash, csrf_token, usn, expires_at, created_at
```

Unique `uq_sessions_token_hash`, `ix_sessions_usn`, and TTL `ttl_sessions_expiry`. The browser receives only the opaque token in an HttpOnly cookie; MongoDB stores its SHA-256 hash.

## Transactions and time policy

Booking creation revalidates the court, sport/player limits, local operating hours, and active equipment inventory inside a MongoDB transaction. It inserts the booking, per-minute court claims, and equipment unit claims atomically. Duplicate slot claims reject overlapping bookings. The request idempotency key and request fingerprint make safe retries possible.

Cancellation checks ownership and future eligibility, then marks the booking cancelled and deletes its minute and equipment claims in one transaction. Repeated cancellation does not release the claims twice.

Input datetimes must include offsets and are normalized to UTC. The booking boundary must align to whole minutes. Cross-midnight intervals in the court's local timezone are rejected. Calendar intervals are displayed in the configured court timezone.

## Validation status

Unit tests include fake collections and deterministic service tests. Separate disposable Atlas test databases were also used to verify real transaction persistence, slot claims, equipment allocations/conflicts and rollback, idempotency, duplicate-booking rejection, cancellation, calendar states, and free-interval restoration. These destructive scenarios must remain isolated from the development database.
