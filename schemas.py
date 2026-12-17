"""Pydantic schemas used to validate requests and shape responses."""

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from models import EventCategory


# --------------------------------------------------------------------------- #
# Authentication / employees
# --------------------------------------------------------------------------- #
class EmployeeCreate(BaseModel):
    """Payload for creating a new employee account."""

    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: str = Field(min_length=2, max_length=100, examples=["Ayesha Khan"])
    email: EmailStr = Field(examples=["ayesha.khan@acme.com"])
    password: str = Field(min_length=8, max_length=72, examples=["s3cret-pass"])
    department: str | None = Field(default=None, max_length=100, examples=["Engineering"])


class EmployeeOut(BaseModel):
    """Public employee data (never includes the password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: EmailStr
    department: str | None
    role: str


class Token(BaseModel):
    """Response returned after a successful login."""

    access_token: str
    token_type: str = "bearer"


# --------------------------------------------------------------------------- #
# Events
# --------------------------------------------------------------------------- #
class EventBase(BaseModel):
    """Fields shared by event create and update requests."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=100, examples=["Q1 Product Launch"])
    description: str | None = Field(default=None, max_length=1000)
    category: EventCategory
    event_date: datetime = Field(examples=["2030-01-15T10:00:00Z"])
    location: str = Field(min_length=1, max_length=200, examples=["Main Hall, Karachi HQ"])
    max_capacity: int = Field(gt=0, le=100_000, examples=[50])

    @field_validator("event_date")
    @classmethod
    def event_date_must_be_in_future(cls, value: datetime) -> datetime:
        """Reject past dates. Naive datetimes are treated as UTC."""
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        if value <= datetime.now(timezone.utc):
            raise ValueError("event_date must be in the future")
        return value


class EventCreate(EventBase):
    """Payload for POST /events."""


class EventUpdate(EventBase):
    """Payload for PUT /events/{id} (PUT replaces all editable fields)."""


class EventOut(BaseModel):
    """Event data returned by the API, including live seat information."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str | None
    category: EventCategory
    event_date: datetime
    location: str
    max_capacity: int
    created_by: int
    registered_count: int
    spots_left: int


class EventSummary(BaseModel):
    """Short event description embedded inside a registration."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    category: EventCategory
    event_date: datetime
    location: str


# --------------------------------------------------------------------------- #
# Registrations
# --------------------------------------------------------------------------- #
class RegistrationOut(BaseModel):
    """A registration together with the employee who made it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    employee_id: int
    registered_at: datetime
    employee: EmployeeOut


class MyRegistrationOut(BaseModel):
    """A registration together with the event it belongs to."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    registered_at: datetime
    event: EventSummary
