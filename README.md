# Sports Venue and Equipment Booking System

A student-focused project skeleton for exploring sports venues and, in a later milestone, booking courts and optional equipment. No registration, login, booking, allocation, or cancellation behavior is implemented yet.

## Technology

- Backend: Python 3.13, FastAPI, Pydantic v2, Pydantic Settings, Uvicorn, async PyMongo.
- Frontend: React, Vite, React Router, JavaScript/JSX, CSS.
- Tests: pytest, HTTPX, pytest-asyncio, Vitest, React Testing Library.
- Database target: MongoDB Atlas, to be configured later.

## Four-engine architecture

- **E1 — Concurrency:** interval/resource synchronization (FR-10, NFR-01, NFR-04); interface only.
- **E2 — Allocation & Conflict:** availability, interval/player/equipment rules, calendar splits/merges; responsibilities documented only.
- **E3 — Persistence:** async MongoDB lifecycle, repositories, transactions, slot claims and inventory; optional connection lifecycle only.
- **E4 — Communication:** API routes, student workflow orchestration, auth, error mapping, and live updates; only health/readiness are implemented.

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

The API listens at `http://localhost:8000`. `GET /api/health` works without MongoDB. `GET /api/ready` reports `503` until an explicit database ping succeeds. Leave `MONGODB_URI` empty until Atlas is configured.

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

`/`, `/login`, `/register`, `/verify-email`, `/dashboard`, `/courts/:courtId/calendar`, `/booking`, and `/my-bookings` are present. All except the landing page are explicitly marked planned and not implemented. No fake accounts, availability, or booking confirmations are shown.

## Shared contracts

The backend defines `TimeInterval`, `EquipmentRequest`, `BookingRequest`, `LockToken`, `ValidationResult`, and `TransactionResult`. Inputs require explicit time offsets and are normalized to UTC. Intervals must be non-empty; player count and equipment quantity are positive integers; equipment is optional; unexpected request fields are rejected. Booking owner identity is intentionally absent from the client request.

## Scope and next work

This skeleton does not create database collections, indexes, or records, and it does not contact Atlas during tests. Calendar rules, operating hours, booking duration, inventory counts, and other unspecified S1 rules remain **TO BE FINALIZED**.

Planned features include registration/OTP, login, catalog, seven-day calendar, booking preview and confirmation, concurrency-safe transactions, live updates, and student cancellation. Admin FR-15–FR-17 are deferred, not removed; E1 M5 watchdog is deferred.

Suggested next milestone: implement and test E3 repository interfaces and MongoDB serialization decisions without adding booking workflows until the collection/index design is approved.
