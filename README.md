# Corporate Event Management API

Internal event management backend for **Acme Corp**, built with FastAPI,
PostgreSQL and SQLAlchemy 2.0. Employees can create and manage events,
register for them and cancel their registrations. A small plain-JavaScript
frontend is included for demos.

## Features

- Event CRUD (`/events`) with categories: product launch, workshop/training, team building, conference
- Event registration with business rules: no duplicate registration, no registration beyond capacity, 404 for unknown events
- JWT authentication (sign up, log in, protected endpoints)
- Pydantic validation (HTTP 422) and consistent error responses (401, 403, 404, 409)
- Automatic OpenAPI docs at `/docs`
- pytest test suite (runs on in-memory SQLite, no PostgreSQL needed)

## Project structure

```
db.py         Database connection and configuration
models.py     SQLAlchemy models (Employee, Event, Registration)
schemas.py    Pydantic request/response schemas
services.py   Business logic and database operations
main.py       API endpoints and application entry point
frontend/     Demo frontend (HTML, CSS, JavaScript)
tests/        pytest tests
```

## Setup

1. **Create a virtual environment and install dependencies**
   ```bash
   python -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. **Create the PostgreSQL database**
   ```bash
   psql -U postgres -c "CREATE DATABASE event_management;"
   ```
3. **Configure environment variables**
   ```bash
   cp .env.example .env             # then edit DATABASE_URL and SECRET_KEY
   ```
4. **Run the API** (tables are created automatically on start-up)
   ```bash
   uvicorn main:app --reload
   ```

- API docs (Swagger UI): http://127.0.0.1:8000/docs
- Demo frontend: http://127.0.0.1:8000/app/

## Endpoints

| Method | Endpoint | Description | Success |
|---|---|---|---|
| POST | `/auth/register` | Create an employee account | 201 |
| POST | `/auth/login` | Log in, returns a JWT | 200 |
| GET | `/users/me` | Current employee | 200 |
| POST | `/events` | Create an event | 201 |
| GET | `/events` | List events (`?category=`, `skip`, `limit`) | 200 |
| GET | `/events/{id}` | Get one event | 200 |
| PUT | `/events/{id}` | Update an event (creator or admin) | 200 |
| DELETE | `/events/{id}` | Delete an event (creator or admin) | 204 |
| POST | `/events/{id}/registrations` | Register for an event | 201 |
| GET | `/events/{id}/registrations` | View an event's registrations | 200 |
| DELETE | `/registrations/{id}` | Cancel a registration | 204 |
| GET | `/users/me/registrations` | My registrations | 200 |

All endpoints except `/auth/*` need the header `Authorization: Bearer <token>`.
In Swagger UI, log in through the **Authorize** button.

### Error codes

| Code | Meaning |
|---|---|
| 401 | Missing or invalid token, or wrong login |
| 403 | Logged in but not allowed (e.g. editing someone else's event) |
| 404 | Event or registration does not exist |
| 409 | Duplicate registration, event full, duplicate email, capacity set below current registrations |
| 422 | Invalid request data |

### Validation rules

- Event title 3-100 characters, location 1-200, description up to 1000
- `max_capacity` must be greater than 0
- `event_date` must be in the future and `category` one of the four values
- Password 8-72 characters, valid email

## Making an admin

Every new account is an `employee`. To make someone an admin:

```sql
UPDATE employees SET role = 'admin' WHERE email = 'someone@acme.com';
```

## Tests

```bash
pytest -v
```

## Design notes

- Routes only handle HTTP. Business rules live in `services.py`, which raises
  domain exceptions that `main.py` converts into HTTP responses.
- A database unique constraint on `(event_id, employee_id)` backs up the
  duplicate-registration check, and the event row is locked while a seat is
  taken, so two simultaneous requests cannot take the last seat.
- Cancelling a registration deletes the row, which frees the seat.
