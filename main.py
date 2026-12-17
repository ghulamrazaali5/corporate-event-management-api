"""FastAPI application: API endpoints and the application entry point.

Routes stay thin on purpose. They read the request, call a function in
``services.py`` and return the result. All rules live in ``services.py``.

Run with:  uvicorn main:app --reload
Docs at:   http://127.0.0.1:8000/docs
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

import models
import schemas
import services
from db import Base, engine, get_db

FRONTEND_DIR = Path(__file__).parent / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create any missing database tables when the application starts."""
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Corporate Event Management API",
    description=(
        "Internal event system for Acme Corp. Employees can create and manage "
        "events, register for them and cancel their registrations.\n\n"
        "Use **POST /auth/register** and **POST /auth/login**, then click "
        "**Authorize** to try the protected endpoints."
    ),
    version="1.0.0",
    openapi_tags=[
        {"name": "Auth", "description": "Sign up and log in"},
        {"name": "Events", "description": "Create, read, update and delete events"},
        {"name": "Registrations", "description": "Register for events and cancel"},
    ],
    lifespan=lifespan,
)

# Allows the demo frontend to call the API even when served from another port.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # fine for a demo; restrict this in production
    allow_methods=["*"],
    allow_headers=["*"],
)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


# --------------------------------------------------------------------------- #
# Error handling: domain exceptions from services.py -> HTTP responses
# --------------------------------------------------------------------------- #
ERROR_STATUS_CODES: dict[type[services.ServiceError], int] = {
    services.InvalidCredentialsError: status.HTTP_401_UNAUTHORIZED,
    services.PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    services.EventNotFoundError: status.HTTP_404_NOT_FOUND,
    services.RegistrationNotFoundError: status.HTTP_404_NOT_FOUND,
    services.EmailAlreadyExistsError: status.HTTP_409_CONFLICT,
    services.AlreadyRegisteredError: status.HTTP_409_CONFLICT,
    services.EventFullError: status.HTTP_409_CONFLICT,
    services.CapacityTooLowError: status.HTTP_409_CONFLICT,
}


@app.exception_handler(services.ServiceError)
async def service_error_handler(request: Request, exc: services.ServiceError):
    """Turn any business-rule error into a JSON error response."""
    status_code = ERROR_STATUS_CODES.get(type(exc), status.HTTP_400_BAD_REQUEST)
    headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
    return JSONResponse(
        status_code=status_code, content={"detail": exc.message}, headers=headers
    )


# Reusable response descriptions for the OpenAPI docs.
UNAUTHORIZED = {401: {"description": "Authentication required or invalid token"}}
FORBIDDEN = {403: {"description": "Not allowed to perform this action"}}
EVENT_NOT_FOUND = {404: {"description": "Event does not exist"}}


def get_current_user(
    token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> models.Employee:
    """Dependency: the employee identified by the Bearer token (401 if invalid)."""
    return services.get_employee_from_token(db, token)


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
@app.post(
    "/auth/register",
    response_model=schemas.EmployeeOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Auth"],
    summary="Create an employee account",
    responses={409: {"description": "Email already registered"}},
)
def register(data: schemas.EmployeeCreate, db: Session = Depends(get_db)):
    """Create a new employee account."""
    return services.register_employee(db, data)


@app.post(
    "/auth/login",
    response_model=schemas.Token,
    tags=["Auth"],
    summary="Log in and get a JWT token",
    responses={401: {"description": "Incorrect email or password"}},
)
def login(
    form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)
):
    """Log in. Send the email in the ``username`` field."""
    token = services.login_employee(db, form.username, form.password)
    return schemas.Token(access_token=token)


@app.get(
    "/users/me",
    response_model=schemas.EmployeeOut,
    tags=["Auth"],
    summary="Get the logged-in employee",
    responses=UNAUTHORIZED,
)
def read_current_user(current_user: models.Employee = Depends(get_current_user)):
    """Return the employee who owns the current token."""
    return current_user


# --------------------------------------------------------------------------- #
# A. Events (CRUD)
# --------------------------------------------------------------------------- #
@app.post(
    "/events",
    response_model=schemas.EventOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Events"],
    summary="Create an event",
    responses=UNAUTHORIZED,
)
def create_event(
    data: schemas.EventCreate,
    db: Session = Depends(get_db),
    current_user: models.Employee = Depends(get_current_user),
):
    """Create a new event owned by the logged-in employee."""
    return services.create_event(db, data, current_user)


@app.get(
    "/events",
    response_model=list[schemas.EventOut],
    tags=["Events"],
    summary="List all events",
    responses=UNAUTHORIZED,
)
def list_events(
    category: models.EventCategory | None = Query(
        default=None, description="Only show events of this category"
    ),
    skip: int = Query(default=0, ge=0, description="Events to skip (paging)"),
    limit: int = Query(default=100, ge=1, le=500, description="Max events to return"),
    db: Session = Depends(get_db),
    _: models.Employee = Depends(get_current_user),
):
    """Return events, soonest first, with registered_count and spots_left."""
    return services.list_events(db, category, skip, limit)


@app.get(
    "/events/{event_id}",
    response_model=schemas.EventOut,
    tags=["Events"],
    summary="Get one event",
    responses={**UNAUTHORIZED, **EVENT_NOT_FOUND},
)
def get_event(
    event_id: int,
    db: Session = Depends(get_db),
    _: models.Employee = Depends(get_current_user),
):
    """Return a single event by its id."""
    return services.get_event(db, event_id)


@app.put(
    "/events/{event_id}",
    response_model=schemas.EventOut,
    tags=["Events"],
    summary="Update an event",
    responses={
        **UNAUTHORIZED,
        **FORBIDDEN,
        **EVENT_NOT_FOUND,
        409: {"description": "Capacity lower than current registrations"},
    },
)
def update_event(
    event_id: int,
    data: schemas.EventUpdate,
    db: Session = Depends(get_db),
    current_user: models.Employee = Depends(get_current_user),
):
    """Update an event. Only its creator or an admin can do this."""
    return services.update_event(db, event_id, data, current_user)


@app.delete(
    "/events/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Events"],
    summary="Delete an event",
    responses={**UNAUTHORIZED, **FORBIDDEN, **EVENT_NOT_FOUND},
)
def delete_event(
    event_id: int,
    db: Session = Depends(get_db),
    current_user: models.Employee = Depends(get_current_user),
):
    """Delete an event and its registrations. Creator or admin only."""
    services.delete_event(db, event_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# B. Registrations
# --------------------------------------------------------------------------- #
@app.post(
    "/events/{event_id}/registrations",
    response_model=schemas.RegistrationOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Registrations"],
    summary="Register for an event",
    responses={
        **UNAUTHORIZED,
        **EVENT_NOT_FOUND,
        409: {"description": "Already registered, or the event is full"},
    },
)
def register_for_event(
    event_id: int,
    db: Session = Depends(get_db),
    current_user: models.Employee = Depends(get_current_user),
):
    """Register the logged-in employee for the event."""
    return services.register_employee_for_event(db, event_id, current_user)


@app.get(
    "/events/{event_id}/registrations",
    response_model=list[schemas.RegistrationOut],
    tags=["Registrations"],
    summary="List registrations of an event",
    responses={**UNAUTHORIZED, **EVENT_NOT_FOUND},
)
def list_event_registrations(
    event_id: int,
    db: Session = Depends(get_db),
    _: models.Employee = Depends(get_current_user),
):
    """Return everyone registered for the event."""
    return services.list_event_registrations(db, event_id)


@app.delete(
    "/registrations/{registration_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Registrations"],
    summary="Cancel a registration",
    responses={
        **UNAUTHORIZED,
        **FORBIDDEN,
        404: {"description": "Registration does not exist"},
    },
)
def cancel_registration(
    registration_id: int,
    db: Session = Depends(get_db),
    current_user: models.Employee = Depends(get_current_user),
):
    """Cancel a registration (the registrant, the event creator or an admin)."""
    services.cancel_registration(db, registration_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get(
    "/users/me/registrations",
    response_model=list[schemas.MyRegistrationOut],
    tags=["Registrations"],
    summary="List my registrations",
    responses=UNAUTHORIZED,
)
def list_my_registrations(
    db: Session = Depends(get_db),
    current_user: models.Employee = Depends(get_current_user),
):
    """Return every event the logged-in employee is registered for."""
    return services.list_employee_registrations(db, current_user)


# --------------------------------------------------------------------------- #
# Root and demo frontend
# --------------------------------------------------------------------------- #
@app.get("/", include_in_schema=False)
def root():
    """Send visitors of the bare URL to the API documentation."""
    return RedirectResponse(url="/docs")


# The demo frontend is served at http://127.0.0.1:8000/app/
if FRONTEND_DIR.is_dir():
    app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
