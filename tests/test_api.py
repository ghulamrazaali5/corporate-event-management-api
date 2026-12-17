"""End-to-end tests for authentication, events and registrations."""

from datetime import datetime, timedelta, timezone

from tests.conftest import create_user_and_login


def event_payload(**overrides):
    """A valid event request body; pass keyword arguments to override fields."""
    payload = {
        "title": "Python Workshop",
        "description": "Hands-on FastAPI session",
        "category": "workshop",
        "event_date": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "location": "Training Room 2",
        "max_capacity": 2,
    }
    payload.update(overrides)
    return payload


def create_event(client, headers, **overrides):
    """Create an event through the API and return the response JSON."""
    response = client.post("/events", json=event_payload(**overrides), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# ------------------------------- auth ------------------------------------- #
def test_register_and_login(client):
    headers = create_user_and_login(client)
    response = client.get("/users/me", headers=headers)
    assert response.status_code == 200
    assert response.json()["email"] == "user@acme.com"
    assert "password" not in response.json()


def test_duplicate_email_returns_409(client):
    create_user_and_login(client)
    response = client.post(
        "/auth/register",
        json={"full_name": "Dup", "email": "user@acme.com", "password": "password123"},
    )
    assert response.status_code == 409


def test_wrong_password_returns_401(client):
    create_user_and_login(client)
    response = client.post(
        "/auth/login", data={"username": "user@acme.com", "password": "wrong-pass"}
    )
    assert response.status_code == 401


def test_endpoints_require_token(client):
    assert client.get("/events").status_code == 401
    assert client.get("/events", headers={"Authorization": "Bearer bad"}).status_code == 401


def test_register_rejects_short_password(client):
    response = client.post(
        "/auth/register",
        json={"full_name": "Short", "email": "s@acme.com", "password": "123"},
    )
    assert response.status_code == 422


# ------------------------------- events ----------------------------------- #
def test_create_and_get_event(client, auth_headers):
    event = create_event(client, auth_headers)
    assert event["registered_count"] == 0
    assert event["spots_left"] == 2

    response = client.get(f"/events/{event['id']}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["title"] == "Python Workshop"


def test_list_events_and_filter_by_category(client, auth_headers):
    create_event(client, auth_headers, category="workshop")
    create_event(client, auth_headers, title="Offsite Fun", category="team_building")

    assert len(client.get("/events", headers=auth_headers).json()) == 2
    filtered = client.get("/events?category=team_building", headers=auth_headers)
    assert [e["title"] for e in filtered.json()] == ["Offsite Fun"]


def test_invalid_event_data_returns_422(client, auth_headers):
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    for bad in (
        {"max_capacity": 0},
        {"title": "ab"},
        {"event_date": past},
        {"category": "party"},
    ):
        response = client.post("/events", json=event_payload(**bad), headers=auth_headers)
        assert response.status_code == 422, bad


def test_get_missing_event_returns_404(client, auth_headers):
    assert client.get("/events/999", headers=auth_headers).status_code == 404


def test_update_event(client, auth_headers):
    event = create_event(client, auth_headers)
    response = client.put(
        f"/events/{event['id']}",
        json=event_payload(title="Renamed Workshop", max_capacity=10),
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["title"] == "Renamed Workshop"
    assert response.json()["spots_left"] == 10


def test_only_creator_can_update_or_delete(client, auth_headers, other_headers):
    event = create_event(client, auth_headers)
    url = f"/events/{event['id']}"
    assert client.put(url, json=event_payload(), headers=other_headers).status_code == 403
    assert client.delete(url, headers=other_headers).status_code == 403


def test_delete_event(client, auth_headers):
    event = create_event(client, auth_headers)
    assert client.delete(f"/events/{event['id']}", headers=auth_headers).status_code == 204
    assert client.get(f"/events/{event['id']}", headers=auth_headers).status_code == 404
    assert client.delete("/events/999", headers=auth_headers).status_code == 404


def test_cannot_lower_capacity_below_registrations(client, auth_headers):
    event = create_event(client, auth_headers, max_capacity=2)
    client.post(f"/events/{event['id']}/registrations", headers=auth_headers)
    response = client.put(
        f"/events/{event['id']}", json=event_payload(max_capacity=1), headers=auth_headers
    )
    assert response.status_code == 200  # 1 registration fits in capacity 1

    other = create_user_and_login(client, email="b@acme.com")
    client.put(
        f"/events/{event['id']}", json=event_payload(max_capacity=2), headers=auth_headers
    )
    client.post(f"/events/{event['id']}/registrations", headers=other)
    response = client.put(
        f"/events/{event['id']}", json=event_payload(max_capacity=1), headers=auth_headers
    )
    assert response.status_code == 409


# ---------------------------- registrations -------------------------------- #
def test_register_for_event(client, auth_headers):
    event = create_event(client, auth_headers)
    response = client.post(f"/events/{event['id']}/registrations", headers=auth_headers)
    assert response.status_code == 201
    assert response.json()["employee"]["email"] == "user@acme.com"

    updated = client.get(f"/events/{event['id']}", headers=auth_headers).json()
    assert updated["registered_count"] == 1
    assert updated["spots_left"] == 1


def test_duplicate_registration_returns_409(client, auth_headers):
    event = create_event(client, auth_headers)
    url = f"/events/{event['id']}/registrations"
    assert client.post(url, headers=auth_headers).status_code == 201
    assert client.post(url, headers=auth_headers).status_code == 409


def test_registration_beyond_capacity_returns_409(client, auth_headers, other_headers):
    event = create_event(client, auth_headers, max_capacity=1)
    url = f"/events/{event['id']}/registrations"
    assert client.post(url, headers=auth_headers).status_code == 201
    response = client.post(url, headers=other_headers)
    assert response.status_code == 409
    assert "full" in response.json()["detail"].lower()


def test_register_for_missing_event_returns_404(client, auth_headers):
    assert client.post("/events/999/registrations", headers=auth_headers).status_code == 404
    assert client.get("/events/999/registrations", headers=auth_headers).status_code == 404


def test_list_event_registrations(client, auth_headers, other_headers):
    event = create_event(client, auth_headers)
    url = f"/events/{event['id']}/registrations"
    client.post(url, headers=auth_headers)
    client.post(url, headers=other_headers)

    response = client.get(url, headers=auth_headers)
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_cancel_registration_frees_a_seat(client, auth_headers, other_headers):
    event = create_event(client, auth_headers, max_capacity=1)
    url = f"/events/{event['id']}/registrations"
    registration = client.post(url, headers=auth_headers).json()

    response = client.delete(f"/registrations/{registration['id']}", headers=auth_headers)
    assert response.status_code == 204
    # The freed seat can now be taken by someone else.
    assert client.post(url, headers=other_headers).status_code == 201


def test_cancel_registration_errors(client, auth_headers, other_headers):
    event = create_event(client, auth_headers)
    registration = client.post(
        f"/events/{event['id']}/registrations", headers=other_headers
    ).json()

    assert client.delete("/registrations/999", headers=auth_headers).status_code == 404
    # auth_headers owns the event, so the creator may cancel the attendee.
    third = create_user_and_login(client, email="third@acme.com")
    assert client.delete(f"/registrations/{registration['id']}", headers=third).status_code == 403
    assert client.delete(f"/registrations/{registration['id']}", headers=auth_headers).status_code == 204


def test_my_registrations(client, auth_headers):
    event = create_event(client, auth_headers)
    client.post(f"/events/{event['id']}/registrations", headers=auth_headers)
    response = client.get("/users/me/registrations", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()[0]["event"]["title"] == "Python Workshop"
