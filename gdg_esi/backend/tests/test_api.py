import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_password
from app.main import app
from app.models import Bank, User, Role, Transaction, AlertRule, Event, AIEventSuggestion

PASSWORD = "Test-Demo-Password-2026"


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        b1 = Bank(name="Test Bank One", code="TB1", details={"capacity_tx_per_hour": "40"})
        b2 = Bank(name="Test Bank Two", code="TB2", details={"capacity_tx_per_hour": "1000"})
        db.add_all([b1, b2]); db.flush()
        central = User(email="central@example.org", password_hash=hash_password(PASSWORD), full_name="Central",
            role=Role.CENTRAL_ADMIN, source_id="CENTRAL")
        bank_user = User(email="bank1@example.org", password_hash=hash_password(PASSWORD), full_name="Bank One User",
            role=Role.BANK_USER, bank_id=b1.id, source_id="BANK1")
        bank_peer = User(email="bank1-peer@example.org", password_hash=hash_password(PASSWORD), full_name="Bank One Peer",
            role=Role.BANK_USER, bank_id=b1.id, source_id="BANK1PEER")
        bank_admin = User(email="bankadmin@example.org", password_hash=hash_password(PASSWORD), full_name="Bank One Admin",
            role=Role.BANK_ADMIN, bank_id=b1.id, source_id="BANKADMIN")
        bank_two = User(email="bank2@example.org", password_hash=hash_password(PASSWORD), full_name="Bank Two User",
            role=Role.BANK_USER, bank_id=b2.id, source_id="BANK2")
        db.add_all([central, bank_user, bank_peer, bank_admin, bank_two])
        start = datetime(2026, 10, 1, tzinfo=timezone(timedelta(hours=1)))
        db.add_all([Transaction(bank_id=b1.id, occurred_at=start + timedelta(hours=i), channel="TPE", tx_type="ACHAT",
            volume=50, source="dataset", approved_count=49, declined_count=1, amount_dzd=5000) for i in range(31 * 24)])
        db.add(AlertRule(bank_id=b1.id, name="Test rule", threshold_pct=25, absolute_volume_threshold=1,
            horizon_hours=24, severity="medium", active=True))
        db.commit()
    def override_db():
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def token(client, email):
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth(value):
    return {"Authorization": f"Bearer {value}"}


def event_payload(start, end, **overrides):
    payload = {"title": "Date validation event", "category": "campaign",
        "starts_at": start.isoformat(), "ends_at": end.isoformat(), "visibility": "submitted",
        "expected_uplift_pct": 5}
    payload.update(overrides)
    return payload


def test_health_and_auth_required(client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/api/dashboard").status_code == 401


def test_dashboard_includes_model_metadata_without_changing_forecast_data(client, monkeypatch):
    import app.routers.api as api_router

    forecast_time = datetime.now(timezone.utc) + timedelta(hours=1)
    forecast_point = {
        "timestamp": forecast_time.isoformat(),
        "predicted_volume": 120,
        "baseline_volume": 110,
        "lower_bound": 90,
        "upper_bound": 140,
        "model": "deploy_final_catboost",
    }
    monkeypatch.setattr(api_router, "forecast", lambda *_args, **_kwargs: (
        [forecast_point],
        {"selected_model": "deploy_final CatBoost", "artifact_data_cutoff": "2026-10-31T00:00:00+01:00"},
    ))
    bank_user = token(client, "bank1@example.org")

    response = client.get("/api/dashboard?bank_id=1", headers=auth(bank_user))

    assert response.status_code == 200
    result = response.json()
    assert result["forecast"] == [forecast_point]
    assert result["forecast_model"] == "deploy_final CatBoost"
    assert result["forecast_artifact_cutoff"] == "2026-10-31T00:00:00+01:00"
    assert result["forecast_input_cutoff"] is not None


def test_dashboard_can_skip_forecast_generation(client, monkeypatch):
    import app.routers.api as api_router

    def unexpected_forecast(*_args, **_kwargs):
        pytest.fail("A metadata-only dashboard request must not run forecast inference.")

    monkeypatch.setattr(api_router, "forecast", unexpected_forecast)
    bank_user = token(client, "bank1@example.org")

    response = client.get(
        "/api/dashboard?bank_id=1&include_forecast=false",
        headers=auth(bank_user),
    )

    assert response.status_code == 200
    result = response.json()
    assert result["forecast"] == []
    assert result["channel_mix"] == [{"name": "TPE", "transactions": 37200, "share_pct": 100.0}]
    assert result["data_notice"] == "Forecast generation was skipped for this dashboard request."


def test_forecast_evaluation_metadata_does_not_run_forecast(client, monkeypatch):
    import app.routers.api as api_router

    def unexpected_forecast(*_args, **_kwargs):
        pytest.fail("Evaluation metadata must not trigger forecast generation.")

    monkeypatch.setattr(api_router, "forecast", unexpected_forecast)
    bank_user = token(client, "bank1@example.org")

    response = client.get(
        "/api/forecasts/evaluation?horizon_hours=48",
        headers=auth(bank_user),
    )

    assert response.status_code == 200
    result = response.json()
    assert result["selected_model"] == "deploy_final CatBoost (peak-aware)"
    assert result["horizon_hours"] == 48
    assert result["available"] is False
    assert result["validation"] is None
    assert result["supported_horizons"] == [1, 24, 168, 720]


def test_forecast_endpoint_supports_720_hour_horizon(client):
    bank_user = token(client, "bank1@example.org")
    response = client.get(
        "/api/forecasts?bank_id=1&horizon_hours=720",
        headers=auth(bank_user),
    )
    assert response.status_code == 200, response.text
    assert response.json()["horizon_hours"] == 720
    assert len(response.json()["data"]) == 720


def test_central_administrator_can_load_network_history_without_selecting_bank(client):
    central = token(client, "central@example.org")
    response = client.get("/api/forecasts/history?limit=3", headers=auth(central))
    assert response.status_code == 200, response.text
    assert len(response.json()) == 3
    assert all(row["volume"] == 50 for row in response.json())


def test_bank_administrator_management_stays_in_own_organization(client):
    admin = token(client, "bankadmin@example.org")
    users = client.get("/api/auth/users", headers=auth(admin))
    assert users.status_code == 200
    assert all(u["bank_id"] == 1 for u in users.json())
    denied = client.post("/api/auth/register", headers=auth(admin), json={
        "email":"otherbank@example.org", "password":PASSWORD, "full_name":"Out of scope",
        "role":"bank_user", "bank_id":2,
    })
    assert denied.status_code == 403
    assert client.post("/api/banks", headers=auth(admin), json={"name":"Forbidden","code":"FORBIDDEN"}).status_code == 403


def test_central_administrator_can_create_update_and_delete_bank_details(client):
    central = token(client, "central@example.org")
    headers = auth(central)
    created = client.post("/api/banks", headers=headers, json={
        "name": "Managed Bank", "code": "MANAGED", "details": {"capacity_tx_per_hour": 1200},
    })
    assert created.status_code == 201, created.text
    bank_id = created.json()["id"]
    assert created.json()["capacity_tx_per_hour"] == 1200

    updated = client.patch(f"/api/banks/{bank_id}", headers=headers, json={
        "name": "Managed Bank Updated", "code": "MANAGED2", "details": {"region": "North"},
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Managed Bank Updated"
    assert updated.json()["region"] == "North"

    deleted = client.delete(f"/api/banks/{bank_id}", headers=headers)
    assert deleted.status_code == 204
    assert all(bank["id"] != bank_id for bank in client.get("/api/banks", headers=headers).json())


def test_event_categories_are_database_backed_and_role_filtered(client):
    central = token(client, "central@example.org")
    bank_user = token(client, "bank1@example.org")
    created = client.post("/api/event-categories", headers=auth(central), json={
        "name": "Fête régionale", "label": "Regional festival", "active": True,
    })
    assert created.status_code == 201, created.text
    category_name = created.json()["name"]
    assert any(item["name"] == category_name for item in client.get(
        "/api/event-categories", headers=auth(bank_user)).json())

    disabled = client.patch(f"/api/event-categories/{category_name}", headers=auth(central), json={
        "name": category_name, "label": "Regional festival", "active": False,
    })
    assert disabled.status_code == 200, disabled.text
    assert any(item["name"] == category_name and not item["active"] for item in client.get(
        "/api/event-categories", headers=auth(central)).json())
    assert all(item["name"] != category_name for item in client.get(
        "/api/event-categories", headers=auth(bank_user)).json())
    assert client.post("/api/event-categories", headers=auth(bank_user), json={
        "name": "forbidden", "label": "Forbidden",
    }).status_code == 403


def test_pending_event_visibility_and_reviewer_notifications(client):
    bank_user = token(client, "bank1@example.org")
    bank_peer = token(client, "bank1-peer@example.org")
    bank_admin = token(client, "bankadmin@example.org")
    bank_two = token(client, "bank2@example.org")
    start = datetime.now(ZoneInfo("Africa/Algiers")).replace(second=0, microsecond=0) + timedelta(days=2)

    private = client.post("/api/events", headers=auth(bank_user), json=event_payload(
        start, start + timedelta(hours=1), title="Private review", visibility="organization_only"))
    assert private.status_code == 201 and private.json()["status"] == "pending"
    private_id = private.json()["id"]
    received = client.get("/api/notifications?unread_only=true", headers=auth(bank_admin))
    assert received.status_code == 200
    assert len(received.json()) == 1 and received.json()[0]["event_id"] == private_id
    assert client.get("/api/notifications", headers=auth(bank_peer)).json() == []
    assert private_id in {row["id"] for row in client.get("/api/events/submissions", headers=auth(bank_user)).json()}



    assert all(row["id"] != private_id for row in client.get("/api/events", headers=auth(bank_peer)).json())
    assert all(row["id"] != private_id for row in client.get("/api/events", headers=auth(bank_two)).json())
    assert client.get(f"/api/events/{private_id}", headers=auth(bank_peer)).status_code == 404
    assert private_id in {row["id"] for row in client.get("/api/events/pending", headers=auth(bank_admin)).json()}

    approved_private = client.post(f"/api/events/{private_id}/approve", headers=auth(bank_admin))
    assert approved_private.status_code == 200 and approved_private.json()["status"] == "approved"
    assert any(row["id"] == private_id for row in client.get("/api/events", headers=auth(bank_peer)).json())
    assert all(row["id"] != private_id for row in client.get("/api/events", headers=auth(bank_two)).json())
    assert client.get("/api/notifications?unread_only=true", headers=auth(bank_admin)).json() == []
    owner_notices = client.get("/api/notifications?unread_only=true", headers=auth(bank_user)).json()
    status_notice = next(row for row in owner_notices if row["category"] == "event_status")
    assert status_notice["event_id"] == private_id and status_notice["event_status"] == "approved"
    assert client.get("/api/notifications", headers=auth(bank_peer)).json() == []
    assert client.post(f"/api/notifications/{status_notice['id']}/read", headers=auth(bank_peer)).status_code == 404
    assert client.post(f"/api/notifications/{status_notice['id']}/read", headers=auth(bank_user)).status_code == 200

    public = client.post("/api/events", headers=auth(bank_user), json=event_payload(
        start + timedelta(days=1), start + timedelta(days=1, hours=1), title="Published review",
        visibility="submitted"))
    assert public.status_code == 201 and public.json()["status"] == "pending"
    public_id = public.json()["id"]
    assert client.post(f"/api/events/{public_id}/approve", headers=auth(bank_admin)).status_code == 200
    assert any(row["id"] == public_id for row in client.get("/api/events", headers=auth(bank_two)).json())
    assert client.get(f"/api/events/{public_id}", headers=auth(bank_two)).status_code == 200
    assert any(row["id"] == public_id for row in client.get("/api/calendar/events", headers=auth(bank_two)).json())

    rejected = client.post("/api/events", headers=auth(bank_user), json=event_payload(
        start + timedelta(days=2), start + timedelta(days=2, hours=1), title="Rejected review"))
    assert rejected.status_code == 201 and rejected.json()["status"] == "pending"
    rejected_id = rejected.json()["id"]
    rejected_notice = client.get("/api/notifications?unread_only=true", headers=auth(bank_admin)).json()
    assert any(row["event_id"] == rejected_id for row in rejected_notice)
    decision = client.post(f"/api/events/{rejected_id}/reject", headers=auth(bank_admin), json={"comment": "Not approved"})
    assert decision.status_code == 200 and decision.json()["status"] == "rejected"
    assert client.get("/api/notifications?unread_only=true", headers=auth(bank_admin)).json() == []
    assert any(row["id"] == rejected_id and row["status"] == "rejected" for row in
        client.get("/api/events/submissions", headers=auth(bank_user)).json())
    assert all(row["id"] != rejected_id for row in client.get("/api/events", headers=auth(bank_peer)).json())
    assert all(row["id"] != rejected_id for row in client.get("/api/calendar/events", headers=auth(bank_user)).json())


def test_calendar_and_forecasts_respect_event_statuses(client):
    bank_user = token(client, "bank1@example.org")
    forecast_before = client.get("/api/forecasts?bank_id=1&horizon_hours=1", headers=auth(bank_user)).json()
    start = datetime.fromisoformat(forecast_before["data"][0]["timestamp"])
    statuses = {"approved": 5, "confirmed": 7, "estimated": 11, "proposed": 100,
                "pending": 200, "rejected": 300}
    db_session = next(app.dependency_overrides[get_db]())
    rows = []
    for status, uplift in statuses.items():
        event = Event(bank_id=1, title=f"{status} status", category="campaign",
            starts_at=start, ends_at=start + timedelta(hours=1), expected_uplift_pct=uplift,
            status=status, validation_status=status, visibility="published", source="dataset")
        db_session.add(event)
        rows.append((status, event))
    db_session.commit()
    ids = {status: event.id for status, event in rows}
    db_session.close()

    calendar = client.get("/api/calendar/events?bank_id=1", headers=auth(bank_user))
    assert calendar.status_code == 200, calendar.text
    visible_ids = {row["id"] for row in calendar.json()}
    assert all(ids[status] in visible_ids for status in ("approved", "confirmed", "estimated", "proposed"))
    assert all(ids[status] not in visible_ids for status in ("pending", "rejected"))

    forecast_after = client.get("/api/forecasts?bank_id=1&horizon_hours=1", headers=auth(bank_user)).json()
    point = forecast_after["data"][0]
    assert point["event_uplift_pct"] == 23
    assert {row["status"] for row in forecast_after["events_considered"]} == {"approved", "confirmed", "estimated"}


def test_bank_isolation_and_confidential_event_visibility(client):
    bank_one = token(client, "bank1@example.org")
    bank_two = token(client, "bank2@example.org")
    assert client.get("/api/dashboard?bank_id=2", headers=auth(bank_one)).status_code == 403
    start = datetime.now(ZoneInfo("Africa/Algiers")).replace(second=0, microsecond=0) + timedelta(days=1)
    event = client.post("/api/events", headers=auth(bank_one), json={
        "title": "Private maintenance", "category": "maintenance",
        "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat(),
        "visibility": "organization_only", "expected_uplift_pct": 0,
    })
    assert event.status_code == 201, event.text
    assert event.json()["status"] == "pending"
    assert event.json()["visibility"] == "organization_only"
    assert any(x["title"] == "Private maintenance" for x in client.get("/api/events", headers=auth(bank_one)).json())
    assert not any(x["title"] == "Private maintenance" for x in client.get("/api/events", headers=auth(bank_two)).json())
    bank_admin = token(client, "bankadmin@example.org")
    approved = client.post(f"/api/events/{event.json()['id']}/approve", headers=auth(bank_admin))
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    assert approved.json()["visibility"] == "organization_only"
    assert not any(x["title"] == "Private maintenance" for x in client.get("/api/events", headers=auth(bank_two)).json())
    assert not any(x["title"] == "Private maintenance" for x in client.get("/api/calendar/events?bank_id=2", headers=auth(bank_two)).json())


def test_bank_admin_and_central_admin_publish_without_review(client):
    admin = token(client, "bankadmin@example.org")
    central = token(client, "central@example.org")
    start = datetime.now(ZoneInfo("Africa/Algiers")).replace(second=0, microsecond=0) + timedelta(days=2)
    bank_event = client.post("/api/events", headers=auth(admin), json=event_payload(
        start, start + timedelta(hours=1), bank_id=1))
    assert bank_event.status_code == 201, bank_event.text
    assert bank_event.json()["status"] == "approved"
    assert bank_event.json()["visibility"] == "published"

    global_event = client.post("/api/events", headers=auth(central), json=event_payload(
        start + timedelta(hours=2), start + timedelta(hours=3), visibility="submitted"))
    assert global_event.status_code == 201, global_event.text
    assert global_event.json()["bank_id"] is None
    assert global_event.json()["status"] == "approved"
    assert global_event.json()["visibility"] == "published"


def test_event_creation_rejects_past_and_accepts_current_future_times(client):
    bank_one = token(client, "bank1@example.org")
    now = datetime.now(ZoneInfo("Africa/Algiers"))
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = (today_start - timedelta(days=1)).replace(hour=9)
    today_earlier = (now - timedelta(hours=1)).replace(second=0, microsecond=0)
    today_future = now.replace(second=0, microsecond=0) + timedelta(minutes=3)
    tomorrow = (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)

    for start in (yesterday, today_earlier):
        response = client.post("/api/events", headers=auth(bank_one), json=event_payload(start, start + timedelta(hours=1)))
        assert response.status_code == 422
        assert response.json()["detail"] == "You cannot create an event in the past. Please select the current date or a future date."
    for start in (today_future, tomorrow):
        response = client.post("/api/events", headers=auth(bank_one), json=event_payload(start, start + timedelta(hours=1)))
        assert response.status_code == 201, response.text


def test_event_end_must_be_later_and_edit_cannot_move_event_to_past(client):
    bank_one = token(client, "bank1@example.org")
    now = datetime.now(ZoneInfo("Africa/Algiers"))
    start = now.replace(second=0, microsecond=0) + timedelta(days=1)
    invalid_end = client.post("/api/events", headers=auth(bank_one), json=event_payload(start, start))
    assert invalid_end.status_code == 422
    assert "later than its start" in invalid_end.json()["detail"]

    created = client.post("/api/events", headers=auth(bank_one), json=event_payload(start, start + timedelta(hours=1)))
    assert created.status_code == 201, created.text
    yesterday = (now - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    response = client.patch(f"/api/events/{created.json()['id']}", headers=auth(bank_one),
        json=event_payload(yesterday, yesterday + timedelta(hours=1)))
    assert response.status_code == 422
    assert response.json()["detail"] == "You cannot create an event in the past. Please select the current date or a future date."


def test_historical_event_remains_visible_and_dates_are_immutable(client):
    bank_one = token(client, "bank1@example.org")
    db_session = next(app.dependency_overrides[get_db]())
    historic_start = datetime(2025, 1, 2, 9, tzinfo=ZoneInfo("Africa/Algiers"))
    historical = Event(bank_id=1, title="Imported historical event", category="dataset",
        starts_at=historic_start, ends_at=historic_start + timedelta(hours=1), status="approved",
        visibility="published", source="dataset")
    db_session.add(historical); db_session.commit(); historical_id = historical.id
    db_session.close()
    listed = client.get("/api/events", headers=auth(bank_one))
    assert listed.status_code == 200
    assert any(event["id"] == historical_id for event in listed.json())

    central = token(client, "central@example.org")
    metadata_edit = event_payload(historic_start, historic_start + timedelta(hours=1), title="Corrected historical title", visibility="published")
    changed = client.patch(f"/api/events/{historical_id}", headers=auth(central), json=metadata_edit)
    # Confirmed historical data can remain viewable; changing only descriptive information
    # is permitted when the event's historic dates are carried through unchanged.
    assert changed.status_code == 200, changed.text
    assert changed.json()["status"] == "approved"
    moved = event_payload(historic_start - timedelta(days=1), historic_start, title="Moved historical title")
    rejected = client.patch(f"/api/events/{historical_id}", headers=auth(central), json=moved)
    assert rejected.status_code == 422


def test_event_approval_audit_and_bank_users_cannot_admin(client):
    bank_one = token(client, "bank1@example.org")
    central = token(client, "central@example.org")
    before = client.get("/api/forecasts?bank_id=1&horizon_hours=1", headers=auth(bank_one)).json()["data"][0]
    start = datetime.fromisoformat(before["timestamp"])
    created = client.post("/api/events", headers=auth(bank_one), json={
        "title": "Submitted event", "category": "campaign",
        "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat(),
        "visibility": "submitted", "expected_uplift_pct": 15,
    })
    assert created.status_code == 201
    event_id = created.json()["id"]
    assert created.json()["status"] == "pending"
    assert client.get("/api/forecasts?bank_id=1&horizon_hours=1", headers=auth(bank_one)).json()["data"][0]["event_uplift_pct"] == 0
    decision = client.post(f"/api/events/{event_id}/approve", headers=auth(central), json={"comment":"Approved for scheduled operations."})
    assert decision.status_code == 200 and decision.json()["status"] == "approved"
    assert decision.json()["validation_comment"] == "Approved for scheduled operations."
    after = client.get("/api/forecasts?bank_id=1&horizon_hours=1", headers=auth(bank_one)).json()["data"][0]
    assert after["event_uplift_pct"] == 15
    assert after["predicted_volume"] > before["predicted_volume"]
    assert client.get("/api/auth/audit", headers=auth(central)).status_code == 200
    assert client.get("/api/auth/users", headers=auth(bank_one)).status_code == 403


def test_rule_suggestions_are_separate_and_convert_to_pending_event(client):
    bank_one = token(client, "bank1@example.org")
    central = token(client, "central@example.org")
    db_session = next(app.dependency_overrides[get_db]())
    # Add repeatable high Mondays to the synthetic test history as actual data rows.
    for day in (5, 12, 19, 26):
        stamp = datetime(2026, 10, day, 9, tzinfo=ZoneInfo("Africa/Algiers"))
        db_session.add(Transaction(bank_id=1, occurred_at=stamp, channel="TPE", tx_type="ACHAT",
            volume=100, source="dataset", approved_count=98, declined_count=2, amount_dzd=10000))
    db_session.commit(); db_session.close()

    generated = client.post("/api/event-intelligence/generate?bank_id=1&horizon_hours=336", headers=auth(bank_one))
    assert generated.status_code == 200, generated.text
    suggestions = generated.json()
    assert suggestions and all(x["status"] == "suggested" and x["rule_based"] for x in suggestions)
    assert all("not a verified real-world event" in x["explanation"] for x in suggestions)
    suggestion_id = suggestions[0]["id"]
    assert client.get("/api/calendar/events?bank_id=1", headers=auth(bank_one)).status_code == 200

    accepted = client.post(f"/api/event-intelligence/suggestions/{suggestion_id}/accept", headers=auth(bank_one))
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    converted = client.post(f"/api/event-intelligence/suggestions/{suggestion_id}/convert", headers=auth(bank_one), json={
        "bank_id":1,"title":"Reviewed activity watch","category":"transaction_peak_watch",
        "starts_at":suggestions[0]["starts_at"],"ends_at":suggestions[0]["ends_at"],
        "visibility":"submitted","channels":["TPE"],"expected_uplift_pct":10,
        "source_reference":"Reviewed rule-based historical pattern",
    })
    assert converted.status_code == 201, converted.text
    event = converted.json()
    assert event["status"] == "pending" and event["source"] == "ai_rule_suggestion"
    assert any(x["id"] == event["id"] for x in client.get("/api/events/submissions", headers=auth(bank_one)).json())
    pending_before = client.get("/api/forecasts?bank_id=1&horizon_hours=336", headers=auth(bank_one)).json()
    assert all(point["event_uplift_pct"] == 0 for point in pending_before["data"])

    reviewed = client.post(f"/api/events/{event['id']}/approve", headers=auth(central), json={"comment":"Reviewed and approved."})
    assert reviewed.status_code == 200 and reviewed.json()["validation_comment"] == "Reviewed and approved."
    pending_after = client.get("/api/forecasts?bank_id=1&horizon_hours=336", headers=auth(bank_one)).json()
    assert any(point["event_uplift_pct"] == 10 for point in pending_after["data"])
    assert client.get(f"/api/events/{event['id']}/audit-logs", headers=auth(central)).status_code == 200

    remaining = [item for item in suggestions[1:] if item["status"] == "suggested"]
    if remaining:
        dismissed = client.post(f"/api/event-intelligence/suggestions/{remaining[0]['id']}/dismiss", headers=auth(bank_one))
        assert dismissed.status_code == 200 and dismissed.json()["status"] == "dismissed"


def test_forecast_alert_generation_and_acknowledgement(client):
    bank_one = token(client, "bank1@example.org")
    forecast = client.get("/api/forecasts?bank_id=1&horizon_hours=1", headers=auth(bank_one))
    assert forecast.status_code == 200, forecast.text
    assert forecast.json()["is_demo"] is False
    assert len(forecast.json()["data"]) == 1
    alerts = client.post("/api/alerts/generate?bank_id=1&horizon_hours=1", headers=auth(bank_one))
    assert alerts.status_code == 200 and len(alerts.json()) == 1
    item = alerts.json()[0]
    assert item["title"] == "Forecast risk estimate"
    assert item["metrics"]["expected_volume"] == 50
    assert client.post("/api/alerts/generate?bank_id=1&horizon_hours=1", headers=auth(bank_one)).json() == []
    user_notifications = client.get("/api/notifications?unread_only=true", headers=auth(bank_one)).json()
    assert any(item["category"] == "forecast_alert" for item in user_notifications)
    peer_notifications = client.get("/api/notifications?unread_only=true", headers=auth(token(client, "bank1-peer@example.org"))).json()
    assert any(item["category"] == "forecast_alert" for item in peer_notifications)
    assert client.get("/api/notifications", headers=auth(token(client, "bank2@example.org"))).json() == []
    action = client.post(f"/api/alerts/{item['id']}/acknowledge", headers=auth(bank_one))
    assert action.status_code == 200 and action.json()["status"] == "acknowledged"


def test_model_warning_notifications_stop_after_24_hours(client, monkeypatch):
    import app.services.alert_service as alert_service

    bank_user = token(client, "bank1@example.org")
    now = datetime.now(timezone.utc)
    points = [
        {
            "timestamp": (now + timedelta(hours=1)).isoformat(),
            "predicted_volume": 130, "baseline_volume": 100,
            "usual_volume": 100, "lower_bound": 90, "upper_bound": 140,
            "alert_probability": 0.4, "alert": False, "alert_level": "Watch",
            "alert_model_horizon": 24, "threshold_volume": 125, "channel": "TPE",
            "alert_should_notify": False,
        },
        {
            "timestamp": (now + timedelta(hours=2)).isoformat(),
            "predicted_volume": 100, "baseline_volume": 100,
            "usual_volume": 100, "lower_bound": 90, "upper_bound": 110,
            "alert_probability": 0.4, "alert": False, "alert_level": "Watch",
            "alert_model_horizon": 24, "threshold_volume": 125, "channel": "ecommerce",
            "alert_should_notify": False,
        },
        {
            "timestamp": (now + timedelta(hours=24)).isoformat(),
            "predicted_volume": 100, "baseline_volume": 100,
            "usual_volume": 100, "lower_bound": 90, "upper_bound": 110,
            "alert_probability": 0.9, "alert": True, "alert_level": "Warning",
            "alert_model_horizon": 24, "threshold_volume": 95, "channel": "MOBILE",
            "alert_should_notify": True,
        },
        {
            "timestamp": (now + timedelta(hours=25)).isoformat(),
            "predicted_volume": 100, "baseline_volume": 100,
            "usual_volume": 100, "lower_bound": 90, "upper_bound": 110,
            "alert_probability": 0.9, "alert": True, "alert_level": "Warning",
            "alert_model_horizon": 24, "threshold_volume": 95, "channel": "GAB",
            "alert_should_notify": False,
        },
    ]
    notified_channels = []
    monkeypatch.setattr(alert_service, "forecast", lambda *_args, **_kwargs: (
        points, {"selected_model": "test-model", "forecast_origin": now.isoformat()},
    ))
    monkeypatch.setattr(
        alert_service,
        "notify_forecast_alert",
        lambda _db, alert: notified_channels.append(alert.metrics["channel"]),
    )

    response = client.post(
        "/api/alerts/generate?bank_id=1&horizon_hours=720",
        headers=auth(bank_user),
    )

    assert response.status_code == 200, response.text
    alerts = response.json()
    assert len(alerts) == 4
    assert notified_channels == ["TPE", "MOBILE"]
    assert alerts[-1]["metrics"]["model_notification_due"] is False


def test_assistant_uses_authorized_aggregates_and_persists_follow_up_history(client, monkeypatch):
    bank_user = token(client, "bank1@example.org")
    headers = auth(bank_user)
    assistant_calls = []
    responses = iter([
        {
            "tool_calls": [{
                "id": "tool-1",
                "type": "function",
                "function": {"name": "transaction_statistics", "arguments": '{"group_by":"none"}'},
            }],
        },
        {"content": "The historical volume is 37,200 transactions."},
        {
            "tool_calls": [{
                "id": "tool-2",
                "type": "function",
                "function": {"name": "transaction_statistics", "arguments": '{"group_by":"none"}'},
            }],
        },
        {"content": "The historical approval rate is 98.00%."},
    ])

    def provider(messages):
        assistant_calls.append(messages)
        return next(responses)

    monkeypatch.setattr("app.services.assistant._provider_response", provider)
    first = client.post("/api/assistant/chat", headers=headers, json={
        "message": "Quel est le volume total ?",
        "source": "web",
        "context": {"page": "dashboard", "selected_bank_id": 1},
    })
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["language"] == "fr"
    assert result["answer"] == "The historical volume is 37,200 transactions."
    assert result["sources"][0]["type"] == "transaction_statistics"
    assert '"transactions": 37200' in str(assistant_calls[1])

    follow_up = client.post("/api/assistant/chat", headers=headers, json={
        "message": "Et son taux d'approbation ?",
        "conversation_id": result["conversation_id"],
        "source": "web",
        "context": {"page": "copilot", "selected_bank_id": 1},
    })
    assert follow_up.status_code == 200, follow_up.text
    assert follow_up.json()["language"] == "fr"
    assert "37,200" in str(assistant_calls[2])

    history = client.get(
        f"/api/assistant/conversations/{result['conversation_id']}",
        headers=headers,
    )
    assert history.status_code == 200
    assert [message["role"] for message in history.json()["messages"]] == [
        "user", "assistant", "user", "assistant",
    ]


def test_assistant_can_rank_transaction_volumes_by_month(client, monkeypatch):
    bank_user = token(client, "bank1@example.org")
    provider_calls = []
    responses = iter([
        {
            "tool_calls": [{
                "id": "monthly-volume",
                "type": "function",
                "function": {
                    "name": "transaction_statistics",
                    "arguments": '{"group_by":"month"}',
                },
            }],
        },
        {"content": "October 2026 had the highest transaction volume."},
    ])

    def provider(messages):
        provider_calls.append(messages)
        return next(responses)

    monkeypatch.setattr("app.services.assistant._provider_response", provider)
    response = client.post("/api/assistant/chat", headers=auth(bank_user), json={
        "message": "Which month had the highest transaction volume?",
        "context": {"selected_bank_id": 1},
    })
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "October 2026 had the highest transaction volume."
    assert response.json()["sources"][0]["type"] == "transaction_statistics"
    monthly_result = json.loads(provider_calls[1][-1]["content"])
    assert monthly_result["groups"][0]["period"] == "2026-10"
    assert monthly_result["groups"][0]["transactions"] == 37200
    assert monthly_result["groups"][0]["measured_rows"] == 744


def test_assistant_rejects_unauthorized_context_before_calling_provider(client, monkeypatch):
    bank_user = token(client, "bank1@example.org")
    monkeypatch.setattr(
        "app.services.assistant._provider_response",
        lambda _: pytest.fail("The LLM must not be called for an unauthorized scope."),
    )
    response = client.post("/api/assistant/chat", headers=auth(bank_user), json={
        "message": "Show bank two statistics",
        "context": {"selected_bank_id": 2},
    })
    assert response.status_code == 403


def test_assistant_conversation_history_is_private_to_its_owner(client, monkeypatch):
    bank_user = token(client, "bank1@example.org")
    bank_two_user = token(client, "bank2@example.org")
    monkeypatch.setattr(
        "app.services.assistant._provider_response",
        lambda _: {"content": "No matching information is available."},
    )
    created = client.post("/api/assistant/chat", headers=auth(bank_user), json={
        "message": "Bonjour, quelles données sont disponibles ?",
    })
    assert created.status_code == 200, created.text
    conversation_id = created.json()["conversation_id"]
    denied = client.get(
        f"/api/assistant/conversations/{conversation_id}",
        headers=auth(bank_two_user),
    )
    assert denied.status_code == 404


def test_assistant_does_not_run_forecast_when_persisted_outputs_are_missing(client, monkeypatch):
    bank_user = token(client, "bank1@example.org")
    responses = iter([
        {
            "tool_calls": [{
                "id": "forecast-tool",
                "type": "function",
                "function": {
                    "name": "existing_forecasts",
                    "arguments": '{"horizon_hours":24}',
                },
            }],
        },
        {"content": "No persisted forecast is available for that period."},
    ])
    monkeypatch.setattr(
        "app.services.assistant._provider_response",
        lambda _: next(responses),
    )
    response = client.post("/api/assistant/chat", headers=auth(bank_user), json={
        "message": "What is tomorrow's forecast?",
        "context": {"selected_bank_id": 1},
    })
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "No persisted forecast is available for that period."
    assert response.json()["sources"][0]["type"] == "existing_forecasts"


@pytest.mark.parametrize(
    ("message", "language"),
    [
        ("Show the historical transaction volume.", "en"),
        ("Quel est le volume historique ?", "fr"),
        ("ما هو حجم المعاملات التاريخي؟", "ar"),
    ],
)
def test_assistant_reports_the_user_language(client, monkeypatch, message, language):
    bank_user = token(client, "bank1@example.org")
    monkeypatch.setattr(
        "app.services.assistant._provider_response",
        lambda _: {"content": "The requested information is unavailable."},
    )
    response = client.post("/api/assistant/chat", headers=auth(bank_user), json={"message": message})
    assert response.status_code == 200, response.text
    assert response.json()["language"] == language


def test_assistant_reports_missing_provider_configuration(client, monkeypatch):
    bank_user = token(client, "bank1@example.org")
    monkeypatch.setattr("app.services.assistant.settings.llm_model", "")
    response = client.post("/api/assistant/chat", headers=auth(bank_user), json={
        "message": "What is the historical volume?",
    })
    assert response.status_code == 503
    assert "LLM is not configured" in response.json()["detail"]


def test_assistant_keeps_event_actor_names_out_of_provider_and_saved_history(client, monkeypatch):
    bank_user = token(client, "bank1@example.org")
    bank_admin = token(client, "bankadmin@example.org")
    start = datetime.now(ZoneInfo("Africa/Algiers")).replace(second=0, microsecond=0) + timedelta(days=2)
    created = client.post("/api/events", headers=auth(bank_user), json=event_payload(
        start, start + timedelta(hours=1), title="Assistant actor privacy test",
    ))
    assert created.status_code == 201, created.text
    event_id = created.json()["id"]
    approved = client.post(f"/api/events/{event_id}/approve", headers=auth(bank_admin))
    assert approved.status_code == 200, approved.text

    calls = []
    responses = iter([
        {
            "tool_calls": [{
                "id": "actor-tool",
                "type": "function",
                "function": {
                    "name": "search_events",
                    "arguments": '{"search":"Assistant actor privacy test","include_history":true}',
                },
            }],
        },
        {"content": "Created by [[SATIM_ACTOR_1]] and validated by [[SATIM_ACTOR_2]]."},
    ])

    def provider(messages):
        calls.append(messages)
        return next(responses)

    monkeypatch.setattr("app.services.assistant._provider_response", provider)
    response = client.post("/api/assistant/chat", headers=auth(bank_user), json={
        "message": "Who created and validated the Assistant actor privacy test event?",
    })
    assert response.status_code == 200, response.text
    assert "Bank One User" in response.json()["answer"]
    assert "Bank One Admin" in response.json()["answer"]
    assert "Bank One User" not in str(calls)
    assert "Bank One Admin" not in str(calls)

    history = client.get(
        f"/api/assistant/conversations/{response.json()['conversation_id']}",
        headers=auth(bank_user),
    )
    saved_answer = history.json()["messages"][-1]["content"]
    assert "actor name" in saved_answer
    assert "Bank One User" not in saved_answer
    assert "Bank One Admin" not in saved_answer


def test_assistant_date_only_end_includes_the_full_algiers_day():
    from app.services.assistant import _timestamp

    end = _timestamp("2026-10-31", "end")
    assert end == datetime(2026, 10, 31, 23, 59, 59, 999999, tzinfo=ZoneInfo("Africa/Algiers"))
