import json
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.repositories.db import *
from app.services.jobs import decide, canonical
from app.schemas.domain import Analysis, Matching


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/setup",
            json={
                "username": "admin",
                "display_name": "Test Admin",
                "password": "test-only-password-123",
                "role": "admin",
            },
        )
        assert response.status_code == 201, response.text
        client.headers["X-CSRF-Token"] = response.json()["data"]["csrf_token"]
        yield client


def save(client):
    return client.post(
        "/api/v1/profile/revisions",
        json={
            "base_revision_id": None,
            "basic": {"contact": [], "education": [], "application_facts": []},
            "knowledge": {"experiences": [], "skills": [], "awards": []},
            "writing_style_md": "",
        },
    )


def test_empty_and_immutable_profile(client):
    assert client.get("/api/v1/profile").json()["data"]["revision_id"] is None
    first = save(client)
    assert first.status_code == 201
    first = first.json()["data"]
    old = client.get("/api/v1/profile/revisions/" + first["revision_id"]).json()["data"]
    assert save(client).status_code == 409
    assert (
        old
        == client.get("/api/v1/profile/revisions/" + first["revision_id"]).json()[
            "data"
        ]
    )


def test_idempotency_and_restart(client):
    body = {"text": "Test resume import"}
    headers = {"Idempotency-Key": "stable"}
    first = client.post("/api/v2/profile/imports", json=body, headers=headers)
    second = client.post("/api/v2/profile/imports", json=body, headers=headers)
    assert first.status_code == 202
    assert first.json()["data"]["task_id"] == second.json()["data"]["task_id"]
    body["text"] = "Changed"
    assert (
        client.post("/api/v2/profile/imports", json=body, headers=headers).status_code
        == 409
    )
    identity = client.get("/api/v1/auth/me").json()["data"]["user"]["id"]
    with account_scope(identity):
        with connect() as db:
            db.execute("UPDATE task_runs SET status='running'")
        init()
        assert one("SELECT status FROM task_runs")["status"] == "interrupted"


def test_hard_gates():
    analysis = {
        "requirements": [{"strength": "required"}],
        "responsibilities": ["Build tools"],
    }
    matching = {
        "assessments": [
            {
                "requirement_index": 0,
                "criterion_id": None,
                "status": "unknown",
                "fact_ids": [],
                "explanation": "unknown",
            }
        ],
        "profile_fit": "direct",
        "preference_fit": "strong",
    }
    criteria = {"rules": []}
    assert decide(analysis, matching, criteria, True, True, {}) == ("pending", None)
    matching["assessments"][0].update(status="conflict")
    assert decide(analysis, matching, criteria, True, True, {}) == ("excluded", None)
    matching["assessments"][0].update(status="meets", fact_ids=["fact"])
    assert decide(analysis, matching, criteria, True, True, {"fact": {}}) == (
        "qualified",
        "P1",
    )
    matching["preference_fit"] = "weak"
    assert decide(analysis, matching, criteria, True, True, {"fact": {}}) == (
        "qualified",
        "P3",
    )
    assert decide(analysis, matching, criteria, True, None, {"fact": {}}) == (
        "pending",
        None,
    )


def test_url_identity():
    assert (
        canonical("https://x.com/Job?jobId=1&utm_source=x#here")
        == "https://x.com/Job?jobId=1"
    )
    assert canonical("https://x.com/Job?jobId=2") != "https://x.com/Job?jobId=1"


def test_cross_origin_write_blocked(client):
    response = client.post(
        "/api/v1/profile/revisions",
        json={},
        headers={"Origin": "https://attacker.example"},
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/job",
        "https://localhost/job",
        "https://example.com/submit",
        "http://example.com/job",
        "https://u:p@example.com/job",
    ],
)
def test_readonly_rejects_private_or_actions(url):
    import asyncio
    from app.tools.web_read import read_public

    with pytest.raises(ValueError):
        asyncio.run(read_public(url))
