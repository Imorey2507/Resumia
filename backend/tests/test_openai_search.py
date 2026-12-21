"""OpenAI SDK requests are exercised through MockTransport; no real keys/network."""

import asyncio
import json

import httpx
import pytest
from openai import AsyncOpenAI

from app.repositories.db import one
from app.tools import openai_search


def response_payload(
    sources=None, annotations=None, status="completed", include_call=True
):
    output = []
    if include_call:
        output.append(
            {
                "id": "ws_fixture",
                "type": "web_search_call",
                "status": "completed",
                "action": {
                    "type": "search",
                    "query": "Python internship",
                    "sources": sources or [],
                },
            }
        )
    output.append(
        {
            "id": "msg_fixture",
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [
                {
                    "type": "output_text",
                    "text": "Do not trust this uncited URL: https://invented.invalid/jobs/999",
                    "annotations": annotations or [],
                }
            ],
        }
    )
    return {
        "id": "resp_fixture",
        "object": "response",
        "created_at": 1,
        "status": status,
        "model": "fixture-model",
        "output": output,
        "parallel_tool_calls": False,
        "tool_choice": "required",
        "tools": [{"type": "web_search"}],
    }


@pytest.fixture
def sdk(monkeypatch):
    requests = []
    http_clients = []
    client_options = []
    monkeypatch.setattr(
        openai_search,
        "configuration",
        lambda: {"openai_api_key": "fixture-shared-key", "llm_model": "fixture-model"},
    )

    def install(payload=None, status=200, sequence=None):
        replies = list(sequence or [(status, payload or response_payload())])

        def respond(request):
            requests.append(request)
            selected = replies.pop(0) if len(replies) > 1 else replies[0]
            return httpx.Response(selected[0], json=selected[1], request=request)

        def client(**kwargs):
            client_options.append(kwargs)
            http_client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
            http_clients.append(http_client)
            return AsyncOpenAI(**kwargs, http_client=http_client)

        monkeypatch.setattr(openai_search, "AsyncOpenAI", client)
        return requests, http_clients, client_options

    return install


def test_shared_key_live_search_and_provider_sources_only(sdk):
    sources = [
        {
            "type": "url",
            "url": "https://careers.fixture.invalid/jobs/1?utm_source=test",
        },
        {"type": "url", "url": "https://careers.fixture.invalid/jobs/1"},
        {"type": "url", "url": "https://127.0.0.1/jobs/2"},
        {"type": "url", "url": "https://localhost/jobs/3"},
        {"type": "url", "url": "https://user:password@careers.fixture.invalid/jobs/4"},
    ]
    annotations = [
        {
            "type": "url_citation",
            "start_index": 0,
            "end_index": 10,
            "url": "https://careers.fixture.invalid/jobs/1",
            "title": "Fictional Python Intern",
        },
        {
            "type": "url_citation",
            "start_index": 11,
            "end_index": 20,
            "url": "https://careers.fixture.invalid/jobs/5",
            "title": "Fictional Research Intern",
        },
    ]
    requests, clients, options = sdk(response_payload(sources, annotations))
    results = asyncio.run(openai_search.search("Python internship careers"))
    assert len(results) == 2
    assert results[0]["title"] == "Fictional Python Intern"
    assert results[0]["provider"] == "openai_web_search"
    assert results[0]["snippet"] is None
    assert not any("invented" in row["url"] for row in results)
    body = json.loads(requests[0].content)
    assert requests[0].url.path == "/v1/responses"
    assert requests[0].headers["Authorization"] == "Bearer fixture-shared-key"
    assert body["model"] == "fixture-model"
    assert body["input"] == "Python internship careers"
    assert body["tools"] == [{"type": "web_search", "external_web_access": True}]
    assert body["tool_choice"] == "required" and body["max_tool_calls"] == 1
    assert (
        body["include"] == ["web_search_call.action.sources"] and body["store"] is False
    )
    assert "profile_revision_id" not in body and "facts" not in body
    assert options[0]["max_retries"] == 0 and clients[0].is_closed


def test_search_caps_results_at_twenty(sdk):
    sources = []
    for index in range(30):
        sources.append(
            {"type": "url", "url": "https://fixture.invalid/jobs/" + str(index)}
        )
    sdk(response_payload(sources))
    assert len(asyncio.run(openai_search.search("Internship careers"))) == 20


def test_real_tool_empty_sources_is_valid_not_hallucinated(sdk):
    sdk(response_payload())
    assert asyncio.run(openai_search.search("Internship careers")) == []


@pytest.mark.parametrize(
    "key,model", [("", "fixture-model"), ("fixture-key", ""), ("", "")]
)
def test_missing_shared_configuration_makes_no_calls(monkeypatch, key, model):
    monkeypatch.setattr(
        openai_search,
        "configuration",
        lambda: {"openai_api_key": key, "llm_model": model},
    )

    def unexpected(**kwargs):
        raise AssertionError("SDK should not be created")

    monkeypatch.setattr(openai_search, "AsyncOpenAI", unexpected)
    with pytest.raises(ValueError, match="SEARCH_NOT_CONFIGURED"):
        asyncio.run(openai_search.search("Internship careers"))


@pytest.mark.parametrize(
    "query",
    ["", "student@example.invalid internship", "intern 123-456-7890", "x" * 1501],
)
def test_private_or_invalid_query_not_sent(monkeypatch, query):
    def unexpected(**kwargs):
        raise AssertionError("Private query must not reach provider")

    monkeypatch.setattr(openai_search, "AsyncOpenAI", unexpected)
    with pytest.raises(ValueError):
        asyncio.run(openai_search.search(query))


@pytest.mark.parametrize(
    "status,expected,calls",
    [
        (400, "SEARCH_MODEL_UNSUPPORTED", 1),
        (401, "SEARCH_AUTH_FAILED", 1),
        (403, "SEARCH_AUTH_FAILED", 1),
        (404, "SEARCH_MODEL_UNSUPPORTED", 1),
        (422, "SEARCH_MODEL_UNSUPPORTED", 1),
        (429, "SEARCH_RATE_LIMITED", 2),
        (500, "SEARCH_PROVIDER_FAILED", 2),
    ],
)
def test_provider_errors_are_bounded_and_do_not_leak(sdk, status, expected, calls):
    requests, clients, _ = sdk(
        {
            "error": {
                "message": "fixture-provider-secret-do-not-expose",
                "type": "fixture_error",
                "code": "fixture_error",
            }
        },
        status,
    )
    with pytest.raises(ValueError, match=expected) as error:
        asyncio.run(openai_search.search("Internship careers"))
    assert len(requests) == calls
    assert "fixture-provider-secret" not in str(error.value)
    assert clients[0].is_closed


def test_no_tool_execution_is_not_search_success(sdk):
    requests, clients, _ = sdk(response_payload(include_call=False))
    with pytest.raises(ValueError, match="SEARCH_NOT_EXECUTED"):
        asyncio.run(openai_search.search("Internship careers"))
    assert len(requests) == 1 and clients[0].is_closed


def test_refusal_not_retried(sdk):
    payload = response_payload()
    payload["output"][-1]["content"] = [
        {"type": "refusal", "refusal": "Fixture refusal"}
    ]
    requests, _, _ = sdk(payload)
    with pytest.raises(ValueError, match="SEARCH_REFUSED"):
        asyncio.run(openai_search.search("Internship careers"))
    assert len(requests) == 1


def test_incomplete_retried_once_then_can_succeed(sdk):
    requests, _, _ = sdk(
        sequence=[
            (200, response_payload(status="incomplete")),
            (200, response_payload()),
        ]
    )
    assert asyncio.run(openai_search.search("Internship careers")) == []
    assert len(requests) == 2


def test_cancelled_during_provider_response_not_committed(sdk, monkeypatch):
    sdk(response_payload())
    checks = []

    def check():
        checks.append(True)
        if len(checks) > 1:
            raise ValueError("TASK_CANCELLED")

    monkeypatch.setattr(openai_search, "ensure_running", check)
    with pytest.raises(ValueError, match="TASK_CANCELLED"):
        asyncio.run(openai_search.search("Internship careers"))


# Reuse isolated data/auth fixtures; no accounts or keys are created in real data/.
from test_identity import identity
from test_acceptance import domain


def test_search_settings_endpoint_uses_saved_shared_credentials(
    identity, sdk, monkeypatch
):
    from app.services.identity import configuration

    admin, _ = identity
    admin.put(
        "/api/v1/settings",
        json={
            "llm_model": "user-selected-model",
            "openai_api_key": "fixture-user-shared-key",
        },
    )
    from app.tools import search_v2
    url = "https://fixture.invalid/jobs/1"
    payload = response_payload([{"type": "url", "url": url}])
    card = {"grade":"A","title":"Test Intern","organization":"Fixture","description":"Build Python tools.","reason":"Matches preferences."}
    output = '<BATCH>' + json.dumps({"exhausted":False,"searched_scope":"employers","next_scope":"platforms"}) + '</BATCH><JOB>' + json.dumps({"card":card,"urls":[url],"job_id":"1","location":"Davis"}) + '</JOB>'
    payload["output"][-1]["content"][0]["text"] = output
    requests, clients, _ = sdk(payload)
    monkeypatch.setattr(search_v2, "AsyncOpenAI", openai_search.AsyncOpenAI)
    monkeypatch.setattr(search_v2, "configuration", configuration)
    result = admin.post("/api/v1/settings/test-search")
    assert result.status_code == 200, result.text
    assert (
        result.json()["data"]["connected"]
        and result.json()["data"]["results_count"] == 1
    )
    assert requests[0].headers["Authorization"] == "Bearer fixture-user-shared-key"
    assert json.loads(requests[0].content)["model"] == "user-selected-model"
    assert "fixture-user-shared-key" not in result.text
    assert clients[0].is_closed


def test_legacy_brave_setting_ignored_and_removed_on_next_save(identity):
    from app.services.identity import auth_db, configuration

    admin, user = identity
    with auth_db() as db:
        db.execute(
            "INSERT INTO settings VALUES (?,?)",
            (
                user["id"],
                json.dumps(
                    {
                        "llm_model": "kept-model",
                        "openai_api_key": "kept-openai-key",
                        "brave_api_key": "obsolete-fixture-secret",
                    }
                ),
            ),
        )
    view = admin.get("/api/v1/settings").json()["data"]
    assert view["search_provider"] == "OpenAI Web Search" and view["search_configured"]
    assert "brave" not in json.dumps(view).lower()
    assert configuration(user["id"]) == {
        "llm_model": "kept-model",
        "openai_api_key": "kept-openai-key",
    }
    saved = admin.put("/api/v1/settings", json={"llm_model": "kept-model"})
    assert saved.status_code == 200
    with auth_db() as db:
        raw = json.loads(
            db.execute(
                "SELECT payload FROM settings WHERE user_id=?", (user["id"],)
            ).fetchone()[0]
        )
    assert raw == {"llm_model": "kept-model", "openai_api_key": "kept-openai-key"}


def test_actual_search_adapter_worker_keeps_budgets_and_resume_cache(
    domain, sdk, monkeypatch
):
    from app.main import enqueue
    from app.harness.worker import execute
    from app.harness.budget import active_task

    sources = [
        {"type": "url", "url": "https://careers.fixture.invalid/jobs/openai-fixture"}
    ]
    requests, _, _ = sdk(response_payload(sources))
    reads = []

    async def reader(url):
        reads.append(url)
        return {
            "raw_text": "Python required. Build tools.",
            "final_url": url,
            "completeness": "full",
            "open_status": "open",
            "limitations": [],
        }

    async def model(purpose, payload, schema):
        if schema.__name__ == "Analysis":
            return {
                "company": "OpenAI Fixture Co",
                "title": "Intern",
                "locations": [],
                "requirements": [],
                "responsibilities": ["Build tools."],
                "keywords": ["Python"],
            }
        return {
            "assessments": [
                {
                    "requirement_index": None,
                    "criterion_id": "role-fixture",
                    "status": "meets",
                    "fact_ids": [domain["fact"]],
                    "explanation": "Confirmed tools support role.",
                }
            ],
            "profile_fit": "direct",
            "preference_fit": "strong",
            "resume_reasons": [
                {
                    "text": "Confirmed tools",
                    "assessment_indices": [0],
                    "criterion_ids": [],
                }
            ],
            "preference_reasons": [],
            "gaps": [],
        }

    monkeypatch.setattr("app.tools.web_read.read_public", reader)
    monkeypatch.setattr("app.skills.job_analysis.handler.generate", model)
    monkeypatch.setattr("app.skills.job_matching.handler.generate", model)
    criteria = {
        "rules": [
            {
                "id": "role-fixture",
                "field": "role",
                "mode": "hard",
                "operator": "any_of",
                "value": ["Intern"],
                "weight": None,
            }
        ],
        "target_qualified": 1,
        "max_rounds": 1,
    }
    accepted = enqueue(
        "search",
        {"profile_revision_id": domain["profile"], "criteria": criteria},
        "openai-adapter-pipeline",
    )
    token = active_task.set(accepted["task_id"])
    try:
        first = asyncio.run(
            execute(one("SELECT * FROM task_runs WHERE id=?", (accepted["task_id"],)))
        )
        checkpoint = json.loads(
            one(
                "SELECT checkpoint_json FROM task_runs WHERE id=?",
                (accepted["task_id"],),
            )["checkpoint_json"]
        )
        assert checkpoint["budget"]["search_calls"] == 1
        assert checkpoint["budget"]["model_calls"] == 1
        assert any(item["skill"] == "job_search" for item in checkpoint["skills"])
        assert first["summary"]["qualified"] == 1
        cached = next(iter(checkpoint["queries"].values()))
        assert cached[0]["provider"] == "openai_web_search"
        second = asyncio.run(
            execute(one("SELECT * FROM task_runs WHERE id=?", (accepted["task_id"],)))
        )
        assert second["summary"]["qualified"] == 1
        assert len(requests) == 1 and len(reads) == 1
    finally:
        active_task.reset(token)


def mixed_tool_payload(status="searching"):
    complete_url = "https://careers.fixture.invalid/jobs/completed"
    unfinished_url = "https://careers.fixture.invalid/jobs/unfinished"
    payload = response_payload(
        sources=[{"type": "url", "url": complete_url}],
        annotations=[
            {
                "type": "url_citation",
                "url": complete_url,
                "title": "Verified Intern",
                "start_index": 0,
                "end_index": 10,
            },
            {
                "type": "url_citation",
                "url": unfinished_url,
                "title": "Unfinished Intern",
                "start_index": 11,
                "end_index": 20,
            },
            {
                "type": "url_citation",
                "url": "https://careers.fixture.invalid/jobs/unattributed",
                "title": "Unattributed",
                "start_index": 21,
                "end_index": 30,
            },
        ],
    )
    payload["output"].insert(
        1,
        {
            "id": "ws_followup",
            "type": "web_search_call",
            "status": status,
            "action": {
                "type": "search",
                "query": "Follow-up",
                "sources": [{"type": "url", "url": unfinished_url}],
            },
        },
    )
    return payload


@pytest.mark.parametrize("status", ["searching", "in_progress", "incomplete", "failed"])
def test_completed_search_survives_unfinished_followup_without_unsafe_citations(
    sdk, status
):
    requests, _, _ = sdk(mixed_tool_payload(status))
    results = asyncio.run(openai_search.search("Internship careers"))
    assert [row["url"] for row in results] == [
        "https://careers.fixture.invalid/jobs/completed"
    ]
    assert results[0]["title"] == "Verified Intern"
    assert len(requests) == 1


def test_only_unfinished_tools_are_still_failure_not_discovery(sdk):
    payload = mixed_tool_payload()
    payload["output"][0]["status"] = "searching"
    requests, _, _ = sdk(payload)
    with pytest.raises(ValueError, match="没有已完成"):
        asyncio.run(openai_search.search("Internship careers"))
    assert len(requests) == 2


def test_multiple_completed_calls_still_enforce_requested_limit(sdk):
    sdk(mixed_tool_payload("completed"))
    with pytest.raises(ValueError, match="SEARCH_TOOL_LIMIT"):
        asyncio.run(openai_search.search("Internship careers"))


def test_mixed_response_persists_statuses_and_accounts_for_extra_attempt(domain, sdk):
    from app.main import enqueue
    from app.harness.budget import active_task

    task = enqueue(
        "search",
        {"profile_revision_id": domain["profile"], "criteria": {"rules": []}},
        "mixed-search-status",
    )
    sdk(mixed_tool_payload())
    token = active_task.set(task["task_id"])
    try:
        results = asyncio.run(openai_search.search("Internship careers"))
    finally:
        active_task.reset(token)
    checkpoint = json.loads(
        one("SELECT checkpoint_json FROM task_runs WHERE id=?", (task["task_id"],))[
            "checkpoint_json"
        ]
    )
    assert len(results) == 1
    assert checkpoint["budget"]["search_calls"] == 2
    assert checkpoint["budget"]["model_calls"] == 1
    diagnostic = checkpoint["search_diagnostics"][0]
    assert [call["status"] for call in diagnostic["calls"]] == [
        "completed",
        "searching",
    ]
    assert diagnostic["response_status"] == "completed"
    assert "fixture-shared-key" not in json.dumps(diagnostic)
