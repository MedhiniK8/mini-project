# Database design

MongoDB Atlas is the selected database. The official PyMongo asynchronous API (`AsyncMongoClient`) is used. A single client belongs to each FastAPI application lifespan; client creation is deferred until lifespan startup and only occurs when `MONGODB_URI` is configured. A ping is separate from construction. Without configuration the API still starts and database-backed features remain unavailable.

The registration endpoint uses the project-approved `users` collection and ensures unique indexes on normalized `email` and `usn` before storing a record. Account writes are unavailable until MongoDB is configured; tests use an in-memory fake and do not establish Atlas connectivity. Other candidate collection boundaries:

```text
users
sports
courts
court_operating_hours
equipment_items
bookings
booking_equipment
slot_claims
notification_outbox
```

For registration, user documents contain the full name, normalized lowercase USN, branch, 10-digit mobile number, normalized generated Gmail address, Argon2id password hash, and creation timestamp. Password confirmation is never persisted. Indexes are named `uq_users_email` and `uq_users_usn`. Other field-level schemas, indexes, retention, and transaction boundaries require review before implementation.

## Transaction and identity requirements

- Booking creation, equipment allocation, and slot claims must be atomic MongoDB transactions.
- A unique compound index must prevent duplicate court-minute claims; exact key fields and claim granularity are **TO BE FINALIZED**.
- Cancellation and inventory release must be transaction-safe.
- Public court, sport, booking, and equipment IDs use UUIDs; student IDs are campus-style strings. ObjectId must not become an implicit public contract.
- E3 repository methods must explicitly convert UUIDs to and from the selected MongoDB BSON representation.
- Atlas deployment must support multi-document transactions. No Atlas connection is configured here.
