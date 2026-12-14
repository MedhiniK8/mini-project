# CourtSide — Sports Venue and Equipment Booking System

CourtSide is a React + FastAPI student application for discovering sports, checking court availability, booking continuous time intervals, and optionally reserving shared equipment. MongoDB Atlas is the authoritative store. Registration has no email verification or OTP.

## Current functionality

- Public Home, Explore, and About pages use the approved brand palette and do not require login.
- Student registration derives a read-only Gmail address from normalized USN and stores Argon2id hashes.
- Login uses an expiring HttpOnly, SameSite session cookie, CSRF token checks, and server-side session records.
- Sports, courts, operating hours, equipment, calendars, and bookings are read from MongoDB. The approved initializer inserts six sports, 12 courts, and five equipment types with approved initial stocks (Basketball 9; Badminton 2 sets; Table Tennis 3 sets; Squash 2 sets; Volleyball 1; Kabaddi none), using stable IDs and insert-only updates.
- E1 implements in-process interval locks and bounded waiting; E2 builds and validates half-open seven-day calendars; E3 owns MongoDB repositories and transaction code; E4 coordinates the API workflow.
- Student booking uses separate Booking Details and Confirm Booking steps. Equipment shortages require explicit consent before proceeding without equipment.
- My Bookings, eligible cancellation, profile editing, and password change are implemented.
- Calendar updates use WebSockets within a process and five-second polling across processes.

The development database has the approved six sports, 12 courts, five initial equipment stocks, and the approved daily schedule (06:00–20:00, `Asia/Kolkata`, Monday–Sunday) configured in MongoDB. Approved sport player limits and individual court capacities are stored on the existing MongoDB records and are read dynamically by booking validation; they are editable data, not code defaults. The public booking page displays the seven-day local calendar and the API-provided player range constrained by the selected court capacity.

## MongoDB Atlas setup

1. Create an Atlas cluster and a database user with access to the project database.
2. Allow the development machine's IP in Atlas Network Access.
3. Copy `backend\.env.example` to `backend\.env` if the private file does not already exist. Keep `MONGODB_URI` private and set `MONGODB_DATABASE=mini-project` unless the project owner explicitly selects another database.
4. After confirming the configured database and `GET /api/ready` returns `200`, initialize the approved catalog and initial facility counts with `$env:PYTHONPATH = (Resolve-Path backend).Path` then `python -m app.seed_initial_facility --apply --confirm-database mini-project`. This dry-runs by default and inserts only missing records: six sports, 12 courts, and the five approved equipment types/stocks. Re-running it preserves administrator changes and existing reservations.
5. Copy `backend\facility-config.example.json` to a private working JSON file for initial setup. Player limits must satisfy `max_players >= min_players > 0`; each court capacity must be positive and at least its sport minimum. Existing court IDs, operating hours, and unrelated records are preserved by configuration updates.
6. Validate a private configuration file without writing with `python -m app.facility_setup backend\facility-config.json`. After confirming the target and that `/api/ready` returns `200`, apply with `python -m app.facility_setup backend\facility-config.json --apply --confirm-database mini-project`. The tool preserves records not listed and refuses changes that invalidate current/future bookings or reserved equipment.
7. To edit limits or capacities without a dashboard, set a private `ADMIN_API_TOKEN` in `backend\.env` and use the protected `PUT /api/admin/facility/sports/{sport_id}/player-limits` and `PUT /api/admin/facility/courts/{court_id}/capacity` routes with `Authorization: Bearer <token>`. Public catalog reads and subsequent booking validation use the saved MongoDB values.
8. Do not use the development database for destructive integration tests; use a separate isolated Atlas test database.

`backend\.env` is ignored by Git. Never paste the MongoDB URI or admin token into source, logs, screenshots, documentation, or commits.

## Run on Windows / PowerShell

From the repository root:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```

In another terminal:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). The backend listens at `http://localhost:8000`. Health is independent of MongoDB; database readiness and database-backed features are not.

## Tests and production build

From the repository root:

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
python -m pytest backend\tests -q
Set-Location frontend
npm test -- --run
npm run build
```

## Facility setup document shape

IDs in MongoDB are UUID strings. `sports` has the required sport names and descriptions; add configured `min_players` and `max_players` values before booking. Add actual court and inventory details to `courts`, `court_operating_hours`, and `equipment_items`. Weekdays are ISO weekday indices `0` (Monday) through `6` (Sunday); hours are local `HH:MM` values and courts use an IANA timezone. Missing configuration is reported to students rather than replaced with assumed availability.

See [docs/API_CONTRACTS.md](docs/API_CONTRACTS.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [docs/DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md) for routes, engine boundaries, and persistence invariants.
