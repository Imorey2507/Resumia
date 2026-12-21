import asyncio
import socket
import httpx
import pytest
from app.tools.web_read import fetch_public, greenhouse_questions


@pytest.fixture
def mock_http(monkeypatch):
    requests = []
    original = httpx.AsyncClient

    def install(handler):
        def wrapped(request):
            requests.append(request)
            return handler(request)

        transport = httpx.MockTransport(wrapped)
        monkeypatch.setattr(
            "app.tools.web_read.httpx.AsyncClient",
            lambda **kwargs: original(transport=transport, **kwargs),
        )
        monkeypatch.setattr(
            "app.tools.web_read.socket.getaddrinfo",
            lambda *args, **kwargs: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))
            ],
        )
        return requests

    return install


def test_A10_static_reader_never_executes_writes(mock_http):
    html = """<main><label>Why apply?</label><input value="unchanged"><script>fetch('/submit',{method:'POST'});navigator.sendBeacon('/track','x');new WebSocket('wss://bad.example');window.open('/apply');</script><form method="POST" action="/submit"><button>Submit</button></form></main>"""
    requests = mock_http(lambda request: httpx.Response(200, text=html))
    result = asyncio.run(fetch_public("https://example.invalid/jobs/123"))
    assert result["completeness"] == "partial"
    assert len(requests) == 1 and requests[0].method == "GET"
    assert "sendBeacon" not in result["raw_text"]


def test_redirect_private_blocked_before_connection(mock_http, monkeypatch):
    requests = mock_http(
        lambda request: httpx.Response(
            302, headers={"Location": "https://private.invalid/jobs/123"}
        )
    )

    def resolve(host, *args, **kwargs):
        ip = "127.0.0.1" if host == "private.invalid" else "1.1.1.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

    monkeypatch.setattr("app.tools.web_read.socket.getaddrinfo", resolve)
    with pytest.raises(ValueError):
        asyncio.run(fetch_public("https://example.invalid/jobs/123"))
    assert len(requests) == 1


def test_large_response_refused(mock_http):
    mock_http(lambda request: httpx.Response(200, content=b"x" * (5 * 1024 * 1024 + 1)))
    with pytest.raises(ValueError):
        asyncio.run(fetch_public("https://example.invalid/jobs/123"))


def test_greenhouse_alternatives_hidden_choices_and_declarations(mock_http):
    payload = {
        "questions": [
            {
                "label": "Email",
                "required": True,
                "fields": [{"name": "email", "type": "input_text"}],
            },
            {
                "label": "Choose skills",
                "required": True,
                "fields": [
                    {
                        "name": "skills",
                        "type": "multi_value_multi_select",
                        "values": [
                            {"label": "Python"},
                            {"label": "Other", "free_form": True},
                        ],
                    }
                ],
            },
            {
                "label": "Cover letter",
                "required": False,
                "fields": [
                    {"name": "file", "type": "input_file"},
                    {"name": "text", "type": "textarea"},
                ],
            },
            {
                "label": "I agree to terms",
                "required": True,
                "fields": [
                    {
                        "name": "agree",
                        "type": "multi_value_single_select",
                        "values": [{"label": "Agree"}],
                    }
                ],
            },
            {"label": "Token", "fields": [{"name": "token", "type": "hidden"}]},
        ]
    }
    requests = mock_http(lambda request: httpx.Response(200, json=payload))
    result = asyncio.run(
        greenhouse_questions("https://boards.greenhouse.io/fictional/jobs/123")
    )
    assert len(result["questions"]) == 4
    assert result["questions"][0]["kind"] == "personal_text"
    assert result["questions"][1]["option_completeness"] == "partial"
    assert result["questions"][2]["kind"] == "unknown"
    assert result["questions"][3]["kind"] == "declaration"
    assert requests[0].method == "GET"


def test_model_refusal_never_becomes_success(tmp_path, monkeypatch):
    from app.tools.llm import generate
    from app.schemas.domain import Review

    class Response:
        status = "completed"
        output_parsed = None

    class Responses:
        async def parse(self, **kwargs):
            return Response()

    class Client:
        def __init__(self, **kwargs):
            self.responses = Responses()

    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    monkeypatch.setenv("LLM_MODEL", "fixture-model")
    monkeypatch.setattr("app.tools.llm.AsyncOpenAI", Client)
    with pytest.raises(ValueError):
        asyncio.run(generate("review", {}, Review))
