import json
from datetime import datetime
from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy import func, update
from sqlalchemy.orm import Session
import pytest

from app.database import get_session
from app.main import create_app
from app.models import HelpRequest, RequestStatus


def test_submit_and_retrieve_request(api_client, request_payload):
    response = api_client.post("/api/requests", json=request_payload)

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    request = response.json()
    assert request["student_name"] == request_payload["student_name"]
    assert request["status"] == "pending"
    assert request["created_at"] is not None
    assert request["assigned_ta"] is None
    assert api_client.get(response.headers["location"]).json() == request


@pytest.mark.parametrize("description", [" \t ", "bad\x00text", "bad\ud800text"])
def test_invalid_submission_returns_safe_validation_errors(
    api_client, request_payload, description
):
    request_payload["description"] = description
    # Escaped JSON also covers Unicode that an HTTP client cannot encode directly.
    response = api_client.post(
        "/api/requests", content=json.dumps(request_payload),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["detail"][0]["loc"] == ["body", "description"]
    assert "input" not in response.json()["detail"][0]


def test_submission_rejects_server_controlled_fields(api_client, request_payload):
    request_payload["status"] = "resolved"
    assert api_client.post("/api/requests", json=request_payload).status_code == 422


@pytest.mark.parametrize("suffix", ["", "/position", "/tracking"])
def test_missing_request_returns_not_found(api_client, suffix):
    response = api_client.get(f"/api/requests/999999{suffix}")
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": "Help request not found"}


@pytest.mark.parametrize("request_id", [0, 2**31, 10**100])
@pytest.mark.parametrize("action", [None, "position", "tracking", "claim", "start", "resolve"])
def test_request_id_must_fit_the_database_key_range(api_client, request_id, action):
    path = f"/api/requests/{request_id}"
    if action in ("claim", "start", "resolve"):
        response = api_client.post(f"{path}/{action}", json={"ta_name": "Alex Example"})
    else:
        response = api_client.get(f"{path}/{action}" if action else path)
    assert response.status_code == 422


def test_failed_commit_does_not_return_success_or_expose_driver_details(settings, request_payload):
    application = create_app(settings)
    session = Mock(spec=Session)
    session.commit.side_effect = OperationalError("private SQL", {}, Exception("private-password"))
    application.dependency_overrides[get_session] = lambda: session

    with TestClient(application) as client:
        response = client.post("/api/requests", json=request_payload)

    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert "private" not in response.text


@pytest.fixture
def queue_records(api_client, request_payload, migrated_postgres_connection):
    first = api_client.post("/api/requests", json=request_payload).json()
    second = api_client.post(
        "/api/requests", json={**request_payload, "assignment": "Lab 4", "issue_category": "environment"}
    ).json()
    resolved = api_client.post(
        "/api/requests", json={**request_payload, "issue_category": "syntax"}
    ).json()
    migrated_postgres_connection.execute(
        update(HelpRequest).where(HelpRequest.id == resolved["id"]).values(
            status=RequestStatus.RESOLVED, resolved_at=func.now()
        )
    )
    return first, second, resolved


def test_queue_lists_active_requests_with_page_totals(api_client, queue_records):
    response = api_client.get("/api/requests", params={"limit": 1, "offset": 1})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    page = response.json()
    assert page["total"] == 2
    assert page["limit"] == 1 and page["offset"] == 1
    assert [item["id"] for item in page["items"]] == [queue_records[1]["id"]]


def test_queue_pages_keep_full_request_details_and_do_not_repeat_rows(api_client, request_payload):
    records = [api_client.post("/api/requests", json={
        **request_payload, "description": f"Fictional code trace {number}: " + "x" * 900,
    }).json() for number in range(13)]
    returned = []
    for offset in (0, 5, 10):
        response = api_client.get("/api/requests", params={"limit": 5, "offset": offset})
        assert response.status_code == 200
        assert response.json()["total"] == 13
        returned.extend(response.json()["items"])
    assert returned == records
    assert len({record["id"] for record in returned}) == 13


def test_queue_filters_combine_and_trim_assignment(api_client, queue_records):
    response = api_client.get(
        "/api/requests", params={"assignment": " Lab 3 ", "issue_category": "debugging", "status": "pending"}
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == queue_records[0]["id"]


def test_resolved_requests_remain_available_in_history(api_client, queue_records):
    response = api_client.get("/api/requests", params={"status": "resolved"})
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == queue_records[2]["id"]


def test_empty_queue_returns_an_empty_page(api_client):
    response = api_client.get("/api/requests")
    assert response.json() == {"items": [], "total": 0, "limit": 100, "offset": 0}


def test_queue_beyond_the_last_page_preserves_the_total(api_client, queue_records):
    response = api_client.get("/api/requests", params={"offset": 50})
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 2, "limit": 100, "offset": 50}


@pytest.mark.parametrize(
    "filters",
    [{"assignment": "No matching assignment"}, {"issue_category": "conceptual"}, {"status": "in_progress"}],
)
def test_filters_without_matches_return_an_empty_page(api_client, queue_records, filters):
    response = api_client.get("/api/requests", params=filters)
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


@pytest.mark.parametrize(
    "query",
    [
        {"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**63},
        {"status": "unknown"}, {"issue_category": "unknown"},
        {"assignment": "   "}, {"unexpected": "value"},
    ],
)
def test_invalid_queue_filters_are_rejected(api_client, query):
    assert api_client.get("/api/requests", params=query).status_code == 422


def test_position_counts_pending_requests_across_pages(api_client, queue_records):
    for position, request in enumerate(queue_records[:2], start=1):
        response = api_client.get(f'/api/requests/{request["id"]}/position')
        assert response.json() == {"request_id": request["id"], "position": position}
    resolved = queue_records[2]
    assert api_client.get(f'/api/requests/{resolved["id"]}/position').json()["position"] is None


def test_tracking_returns_request_details_and_position_through_the_workflow(api_client, request_payload):
    assert api_client.post("/api/requests", json=request_payload).status_code == 201
    record = api_client.post("/api/requests", json=request_payload).json()
    path = f'/api/requests/{record["id"]}'
    response = api_client.get(f"{path}/tracking")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"request": record, "position": 2}
    for action in ("claim", "start", "resolve"):
        result = api_client.post(f"{path}/{action}", json={"ta_name": "Alex Example"})
        assert result.status_code == 200
        assert api_client.get(f"{path}/tracking").json() == {
            "request": result.json(), "position": 2 if action == "claim" else None,
        }


def test_claim_assigns_a_ta_without_starting_work(api_client, request_payload):
    request = api_client.post("/api/requests", json=request_payload).json()
    response = api_client.post(f'/api/requests/{request["id"]}/claim', json={"ta_name": " Alex Example "})

    assert response.status_code == 200
    assert response.json()["assigned_ta"] == "Alex Example"
    assert response.json()["claimed_at"] is not None
    assert response.json()["started_at"] is None
    assert response.json()["status"] == "pending"
    assert api_client.get(f'/api/requests/{request["id"]}/position').json()["position"] == 1


def test_duplicate_claims_do_not_change_the_owner_or_timestamp(api_client, request_payload):
    request = api_client.post("/api/requests", json=request_payload).json()
    path = f'/api/requests/{request["id"]}'
    claimed = api_client.post(f"{path}/claim", json={"ta_name": "Alex Example"}).json()

    for ta_name in ("Alex Example", "Jordan Example"):
        assert api_client.post(f"{path}/claim", json={"ta_name": ta_name}).status_code == 409
    assert api_client.get(path).json() == claimed


def test_missing_or_resolved_requests_cannot_be_claimed(api_client, queue_records):
    assert api_client.post("/api/requests/999999/claim", json={"ta_name": "Alex Example"}).status_code == 404
    resolved = queue_records[2]
    assert api_client.post(f'/api/requests/{resolved["id"]}/claim', json={"ta_name": "Alex Example"}).status_code == 409


@pytest.mark.parametrize("ta_name", [" ", "bad\x00name", "bad\ud800name", "a" * 101])
def test_invalid_ta_names_are_rejected(api_client, request_payload, ta_name):
    request = api_client.post("/api/requests", json=request_payload).json()
    response = api_client.post(
        f'/api/requests/{request["id"]}/claim', content=json.dumps({"ta_name": ta_name}),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422


def test_complete_request_workflow_updates_positions_and_history(api_client, request_payload):
    first = api_client.post("/api/requests", json=request_payload).json()
    second = api_client.post("/api/requests", json=request_payload).json()
    path = f'/api/requests/{first["id"]}'
    actor = {"ta_name": "Alex Example"}
    assert api_client.post(f"{path}/claim", json=actor).status_code == 200

    started = api_client.post(f"{path}/start", json=actor)
    assert started.status_code == 200
    assert started.json()["status"] == "in_progress"
    assert api_client.get(f"{path}/position").json()["position"] is None
    assert api_client.get(f'/api/requests/{second["id"]}/position').json()["position"] == 1
    assert api_client.get("/api/requests", params={"status": "in_progress"}).json()["total"] == 1

    resolved = api_client.post(f"{path}/resolve", json=actor)
    assert resolved.status_code == 200
    record = resolved.json()
    assert record["status"] == "resolved"
    times = [datetime.fromisoformat(record[key]) for key in (
        "created_at", "claimed_at", "started_at", "resolved_at"
    )]
    assert times == sorted(times)
    assert api_client.get(path).json() == record
    assert api_client.get("/api/requests").json()["items"][0]["id"] == second["id"]
    assert api_client.get("/api/requests", params={"status": "resolved"}).json()["items"][0]["id"] == first["id"]


@pytest.mark.parametrize("action", ["start", "resolve"])
def test_unclaimed_requests_cannot_be_started_or_resolved(api_client, request_payload, action):
    request = api_client.post("/api/requests", json=request_payload).json()
    path = f'/api/requests/{request["id"]}'
    assert api_client.post(f"{path}/{action}", json={"ta_name": "Alex Example"}).status_code == 409
    assert api_client.get(path).json() == request


def test_actions_enforce_owner_and_prevent_repeated_transitions(api_client, request_payload):
    request = api_client.post("/api/requests", json=request_payload).json()
    path = f'/api/requests/{request["id"]}'
    owner, other = {"ta_name": "Alex Example"}, {"ta_name": "Jordan Example"}
    api_client.post(f"{path}/claim", json=owner)
    assert api_client.post(f"{path}/resolve", json=owner).status_code == 409
    assert api_client.post(f"{path}/start", json=other).status_code == 409
    started = api_client.post(f"{path}/start", json=owner).json()
    assert api_client.post(f"{path}/claim", json=other).status_code == 409
    assert api_client.post(f"{path}/start", json=owner).status_code == 409
    assert api_client.post(f"{path}/resolve", json=other).status_code == 409
    assert api_client.get(path).json() == started
    resolved = api_client.post(f"{path}/resolve", json=owner).json()
    assert api_client.post(f"{path}/resolve", json=owner).status_code == 409
    assert api_client.get(path).json() == resolved


@pytest.mark.parametrize("action", ["start", "resolve"])
def test_actions_on_missing_requests_return_not_found(api_client, action):
    assert api_client.post(f"/api/requests/999999/{action}", json={"ta_name": "Alex Example"}).status_code == 404
