"""Shared pytest fixtures.

Tests run against an in-memory SQLite database, so no PostgreSQL server is
needed. The real ``get_db`` dependency is replaced with one that uses it.
"""

import os

# Must be set before the application modules are imported.
os.environ["DATABASE_URL"] = "sqlite://"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from db import Base, get_db
from main import app


@pytest.fixture()
def client():
    """A test client with a fresh, empty database for every test."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # keep one in-memory database alive
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def create_user_and_login(client, email="user@acme.com", password="password123"):
    """Register an employee, log in and return the Authorization header."""
    client.post(
        "/auth/register",
        json={"full_name": "Test User", "email": email, "password": password},
    )
    response = client.post(
        "/auth/login", data={"username": email, "password": password}
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def auth_headers(client):
    """Authorization header of a logged-in employee."""
    return create_user_and_login(client)


@pytest.fixture()
def other_headers(client):
    """Authorization header of a second, different employee."""
    return create_user_and_login(client, email="other@acme.com")
