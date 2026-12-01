# Sports Venue and Equipment Booking System

A student-focused project for exploring sports venues and, in later milestones, booking courts and optional equipment. Student registration data validation and persistence are implemented; login, booking, allocation, and cancellation are not. Registration does not use email verification or OTP.

## Technology

- Backend: Python 3.13, FastAPI, Pydantic v2, Pydantic Settings, Uvicorn, async PyMongo.
- Frontend: React, Vite, React Router, JavaScript/JSX, CSS.
- Tests: pytest, HTTPX, pytest-asyncio, Vitest, React Testing Library.
- Database target: MongoDB Atlas, to be configured later.

## Four-engine architecture

- **E1 — Concurrency:** interval/resource synchronization (FR-10, NFR-01, NFR-04); interface only.
- **E2 — Allocation & Conflict:** availability, interval/player/equipment rules, calendar splits/merges; responsibilities documented only.
- **E3 — Persistence:** async MongoDB lifecycle and student registration persistence; booking repositories, transactions, slot claims, and inventory are planned.
- **E4 — Communication:** student registration, health, and readiness routes; login, booking workflows, and live updates are planned.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the planned control flow.

## Windows / VS Code setup

Run commands from the repository root in PowerShell.

### Backend

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
python -m uvicorn app.main:app --app-dir backend --reload
```

The API listens at `http://localhost:8000`. `GET /api/health` works without MongoDB. `GET /api/ready` reports `503` until an explicit database ping succeeds. `POST /api/auth/register` requires a configured MongoDB connection and returns `503` when `MONGODB_URI` is empty. Leave it empty until Atlas is configured.

### Frontend

In another PowerShell terminal:

```powershell
Copy-Item frontend\.env.example frontend\.env
Set-Location frontend
npm install
npm run dev
```

Vite prints its local URL (normally `http://localhost:5173`). The landing page checks only the backend liveness endpoint.

### Tests and build

From the repository root:

```powershell
python -m pytest backend\tests\ -v
Set-Location frontend
npm test -- --run
npm run build
```

## Frontend routes

`/`, `/login`, `/register`, `/dashboard`, `/courts/:courtId/calendar`, `/booking`, and `/my-bookings` are present. The legacy `/verify-email` path redirects to registration; email verification and OTP are not used. The registration form calls the implemented backend contract in [docs/API_CONTRACTS.md](docs/API_CONTRACTS.md); login is still planned. No availability, booking, or booking confirmations are implemented.

## Shared contracts

The backend defines `TimeInterval`, `EquipmentRequest`, `BookingRequest`, `LockToken`, `ValidationResult`, and `TransactionResult`. Inputs require explicit time offsets and are normalized to UTC. Intervals must be non-empty; player count and equipment quantity are positive integers; equipment is optional; unexpected request fields are rejected. Booking owner identity is intentionally absent from the client request.

## Scope and next work

Registration creates the `users` collection and unique email/USN indexes when the endpoint is used. Tests use a fake database and do not contact or establish integration with Atlas. Calendar rules, operating hours, booking duration, inventory counts, and other unspecified S1 rules remain **TO BE FINALIZED**.

Planned features include login, catalog, seven-day calendar, booking preview and confirmation, concurrency-safe transactions, live updates, and student cancellation. Admin FR-15–FR-17 are deferred, not removed; E1 M5 watchdog is deferred.

Suggested next milestone: implement and test E3 repository interfaces and MongoDB serialization decisions without adding booking workflows until the collection/index design is approved.
