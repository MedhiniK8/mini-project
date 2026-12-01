# API contracts

All API paths use the `/api` prefix. Student registration, health, and readiness are implemented.

## Implemented registration

### `POST /api/auth/register`

Registers a student and returns `201 Created`. The request shape is:

```json
{
  "full_name": "Asha Reddy",
  "usn": "01fe26bcs001",
  "email": "01fe26bcs001@gmail.com",
  "branch": "BCS",
  "mobile_number": "9876543210",
  "password": "SecurePass123",
  "confirm_password": "SecurePass123"
}
```

- Full names are 2–100 characters, require at least one alphabetic character, and allow only letters, spaces, hyphens, apostrophes, and periods. Leading/trailing whitespace and consecutive spaces are rejected without normalization.
- USNs use the fixed `01FE` prefix, a two-digit admission year from the current year through three years earlier, one of `BCS`, `BCI`, `BEC`, `BEE`, `BME`, `BCV`, `BAR`, `BCA`, `BBA`, `BARC`, or `BBT`, and a serial from `001` to `999`. `branch` must match the branch encoded in the USN.
- `email` is required and must exactly match the USN-derived address `${usn.lower()}@gmail.com`.
- Indian mobile numbers must be exactly 10 ASCII digits, beginning with 6, 7, 8, or 9. Prefixes and separators are rejected.
- Passwords must have at least eight characters, must not be whitespace-only, may contain internal whitespace, and must match `confirm_password`.
- Unknown request fields are rejected. The password is stored only as an Argon2id hash; neither password nor confirmation is returned.

Success response:

```json
{"status":"registered","email":"01fe26bcs001@gmail.com"}
```

The endpoint creates unique MongoDB indexes for student email and USN. Duplicate registrations return `409`; malformed or inconsistent input returns `422`; an unconfigured MongoDB returns `503`.

## Implemented

### `GET /api/health`

Database-independent liveness response (`200`):

```json
{"status":"ok","service":"sports-booking-api"}
```

### `GET /api/ready`

Explicit MongoDB readiness check. Returns `200` and `{"status":"ready","database":"connected"}` only after a successful ping. Returns `503` with `database` set to `unconfigured` or `unavailable` otherwise. It never includes connection details.

## Planned — not implemented

These are route intentions, not available endpoints. Authentication, authorization, error formats, and some payload fields are **TO BE FINALIZED**.

| Route | Purpose | Status |
|---|---|---|
| `POST /api/auth/login` | Authenticate a student | PLANNED — NOT IMPLEMENTED |
| `POST /api/auth/logout` | End the authenticated session | PLANNED — NOT IMPLEMENTED |
| `GET /api/sports` | List sports | PLANNED — NOT IMPLEMENTED |
| `GET /api/sports/{sport_id}/courts` | List courts for a sport | PLANNED — NOT IMPLEMENTED |
| `GET /api/courts/{court_id}/availability` | Return the seven-day court calendar | PLANNED — NOT IMPLEMENTED |
| `POST /api/bookings/preview` | Validate a requested interval and preview optional equipment | PLANNED — NOT IMPLEMENTED |
| `POST /api/bookings` | Coordinate a concurrency-safe booking | PLANNED — NOT IMPLEMENTED |
| `GET /api/bookings/mine` | List the authenticated student's bookings | PLANNED — NOT IMPLEMENTED |
| `DELETE /api/bookings/{booking_id}` | Cancel the authenticated student's booking | PLANNED — NOT IMPLEMENTED |
| WebSocket `/api/ws/calendar` | Deliver calendar changes | PLANNED — NOT IMPLEMENTED |

## Shared booking request shape

The shared model is implemented, but no booking route consumes it yet:

```json
{
  "court_id": "UUID",
  "interval": {
    "start": "RFC3339 datetime with offset",
    "end": "RFC3339 datetime with offset"
  },
  "player_count": 1,
  "equipment": [
    {"equipment_id": "UUID", "quantity": 1}
  ]
}
```

`equipment` may be empty; quantities and player count must be positive integers. Extra fields, including a client-supplied booking owner, are rejected. Datetimes are normalized to UTC. This contract does not establish operating hours, duration limits, or other sport rules.
