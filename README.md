# Clinic Booking System

[![CI/CD](https://github.com/magotswe/clinic-booking-api/actions/workflows/ci.yml/badge.svg)](https://github.com/magotswe/clinic-booking-api/actions/workflows/ci.yml)

A clinic booking REST API with a simple web UI for multiple doctors, fixed 30-minute appointment slots, and per-doctor working hours.

> **Public deployment URL:** https://clinic-booking-api-w9pe.onrender.com
> - Web UI: https://clinic-booking-api-w9pe.onrender.com/
> - API docs: https://clinic-booking-api-w9pe.onrender.com/docs

---

## System Design

This section documents the design before implementation details. The goal is to keep the system small but structured so it can grow.

### Models / domain entities

1. **Doctor**
   - `id`, `name`, `specialty`.
   - A doctor owns a set of **WorkingHours** rows and has many **Appointments**.

2. **WorkingHours**
   - `doctor_id`, `day_of_week` (0 = Monday … 6 = Sunday), `start_time`, `end_time`.
   - One row per contiguous working window per weekday. This supports doctors with different/partial schedules and avoids hard-coding a single 9–5 template.

3. **Patient**
   - `id`, `name`, `email` (unique).
   - A patient has many **Appointments**.

4. **Appointment**
   - `doctor_id`, `patient_id`, `start_time`, `end_time`, `status` (`booked` | `cancelled`), `cancellation_reason`, `created_at`, `updated_at`.
   - A booked appointment occupies exactly one 30-minute slot for one doctor. Cancelling keeps the row for history/reason but flips status to `cancelled` so the slot becomes bookable again.

### Architecture

```mermaid
flowchart LR
    UI["Web UI<br/>(static/index.html)"] -->|HTTP / JSON| API["FastAPI routers<br/>(app/routers/appointments.py)"]
    Client["API client / curl"] -->|HTTP / JSON| API
    API -->|business rules| Services["Services<br/>(app/services.py)"]
    API -->|validation| Schemas["Pydantic schemas<br/>(app/schemas.py)"]
    Services --> ORM["SQLAlchemy models<br/>(app/models.py)"]
    ORM --> DB[("SQLite / Postgres<br/>(DATABASE_URL)")]
    API -.->|background tasks| Email["Email utils<br/>(Resend API or Gmail SMTP)"]
```

### Components / layers

- **Routers** (`app/routers/appointments.py`): thin HTTP layer — parse/validate request bodies and query params, call services, map results to response schemas, queue background emails.
- **Services** (`app/services.py`): all booking business logic — working-hour validation, past/cutoff validation, conflict detection, cancellation, reschedule. Routers contain no booking rules.
- **Models** (`app/models.py`): SQLAlchemy ORM tables and relationships.
- **Schemas** (`app/schemas.py`): Pydantic request/response shapes, including normalization of `start_time` to clinic-local naive datetimes.
- **Database** (`app/database.py`): engine/session factory; SQLite by default, configurable via `DATABASE_URL` for Postgres in production.
- **App bootstrap** (`app/main.py`): creates tables, seeds 5 doctors + working hours + sample patients on first run, mounts routers.

### Key decisions

- **Slots are derived, not stored as rows.** Availability is computed from `WorkingHours` minus booked appointments. This avoids maintaining thousands of slot rows per doctor and makes working-hour changes immediate.
- **30-minute alignment is enforced.** `start_time` must have minute `00` or `30` and zero seconds/microseconds. End time is always `start + 30 min`.
- **Cancellation is a state change, not a delete.** The appointment history and reason are preserved; availability queries only consider `status = booked`.
- **Rescheduling is an in-place update of the same appointment row.** Moving to a new valid slot automatically frees the original slot. Cancelled appointments cannot be rescheduled.
- **1-hour booking cutoff (bonus).** Both booking and reschedule reject slots less than 60 minutes from now, and availability endpoints hide slots inside that window.
- **Database-level double-booking guard.** A partial unique index on `(doctor_id, start_time) WHERE status = 'BOOKED'` prevents concurrent requests from taking the same slot; cancelled rows are excluded so their slot can be rebooked. `IntegrityError` is mapped to `409 Conflict`.
- **Meaningful errors:** meaningful messages with correct codes:
  - `400` past/outside working hours/cutoff
  - `404` doctor/patient/appointment not found
  - `409` slot conflict, already cancelled, rescheduling cancelled
  - `422` malformed/unaligned slot or invalid body
- **API datetimes are clinic-local naive datetimes.** The clinic operates in one local timezone. If a tz-aware value is supplied, it is converted to local time and tzinfo is dropped (documented in `schemas.py`).

### Trade-offs considered

| Topic | Decision | Trade-off |
|---|---|---|
| Slot storage | Derived from working hours | Less storage, always in sync; computing availability is a small query/loop rather than a table lookup. Fine at this scale. |
| DB engine | SQLite default, `DATABASE_URL` override to Postgres | Zero-setup local dev; SQLite is single-file and not ideal for high write concurrency. Postgres recommended when growing. |
| Concurrency | Service check + partial unique index on `(doctor_id, start_time) WHERE status='BOOKED'` | Prevents double-booking even under concurrent requests on SQLite/Postgres; still no row-level locking/queueing for high-volume contention. |
| Time handling | Naive local time | Simple for a single-location clinic; would need timezone-aware storage (UTC) + display conversion for multi-timezone growth. |
| Auth | Not included (out of scope) | Endpoints are open; in production add JWT/API-key auth and patient ownership checks before exposing publicly. |
| Seed data | Auto-seeded on first boot | Convenient for demo/review; should be gated by an env flag for real deployments. |

---

## Running locally

```powershell
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Open http://localhost:8000/ for the web UI, or http://localhost:8000/docs for interactive Swagger UI.

Environment variables:
- `DATABASE_URL` — SQLAlchemy URL (default `sqlite:///./clinic.db`). For Render/Postgres use `postgresql+psycopg://...`.

### Welcome email on registration (optional)

`app/email_utils.py` sends background emails via `send_email(to, subject, body)`. Emails are queued on patient registration (welcome), booking (confirmation), cancellation (with reason), and rescheduling (new time). If no email provider is configured it skips sending; if sending fails it logs the error but **the API action still succeeds**.

**Resend (recommended for Render — HTTPS works from cloud hosts):**
- `RESEND_API_KEY` — your Resend API key (`re_...`)
- `FROM_EMAIL` — `onboarding@resend.dev` for testing (only delivers to the email used to sign up for Resend), or a verified domain address like `no-reply@yourdomain.com` to email any patient

**Gmail SMTP (alternative, e.g. when running locally):**
- `SMTP_HOST` = `smtp.gmail.com`, `SMTP_PORT` = `587`, `SMTP_USE_TLS` = `true`
- `SMTP_USER` = your Gmail address, `SMTP_PASSWORD` = Google App Password (16 chars, no spaces)
- `FROM_EMAIL` = your Gmail address

Resend is used first when `RESEND_API_KEY` is set; otherwise SMTP is attempted. Never commit credentials to Git — set them as environment variables locally and in Render → Environment.

## API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Web UI (demo sign-in/account creation, booking, cancel, reschedule) |
| GET | `/doctors` | List seeded doctors |
| GET | `/patients` | List patients |
| POST | `/patients` | Create a patient account (`{ "name": "...", "email": "..." }`); queues a welcome email |
| GET | `/doctors/{id}/availability?date=YYYY-MM-DD` | Available 30-minute slots for a doctor on a date |
| POST | `/appointments` | Book a slot |
| GET | `/appointments/{id}` | Fetch one appointment |
| PATCH | `/appointments/{id}/cancel` | Cancel with `{ "reason": "..." }` |
| PATCH | `/appointments/{id}/reschedule` | Move with `{ "start_time": "..." }` |
| GET | `/patients/{id}/appointments` | Upcoming booked appointments sorted by date |

Example booking body:

```json
{
  "doctor_id": 1,
  "patient_id": 1,
  "start_time": "2030-01-07T10:00:00"
}
```

### Example API calls

```powershell
# List the 5 doctors (with their working hours)
curl http://127.0.0.1:8000/doctors

# See free 30-minute slots for doctor 1 on a date
curl "http://127.0.0.1:8000/doctors/1/availability?date=2030-01-07"

# Book a slot
curl -X POST http://127.0.0.1:8000/appointments `
  -H "Content-Type: application/json" `
  -d '{"doctor_id":1,"patient_id":1,"start_time":"2030-01-07T10:00:00"}'

# Cancel with a reason (frees the slot again)
curl -X PATCH http://127.0.0.1:8000/appointments/1/cancel `
  -H "Content-Type: application/json" `
  -d '{"reason":"Schedule change"}'

# Reschedule to another valid slot (frees the original)
curl -X PATCH http://127.0.0.1:8000/appointments/2/reschedule `
  -H "Content-Type: application/json" `
  -d '{"start_time":"2030-01-08T11:30:00"}'
```

### Requirements checklist

| Requirement | Where it is handled |
|---|---|
| 5 doctors with per-doctor working hours, 30-minute slots | `app/main.py` (`seed_data`), `app/models.py`, `app/services.py` |
| `GET /doctors/{id}/availability` | `app/routers/appointments.py` → `services.get_available_slots` |
| `POST /appointments` (working hours, not past, not taken) | `services.book_appointment` + DB partial unique index |
| Cancellation with reason; slot becomes bookable; error if already cancelled | `services.cancel_appointment` |
| Reschedule with full validation; original slot freed; error if cancelled | `services.reschedule_appointment` |
| Meaningful errors / HTTP codes | `400`, `404`, `409`, `422` raised in `services.py` |
| Tests covering booking logic | `tests/test_booking.py` (17 tests) |
| Bonus: upcoming patient appointments sorted | `GET /patients/{id}/appointments` |
| Bonus: no bookings within 1 hour of now | `BOOKING_CUTOFF_MINUTES = 60` in `app/services.py` |
| Live deployment + CI/CD | `render.yaml`, `Dockerfile`, `.github/workflows/ci.yml` |

## Tests

```powershell
python -m pytest -q
```

Covers: successful booking, double-booking conflict (service + DB unique index), working-hours validation, past time, misaligned slot, missing doctor, cancel + slot reuse, double-cancel error, reschedule success + original slot freed, reschedule conflict, reschedule cancelled, availability excludes booked slots, non-working day, sorted patient appointments, confirmation emails, and working hours in doctor responses.

## Project structure

```
app/
  __init__.py
  main.py              # FastAPI app, bootstrap, seed data
  database.py          # engine/session, Base
  email_utils.py       # welcome email via Resend / Gmail SMTP
  models.py            # ORM models
  schemas.py           # Pydantic schemas
  services.py          # booking business logic
  types.py             # custom datetime type decorator
  routers/
    __init__.py
    appointments.py    # API routes
tests/
  conftest.py
  test_booking.py
Dockerfile
render.yaml
.github/workflows/ci.yml
requirements.txt
```

## Deployment & CI/CD

### Cloud provider: Render (blueprint)

`render.yaml` defines a `web` service that builds the Dockerfile and starts:

```
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Deployed at: **https://clinic-booking-api-w9pe.onrender.com**

Steps used to deploy:
1. Push this repo to GitHub (`magotswe/clinic-booking-api`, branch `main`).
2. In Render, install the GitHub App for the repo, then create a **Blueprint**; it reads `render.yaml`.
3. Render builds and starts the service at the URL above.
4. (Recommended) Attach a managed Postgres instance and set `DATABASE_URL` in the Render service environment for production durability; the default free-tier SQLite file is ephemeral.

Alternative providers: the Dockerfile works on Fly.io, Railway, Cloud Run, etc. Set `DATABASE_URL` to a managed Postgres URL on those platforms.

### CI/CD pipeline

File: `.github/workflows/ci.yml`

- **On every pull request** to `main`: installs Python + dependencies and runs `python -m pytest -q`. Only passing tests allow merge.
- **On push/merge to `main`** (i.e., after a PR is merged): re-runs the test suite, then calls the Render Deploy Hook (`RENDER_DEPLOY_HOOK_URL` GitHub secret) to trigger a production deploy.

Required GitHub secret:
- `RENDER_DEPLOY_HOOK_URL` — create in Render: service → Settings → Deploy Hook.

Deployment-triggering branch: **`main`**.
