"""Business logic and database operations.

Nothing in this module knows about HTTP. When a rule is broken it raises a
domain exception (see below); ``main.py`` translates those into HTTP status
codes. This keeps the rules reusable and easy to test.
"""

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from db import ACCESS_TOKEN_EXPIRE_MINUTES, JWT_ALGORITHM, SECRET_KEY
from models import Employee, Event, EventCategory, Registration
from schemas import EmployeeCreate, EventCreate, EventUpdate


# --------------------------------------------------------------------------- #
# Domain exceptions
# --------------------------------------------------------------------------- #
class ServiceError(Exception):
    """Base class for all business-rule errors raised by this module."""

    default_message = "Service error"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)


class InvalidCredentialsError(ServiceError):
    """Wrong email/password, or a missing/invalid/expired token."""

    default_message = "Invalid credentials"


class PermissionDeniedError(ServiceError):
    """The user is logged in but is not allowed to do this."""

    default_message = "You do not have permission to do this"


class EventNotFoundError(ServiceError):
    """The requested event does not exist."""

    default_message = "Event not found"


class RegistrationNotFoundError(ServiceError):
    """The requested registration does not exist."""

    default_message = "Registration not found"


class EmailAlreadyExistsError(ServiceError):
    """An account with this email address already exists."""

    default_message = "An account with this email already exists"


class AlreadyRegisteredError(ServiceError):
    """The employee is already registered for this event."""

    default_message = "Already registered for this event"


class EventFullError(ServiceError):
    """The event has reached its maximum capacity."""

    default_message = "Event is full"


class CapacityTooLowError(ServiceError):
    """New capacity would be lower than the number of current registrations."""

    default_message = "Capacity cannot be lower than the number of registrations"


# --------------------------------------------------------------------------- #
# Authentication
# --------------------------------------------------------------------------- #
def hash_password(password: str) -> str:
    """Return a salted bcrypt hash of ``password``."""
    # bcrypt only uses the first 72 bytes; the schema already limits length.
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(password: str, hashed_password: str) -> bool:
    """Check a plain password against its stored bcrypt hash."""
    return bcrypt.checkpw(password.encode()[:72], hashed_password.encode())


def create_access_token(employee_id: int) -> str:
    """Create a signed JWT whose subject is the employee's id."""
    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {"sub": str(employee_id), "exp": expires_at}
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def register_employee(db: Session, data: EmployeeCreate) -> Employee:
    """Create a new employee account.

    Raises:
        EmailAlreadyExistsError: if the email is already taken.
    """
    email = data.email.lower()
    if db.scalar(select(Employee).where(Employee.email == email)):
        raise EmailAlreadyExistsError()

    employee = Employee(
        full_name=data.full_name,
        email=email,
        hashed_password=hash_password(data.password),
        department=data.department,
    )
    db.add(employee)
    try:
        db.commit()
    except IntegrityError:
        # Two sign-ups with the same email at the same moment.
        db.rollback()
        raise EmailAlreadyExistsError()
    db.refresh(employee)
    return employee


def login_employee(db: Session, email: str, password: str) -> str:
    """Verify credentials and return a JWT access token.

    Raises:
        InvalidCredentialsError: if the email or password is wrong.
    """
    employee = db.scalar(select(Employee).where(Employee.email == email.lower()))
    # The same message for both cases avoids revealing which emails exist.
    if employee is None or not verify_password(password, employee.hashed_password):
        raise InvalidCredentialsError("Incorrect email or password")
    return create_access_token(employee.id)


def get_employee_from_token(db: Session, token: str) -> Employee:
    """Return the employee a JWT belongs to.

    Raises:
        InvalidCredentialsError: if the token is invalid, expired or the
            employee no longer exists.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
        employee_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise InvalidCredentialsError("Invalid or expired token")

    employee = db.get(Employee, employee_id)
    if employee is None:
        raise InvalidCredentialsError("Invalid or expired token")
    return employee


# --------------------------------------------------------------------------- #
# Helpers shared by the event and registration functions
# --------------------------------------------------------------------------- #
def _ensure_owner_or_admin(owner_id: int, current_user: Employee) -> None:
    """Allow the action only for ``owner_id`` or an admin."""
    if current_user.id != owner_id and current_user.role != "admin":
        raise PermissionDeniedError()


def _count_registrations(db: Session, event_id: int) -> int:
    """Number of registrations currently held for one event."""
    return db.scalar(
        select(func.count(Registration.id)).where(Registration.event_id == event_id)
    )


def _event_to_out(event: Event, registered_count: int) -> dict:
    """Combine an event with its seat information for the API response."""
    return {
        "id": event.id,
        "title": event.title,
        "description": event.description,
        "category": event.category,
        "event_date": event.event_date,
        "location": event.location,
        "max_capacity": event.max_capacity,
        "created_by": event.created_by,
        "registered_count": registered_count,
        "spots_left": max(event.max_capacity - registered_count, 0),
    }


def get_event_or_raise(db: Session, event_id: int, lock: bool = False) -> Event:
    """Fetch an event by id.

    Args:
        lock: if True, lock the row until the transaction ends (used while
            registering so two people cannot take the last seat together).

    Raises:
        EventNotFoundError: if no such event exists.
    """
    statement = select(Event).where(Event.id == event_id)
    if lock:
        statement = statement.with_for_update()
    event = db.scalars(statement).first()
    if event is None:
        raise EventNotFoundError()
    return event


# --------------------------------------------------------------------------- #
# Events
# --------------------------------------------------------------------------- #
def create_event(db: Session, data: EventCreate, creator: Employee) -> dict:
    """Create an event owned by ``creator``."""
    event = Event(**data.model_dump(), created_by=creator.id)
    db.add(event)
    db.commit()
    db.refresh(event)
    return _event_to_out(event, registered_count=0)


def list_events(
    db: Session,
    category: EventCategory | None = None,
    skip: int = 0,
    limit: int = 100,
) -> list[dict]:
    """Return events (soonest first), optionally filtered by category."""
    statement = select(Event).order_by(Event.event_date, Event.id)
    if category is not None:
        statement = statement.where(Event.category == category)
    events = db.scalars(statement.offset(skip).limit(limit)).all()

    # One grouped query for all counts instead of one query per event.
    counts = dict(
        db.execute(
            select(Registration.event_id, func.count(Registration.id))
            .where(Registration.event_id.in_([event.id for event in events]))
            .group_by(Registration.event_id)
        ).all()
    )
    return [_event_to_out(event, counts.get(event.id, 0)) for event in events]


def get_event(db: Session, event_id: int) -> dict:
    """Return one event with its seat information."""
    event = get_event_or_raise(db, event_id)
    return _event_to_out(event, _count_registrations(db, event_id))


def update_event(
    db: Session, event_id: int, data: EventUpdate, current_user: Employee
) -> dict:
    """Replace an event's editable fields. Only its creator or an admin may.

    Raises:
        EventNotFoundError, PermissionDeniedError, CapacityTooLowError
    """
    event = get_event_or_raise(db, event_id)
    _ensure_owner_or_admin(event.created_by, current_user)

    registered_count = _count_registrations(db, event_id)
    if data.max_capacity < registered_count:
        raise CapacityTooLowError()

    for field, value in data.model_dump().items():
        setattr(event, field, value)
    db.commit()
    db.refresh(event)
    return _event_to_out(event, registered_count)


def delete_event(db: Session, event_id: int, current_user: Employee) -> None:
    """Delete an event and its registrations. Only creator or admin may."""
    event = get_event_or_raise(db, event_id)
    _ensure_owner_or_admin(event.created_by, current_user)
    db.delete(event)
    db.commit()


# --------------------------------------------------------------------------- #
# Registrations
# --------------------------------------------------------------------------- #
def register_employee_for_event(
    db: Session, event_id: int, employee: Employee
) -> Registration:
    """Register ``employee`` for an event, enforcing all business rules.

    Raises:
        EventNotFoundError: the event does not exist.
        AlreadyRegisteredError: the employee already holds a seat.
        EventFullError: the event has reached max_capacity.
    """
    # Lock the event row so concurrent requests are checked one at a time.
    event = get_event_or_raise(db, event_id, lock=True)

    already_registered = db.scalar(
        select(Registration.id).where(
            Registration.event_id == event_id,
            Registration.employee_id == employee.id,
        )
    )
    if already_registered:
        raise AlreadyRegisteredError()

    if _count_registrations(db, event_id) >= event.max_capacity:
        raise EventFullError()

    registration = Registration(event_id=event_id, employee_id=employee.id)
    db.add(registration)
    try:
        db.commit()
    except IntegrityError:
        # The unique constraint caught a duplicate that slipped past the check.
        db.rollback()
        raise AlreadyRegisteredError()
    db.refresh(registration)
    return registration


def list_event_registrations(db: Session, event_id: int) -> list[Registration]:
    """Return everyone registered for an event (oldest registration first)."""
    get_event_or_raise(db, event_id)  # 404 if the event does not exist
    statement = (
        select(Registration)
        .where(Registration.event_id == event_id)
        .options(selectinload(Registration.employee))
        .order_by(Registration.registered_at, Registration.id)
    )
    return list(db.scalars(statement).all())


def list_employee_registrations(db: Session, employee: Employee) -> list[Registration]:
    """Return all registrations of one employee, with their events."""
    statement = (
        select(Registration)
        .where(Registration.employee_id == employee.id)
        .options(selectinload(Registration.event))
        .order_by(Registration.registered_at, Registration.id)
    )
    return list(db.scalars(statement).all())


def cancel_registration(
    db: Session, registration_id: int, current_user: Employee
) -> None:
    """Cancel a registration.

    Allowed for the registered employee, the event's creator, or an admin.

    Raises:
        RegistrationNotFoundError, PermissionDeniedError
    """
    registration = db.get(Registration, registration_id)
    if registration is None:
        raise RegistrationNotFoundError()

    is_registrant = registration.employee_id == current_user.id
    if not is_registrant:
        _ensure_owner_or_admin(registration.event.created_by, current_user)

    db.delete(registration)
    db.commit()
