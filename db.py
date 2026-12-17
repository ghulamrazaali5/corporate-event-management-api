"""Database connection and application configuration.

Settings are read from environment variables (or a local ``.env`` file) so
that no secrets are hard-coded in the source code.
"""

import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Load variables from a .env file if one exists (real env vars still win).
load_dotenv()

DATABASE_URL: str = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/event_management",
)

# JWT settings. SECRET_KEY must be changed in any real deployment.
SECRET_KEY: str = os.getenv("SECRET_KEY", "change-me-in-production")
JWT_ALGORITHM: str = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

# pool_pre_ping drops stale connections instead of failing on the next query.
engine = create_engine(DATABASE_URL, pool_pre_ping=True)

SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)


class Base(DeclarativeBase):
    """Base class that all SQLAlchemy models inherit from."""


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session per request.

    The session is always closed afterwards, even if the request fails.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
