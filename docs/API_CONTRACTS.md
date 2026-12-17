# API contracts

All HTTP API paths use the `/api` prefix. Database-backed routes return `503` if MongoDB is not configured or available. Responses do not expose connection details or password hashes.

## Public routes

| Method and route | Behavior |
|---|---|
| `GET /api/health` | Database-independent liveness response. |
| `GET /api/ready` | `200` only after a successful MongoDB ping; otherwise `503`. |
| `GET /api/site-info` | Public, non-personalized project description. |
| `GET /api/sports` | Reads the active MongoDB catalog and idempotently initializes the six required sport documents. Includes whether player limits are configured. |
| `GET /api/sports/{sport_id}/courts` | Returns only active courts associated with that UUID sport. Facility values come from MongoDB. |
| `GET /api/courts/{court_id}/calendar` | Returns today's and the next six local court dates, with interval instants in UTC and configured timezone. Guest views never identify booking owners; an authenticated owner sees `MY_BOOKING`. |
| `GET /api/equipment?sport_id=<UUID>` | Lists active equipment names/UUIDs for the selected sport without exposing or inventing inventory quantities. |
| `GET /api/ws/courts/{court_id}` | Same-origin, process-local WebSocket notifications after committed changes. Polling remains required across processes. |
| `PUT /api/admin/facility/sports/{sport_id}/player-limits` | Admin bearer token required. Updates `sports.min_players` and `sports.max_players` in MongoDB. |
| `PUT /api/admin/facility/courts/{court_id}/capacity` | Admin bearer token required. Updates `courts.capacity` in MongoDB. |

Unconfigured courts, hours, player limits, or inventory are reported as setup-needed; they are not represented as available.

## Facility configuration administration

Set `ADMIN_API_TOKEN` in the backend environment before using either update route. Send it as `Authorization: Bearer <token>`. The token is not returned or logged; an unset token disables administration. Missing or invalid credentials receive `401`, and an unset server token receives `503`.

Player-limit updates require positive integers with `max_players >= min_players`. Court-capacity updates require a positive integer and are rejected if the capacity is below the sport minimum or would invalidate a current/future booking. Conflicting changes return `409`; nonexistent sport/court IDs return `404`. The existing public sports and courts catalog endpoints return the persisted values for subsequent booking validations.

## Registration and authentication

### `POST /api/auth/register`

Request:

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

Registration validation matches [the approved field rules](./REQUIREMENTS_MAPPING.md). Success is `201` with `{"status":"registered","email":"..."}`. Password and confirmation are neither persisted nor returned. There is no OTP or email verification.

### `POST /api/auth/login`

Requires the configured frontend `Origin` header. JSON body: `{"email":"...","password":"..."}`. On success returns the safe student profile and a CSRF token; the opaque session is set as an HttpOnly, SameSite=Strict cookie. Default session lifetime is eight hours. Invalid credentials return one generic `401`.

### `GET /api/auth/me`

Restores the current session after reload and returns the safe profile plus the CSRF token. Expired/invalid sessions return `401`.

### `POST /api/auth/logout`

Requires the session cookie, same-origin `Origin`, and `X-CSRF-Token`; deletes the server-side session and expires the cookie (`204`).

### `PUT /api/auth/profile`

Requires authentication and CSRF. Accepts `full_name` and `mobile_number`. USN, branch, and USN-derived email are read-only and cannot be changed through this endpoint.

### `POST /api/auth/password`

Requires authentication and CSRF. Accepts `current_password`, `new_password`, and `confirm_password`. New password follows the registration policy; other sessions are revoked.

## Booking request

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

The client cannot supply an owner. Datetimes must include offsets, are normalized to UTC, and must align to whole minutes for booking. Intervals are half-open. Equipment is optional; duplicate equipment IDs and non-positive quantities are rejected.

| Method and route | Behavior |
|---|---|
| `POST /api/bookings/equipment-preview` | Authenticated/CSRF. Checks current configured stock for the requested interval without acquiring a booking lock or saving anything. |
| `POST /api/bookings` | Authenticated/CSRF. Requires an `Idempotency-Key` header (16–128 characters). Runs E2 validation, E1 interval protection, and E3 transaction. Returns a committed reference only after MongoDB commits. |
| `GET /api/bookings/mine` | Authenticated; returns only the current student's bookings and safe catalog labels. |
| `POST /api/bookings/{booking_id}/cancel` | Authenticated/CSRF; cancels only the owner's future confirmed booking in a transaction. |

Booking conflict, administrator-blocked court intervals (`court_blocked`), already-booked intervals (`court_booked`), equipment shortage, unconfigured setup, invalid input, and database failure have distinct non-success responses. An equipment shortage does not silently remove requested items; the client must obtain the student's explicit consent and submit a court-only request.

## Error and privacy behavior

Authentication and registration request validation errors omit raw input values to avoid echoing credentials. Public calendar responses include states (`FREE`, `BOOKED`, `BLOCKED`) without owner details; `MY_BOOKING` is returned only after resolving an authenticated session. Student booking lists are owner-filtered.
