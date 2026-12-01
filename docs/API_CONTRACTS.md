# API contracts

All API paths use the `/api` prefix. Only health and readiness are implemented.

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
| `POST /api/auth/register` | Register a student and begin verification | PLANNED — NOT IMPLEMENTED |
| `POST /api/auth/login` | Authenticate a student | PLANNED — NOT IMPLEMENTED |
| `POST /api/auth/verify-email` | Verify an account using OTP | PLANNED — NOT IMPLEMENTED |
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
