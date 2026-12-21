import pytest
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture
def identity(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with TestClient(app) as admin:
        response = admin.post(
            "/api/v1/auth/setup",
            json={
                "username": "admin",
                "display_name": "Administrator",
                "password": "test-password-12345",
                "role": "admin",
            },
        )
        assert response.status_code == 201, response.text
        result = response.json()["data"]
        admin.headers["X-CSRF-Token"] = result["csrf_token"]
        yield admin, result["user"]


def test_setup_login_csrf_logout(identity):
    admin, user = identity
    assert (
        admin.post(
            "/api/v1/auth/setup",
            json={
                "username": "other",
                "display_name": "Other",
                "password": "test-password-12345",
            },
        ).status_code
        == 409
    )
    with TestClient(app) as visitor:
        assert visitor.get("/api/v1/profile").status_code == 401
        result = visitor.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "test-password-12345"},
        )
        assert result.status_code == 200
        assert "httponly" in result.headers["set-cookie"].lower()
        assert visitor.post("/api/v1/auth/logout").status_code == 403
        visitor.headers["X-CSRF-Token"] = result.json()["data"]["csrf_token"]
        assert visitor.post("/api/v1/auth/logout").status_code == 200
        assert visitor.get("/api/v1/profile").status_code == 401


def test_isolation_and_roles(identity):
    admin, _ = identity
    created = admin.post(
        "/api/v1/users",
        json={
            "username": "member",
            "display_name": "Member",
            "password": "member-password-12345",
            "role": "user",
        },
    )
    assert created.status_code == 201, created.text
    saved = admin.post(
        "/api/v1/profile/revisions",
        json={"base_revision_id": None, "basic": {}, "knowledge": {}},
    ).json()["data"]
    with TestClient(app) as member:
        login = member.post(
            "/api/v1/auth/login",
            json={"username": "member", "password": "member-password-12345"},
        ).json()["data"]
        member.headers["X-CSRF-Token"] = login["csrf_token"]
        assert member.get("/api/v1/users").status_code == 403
        assert member.get("/api/v1/profile").json()["data"]["revision_id"] is None
        assert (
            member.get("/api/v1/profile/revisions/" + saved["revision_id"]).status_code
            == 404
        )
        assert member.get("/api/v1/tasks/not-an-admin-task").status_code == 404
        disabled = admin.patch(
            "/api/v1/users/" + created.json()["data"]["id"], json={"enabled": False}
        )
        assert disabled.status_code == 200
        assert member.get("/api/v1/profile").status_code == 401


def test_last_admin_and_password_revocation(identity):
    admin, user = identity
    assert (
        admin.patch("/api/v1/users/" + user["id"], json={"enabled": False}).status_code
        == 409
    )
    assert (
        admin.post(
            "/api/v1/auth/password",
            json={"current_password": "wrong", "new_password": "new-password-12345"},
        ).status_code
        == 401
    )
    assert (
        admin.post(
            "/api/v1/auth/password",
            json={
                "current_password": "test-password-12345",
                "new_password": "new-password-12345",
            },
        ).status_code
        == 200
    )
    assert admin.get("/api/v1/profile").status_code == 401


def test_settings_never_return_secrets(identity):
    admin, _ = identity
    response = admin.put(
        "/api/v1/settings",
        json={
            "llm_model": "fixture-model",
            "openai_api_key": "fixture-secret-openai",
        },
    )
    assert response.status_code == 200
    assert "fixture-secret" not in response.text
    config = admin.get("/api/v1/settings")
    assert config.json()["data"]["openai_configured"]
    assert config.json()["data"]["search_configured"]
    assert config.json()["data"]["search_provider"] == "OpenAI Web Search"
    assert config.json()["data"]["search_model"] == "fixture-model"
    assert admin.get("/api/v1/health").json()["data"]["capabilities"]["search"]
    assert "fixture-secret" not in config.text
    clear = admin.put(
        "/api/v1/settings",
        json={"llm_model": "fixture-model", "clear_openai_key": True},
    )
    assert not clear.json()["data"]["openai_configured"]
    assert not clear.json()["data"]["search_configured"]
    assert not admin.get("/api/v1/health").json()["data"]["capabilities"]["search"]


def test_login_rate_limit(identity):
    with TestClient(app) as visitor:
        for _ in range(10):
            response = visitor.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "wrong-password-12345"},
            )
            assert response.status_code == 401
        assert (
            visitor.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "wrong-password-12345"},
            ).status_code
            == 429
        )
