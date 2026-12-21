"""Verify the real V2 adapter with SDK MockTransport, never real credentials."""

import asyncio
import json

import httpx
import pytest
from app.tools import search_v2
from app.tools.search_v2 import parse_response
from openai import AsyncOpenAI


class Response:
    def __init__(self, payload):
        self.payload = payload

    def model_dump(self):
        return self.payload


def response(items=None, scope="employer sites"):
    url = "https://job-boards.greenhouse.io/figma/jobs/123?gh_src=a"
    card = {
        "grade": "A",
        "title": "Software Test Intern",
        "organization": "Example Instruments",
        "description": "Python automation in Davis.",
        "reason": "Matches the chosen location preference.",
    }
    jobs = (
        items
        if items is not None
        else [{"card": card, "urls": [url], "job_id": "123", "location": "Davis"}]
    )
    text = (
        "<BATCH>"
        + json.dumps(
            {
                "exhausted": False,
                "searched_scope": scope,
                "next_scope": "other employers",
            }
        )
        + "</BATCH>"
    )
    for job in jobs:
        text += "<JOB>" + json.dumps(job) + "</JOB>"
    return {
        "id": "resp_fixture",
        "object": "response",
        "created_at": 1,
        "status": "completed",
        "model": "fixture",
        "output": [
            {
                "id": "web1",
                "type": "web_search_call",
                "status": "completed",
                "action": {
                    "type": "search",
                    "sources": [
                        {"type": "url", "url": url},
                        {"type": "url", "url": "https://example.org/careers"},
                    ],
                },
            },
            {
                "id": "web2",
                "type": "web_search_call",
                "status": "completed",
                "action": {"type": "open_page", "url": url},
            },
            {
                "id": "msg1",
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            },
        ],
    }


@pytest.mark.parametrize("language", ["zh", "en"])
def test_real_sdk_single_request_multiple_tools_no_source_to_job_conversion(
    monkeypatch, language,
):
    requests = []
    options = []

    def transport(request):
        requests.append(request)
        return httpx.Response(200, json=response(), request=request)

    def client(**kwargs):
        options.append(kwargs)
        return AsyncOpenAI(
            **kwargs,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)),
        )

    monkeypatch.setattr(search_v2, "AsyncOpenAI", client)
    monkeypatch.setattr(
        search_v2,
        "configuration",
        lambda: {"openai_api_key": "fixture-key", "llm_model": "user-chosen-model"},
    )
    result = asyncio.run(
        search_v2.search_batch({"remaining": 4, "preferences": {"rules": []}, "ui_language": language})
    )
    assert len(requests) == 1 and options[0]["max_retries"] == 0
    request = json.loads(requests[0].content)
    assert request["model"] == "user-chosen-model" and "max_tool_calls" not in request
    assert request["tools"][0]["type"] == "web_search"
    expected = "English" if language == "en" else "Chinese"
    assert "one " + expected + " paragraph" in request["instructions"]
    assert len(result["items"]) == 1  # career listing source never becomes a job
    assert set(result["items"][0]["card"]) == {
        "grade",
        "title",
        "organization",
        "description",
        "reason",
    }


def test_bad_item_is_skipped_and_unassociated_url_is_not_used():
    payload = response()
    text = payload["output"][-1]["content"][0]["text"]
    text += '<JOB>{"card":{"grade":"A","title":"broken"},"urls":["https://example.org/careers"]}</JOB>'
    card = {
        "grade": "B",
        "title": "Invented",
        "organization": "Unknown",
        "description": "No actual source",
        "reason": "No source",
    }
    text += (
        "<JOB>"
        + json.dumps({"card": card, "urls": ["https://invented.example.org/job/99"]})
        + "</JOB>"
    )
    payload["output"][-1]["content"][0]["text"] = text
    result = parse_response(Response(payload))
    assert len(result["items"]) == 1
    assert "invented" not in json.dumps(result)


@pytest.mark.parametrize(
    "broken", ["no_tool", "unfinished", "refusal", "malformed", "all_invalid"]
)
def test_faults_never_look_like_exhaustion(broken):
    payload = response()
    if broken == "no_tool":
        payload["output"] = payload["output"][-1:]
    elif broken == "unfinished":
        payload["output"][0]["status"] = "in_progress"
        payload["output"][1]["status"] = "in_progress"
    elif broken == "refusal":
        payload["output"][-1]["content"] = [{"type": "refusal", "refusal": "No"}]
    elif broken == "malformed":
        payload["output"][-1]["content"][0]["text"] = "not a batch"
    else:
        payload = response([{"card": {"grade": "Z"}, "urls": []}])
    with pytest.raises(ValueError):
        parse_response(Response(payload))


def test_inline_citation_is_bound_to_its_job_block():
    payload = response()
    url = "https://job-boards.greenhouse.io/figma/jobs/123?gh_src=a"
    card = {
        "grade": "A",
        "title": "Test",
        "organization": "Fixture",
        "description": "Python tools",
        "reason": "Matched",
    }
    header = (
        "<BATCH>"
        + json.dumps(
            {"exhausted": False, "searched_scope": "scope", "next_scope": "next"}
        )
        + "</BATCH>"
    )
    job = "<JOB>" + json.dumps({"card": card, "urls": []}) + " citation </JOB>"
    content = payload["output"][-1]["content"][0]
    content["text"] = header + job
    content["annotations"] = [
        {
            "type": "url_citation",
            "url": url,
            "title": "Job detail",
            "start_index": len(header) + job.index("citation"),
            "end_index": len(header) + job.index("citation") + 8,
        }
    ]
    assert len(parse_response(Response(payload))["items"]) == 1
    content["annotations"][0]["start_index"] = 0
    with pytest.raises(ValueError):
        parse_response(Response(payload))


def test_transport_error_never_implicitly_retries(monkeypatch):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(
            429,
            json={
                "error": {
                    "message": "fixture quota",
                    "type": "insufficient_quota",
                    "code": "insufficient_quota",
                }
            },
            request=request,
        )

    def client(**kwargs):
        return AsyncOpenAI(
            **kwargs,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)),
        )

    monkeypatch.setattr(search_v2, "AsyncOpenAI", client)
    monkeypatch.setattr(
        search_v2,
        "configuration",
        lambda: {"openai_api_key": "fixture-key", "llm_model": "fixture"},
    )
    with pytest.raises(ValueError):
        asyncio.run(search_v2.search_batch({"remaining": 1}))
    assert len(calls) == 1


@pytest.mark.parametrize("failure", [False, True])
def test_real_sdk_structured_v2_model_is_one_request_without_web_or_retry(
    monkeypatch, failure
):
    from app.schemas.v2 import ResumeQuestions
    from app.tools import llm

    calls = []
    options = []

    def transport(request):
        calls.append(request)
        if failure:
            return httpx.Response(
                429,
                json={
                    "error": {
                        "message": "quota fixture",
                        "type": "insufficient_quota",
                        "code": "insufficient_quota",
                    }
                },
                request=request,
            )
        payload = response([])
        payload["output"] = [
            {
                "id": "msg_fixture",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": json.dumps({"questions": ["你亲自做了什么？"]}),
                        "annotations": [],
                    }
                ],
            }
        ]
        return httpx.Response(200, json=payload, request=request)

    def client(**kwargs):
        options.append(kwargs)
        return AsyncOpenAI(
            **kwargs,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)),
        )

    monkeypatch.setattr(llm, "AsyncOpenAI", client)
    monkeypatch.setattr(
        "app.services.identity.configuration",
        lambda: {"openai_api_key": "fixture-key", "llm_model": "user-chosen-model"},
    )
    if failure:
        with pytest.raises(ValueError):
            asyncio.run(
                llm.generate_once("Ask questions", {"job": {}}, ResumeQuestions)
            )
    else:
        result = asyncio.run(
            llm.generate_once("Ask questions", {"job": {}}, ResumeQuestions)
        )
        assert len(result["questions"]) == 1
    assert len(calls) == 1 and options[0]["max_retries"] == 0
    request = json.loads(calls[0].content)
    assert "tools" not in request and request["store"] is False
    assert request["model"] == "user-chosen-model"


def test_one_failed_source_does_not_hide_valid_jobs_from_completed_tools():
    payload = response()
    payload["output"][0]["status"] = "failed"
    result = parse_response(Response(payload))
    assert len(result["items"]) == 1
    assert result["items"][0]["card"]["title"] == "Software Test Intern"
