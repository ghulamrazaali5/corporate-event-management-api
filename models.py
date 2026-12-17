"""SQLAlchemy ORM models: Employee, Event and Registration."""

import enum
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db import Base


class EventCategory(str, enum.Enum):
    """The kinds of events Acme Corp organises."""

    PRODUCT_LAUNCH = "product_launch"
    WORKSHOP = "workshop"  # technical workshops and training sessions
    TEAM_BUILDING = "team_building"
    CONFERENCE = "conference"  # corporate events and conferences


class Employee(Base):
    """An Acme Corp employee who can log in, create events and register."""

    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    department: Mapped[str | None] = mapped_column(String(100), default=None)
    # "employee" (default) or "admin". Admins can manage any event.
    role: Mapped[str] = mapped_column(String(20), default="employee")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Event(Base):
    """A company event that employees can register for."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text, default=None)
    category: Mapped[EventCategory] = mapped_column(
        Enum(EventCategory, name="event_category")
    )
    event_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    location: Mapped[str] = mapped_column(String(200))
    max_capacity: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Deleting an event also deletes its registrations.
    registrations: Mapped[list["Registration"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class Registration(Base):
    """Links one employee to one event (a seat at that event)."""

    __tablename__ = "registrations"
    # The database itself guarantees an employee cannot register twice for the
    # same event, even if two requests arrive at the same moment.
    __table_args__ = (
        UniqueConstraint("event_id", "employee_id", name="uq_event_employee"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    event: Mapped[Event] = relationship(back_populates="registrations")
    employee: Mapped[Employee] = relationship()
