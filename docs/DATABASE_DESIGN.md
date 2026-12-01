# Database design

MongoDB Atlas is the selected database. The official PyMongo asynchronous API (`AsyncMongoClient`) is used. A single client belongs to each FastAPI application lifespan; client creation is deferred until lifespan startup and only occurs when `MONGODB_URI` is configured. A ping is separate from construction. Without configuration the API still starts and database-backed features remain unavailable.

No collections, indexes, or records are created by this skeleton. Candidate collection boundaries:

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

Embedding versus separate documents, field-level schema, indexes, retention, and transaction boundaries require review before implementation.

## Transaction and identity requirements

- Booking creation, equipment allocation, and slot claims must be atomic MongoDB transactions.
- A unique compound index must prevent duplicate court-minute claims; exact key fields and claim granularity are **TO BE FINALIZED**.
- Cancellation and inventory release must be transaction-safe.
- Public court, sport, booking, and equipment IDs use UUIDs; student IDs are campus-style strings. ObjectId must not become an implicit public contract.
- E3 repository methods must explicitly convert UUIDs to and from the selected MongoDB BSON representation.
- Atlas deployment must support multi-document transactions. No Atlas connection is configured here.
