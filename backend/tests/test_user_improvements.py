"""Product regressions: imported evidence, intent windows, bounded discovery and recovery."""

import asyncio
import json
import math
import sys

import httpx
import pymupdf
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from test_acceptance import domain
from test_imports import imports
from app.repositories.db import connect, encode, many, now, one, uid
from app.main import candidates, enqueue, task_view
from app.harness.worker import execute
from app.schemas.domain import Criteria, Criterion
from app.services.evidence import source_quote
from app.services.jobs import decide
from app.services.rules import deterministic_assessments
from app.tools.documents import parse_profile_file
from app.tools.openai_search import validate_query
from app.tools.llm import model_error


def intent(max_items=50, target=10):
    return {
        "schema_version": "1.0",
        "employment_type": "internship",
        "max_items": max_items,
        "target_qualified": target,
        "max_rounds": 5,
        "rules": [
            {
                "id": "role",
                "field": "role",
                "mode": "hard",
                "operator": "any_of",
                "value": ["Software"],
                "weight": None,
            }
        ],
    }


def test_pdf_quotes_allow_line_wraps_but_not_changed_words():
    text = "Built Python\ntools for research."
    assert source_quote("Built Python tools", text) == "Built Python\ntools"
    assert source_quote("Built advanced Python tools", text) is None
    assert source_quote("", text) is None


def test_pdf_import_keeps_only_verified_draft_after_bounded_reextract(
    imports, monkeypatch
):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((60, 60), "Built Python")
        page.insert_text((60, 80), "tools for research.")
        identifier = imports(document.tobytes(), ".pdf")
    calls = []

    async def model(*args):
        calls.append(True)
        return {
            "facts": [
                {
                    "field": "task",
                    "value_text": "Built Python tools",
                    "quote": "Built Python tools",
                    "group": "project",
                    "group_title": "Tools",
                },
                {
                    "field": "task",
                    "value_text": "Invented",
                    "quote": "Invented leadership",
                    "group": "project",
                    "group_title": "Tools",
                },
            ]
        }

    monkeypatch.setattr("app.harness.worker.generate", model)
    task = enqueue("profile_import", {"artifact_id": identifier}, "pdf-parse")
    result = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    draft = result["profile_import_draft"]
    assert len(calls) == 2 and len(draft["facts"]) == 1
    original = parse_profile_file(identifier)["extracted_text"]
    assert draft["facts"][0]["quote"] in original
    assert draft["warnings"] and draft["source_artifact_id"] == identifier
    assert one("SELECT COUNT(*) total FROM profile_revisions")["total"] == 0


@pytest.mark.skipif(
    sys.platform != "darwin", reason="Uses local macOS Vision, no network"
)
def test_scanned_pdf_is_recognized_locally(imports):
    with pymupdf.open() as original:
        page = original.new_page()
        page.insert_text(
            (60, 80), "Fictional applicant built Python tools.", fontsize=22
        )
        image = page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    with pymupdf.open() as scanned:
        page = scanned.new_page()
        page.insert_image(page.rect, stream=image)
        identifier = imports(scanned.tobytes(), ".pdf")
    result = parse_profile_file(identifier)
    assert "Python" in result["extracted_text"] and "tools" in result["extracted_text"]
    assert any("OCR" in warning for warning in result["warnings"])


def rule(field, value):
    return {
        "id": field,
        "field": field,
        "mode": "hard",
        "operator": "any_of",
        "value": value,
        "weight": None,
    }


def test_dates_are_availability_bounds_and_reversed_window_is_rejected():
    criteria = Criteria.model_validate(
        {
            **intent(),
            "rules": [rule("start_date", "2027-06-01"), rule("end_date", "2027-08-31")],
        }
    )
    assert criteria.rules[0].operator == "on_or_after"
    assert criteria.rules[1].operator == "on_or_before"
    with pytest.raises(ValidationError, match="不能早于"):
        Criteria.model_validate(
            {
                **intent(),
                "rules": [
                    rule("start_date", "2027-09-01"),
                    rule("end_date", "2027-08-31"),
                ],
            }
        )
    with pytest.raises(ValidationError, match="不能超过"):
        Criteria.model_validate(intent(max_items=3, target=4))


@pytest.mark.parametrize("value", [math.nan, math.inf, -1, "12a", True])
def test_numeric_criteria_reject_nan_infinity_and_mixed_text(value):
    with pytest.raises(ValidationError):
        Criterion.model_validate(rule("duration_weeks", value))


def requirement(category, value, end=None):
    normalized = {"start_date": value, "amount": None, "unit": None}
    quote = str(value)
    if category == "duration":
        normalized = {"amount": value, "unit": "weeks"}
        quote = str(value) + " weeks"
    return {
        "category": category,
        "strength": "required",
        "text": quote,
        "quote": quote,
        "normalized_value": normalized,
    }


@pytest.mark.parametrize(
    "start,expected",
    [("2027-06-01", "meets"), ("2027-06-10", "meets"), ("2027-05-31", "conflict")],
)
def test_start_date_can_be_later_than_earliest_available(start, expected):
    analysis = {"requirements": [requirement("start_date", start)]}
    assessments = deterministic_assessments(
        analysis, {"rules": [rule("start_date", "2027-06-01")]}, {}
    )
    assert all(item["status"] == expected for item in assessments)


@pytest.mark.parametrize("weeks,expected", [(4, "meets"), (20, "conflict")])
def test_internship_finish_is_derived_from_verified_start_and_duration(weeks, expected):
    analysis = {
        "requirements": [
            requirement("start_date", "2027-06-10"),
            requirement("duration", weeks),
        ]
    }
    assessments = deterministic_assessments(
        analysis, {"rules": [rule("end_date", "2027-08-31")]}, {}
    )
    end = next(item for item in assessments if item["criterion_id"] == "end_date")
    assert end["status"] == expected


@pytest.mark.parametrize(
    "actual,wanted,expected",
    [
        ("internship", "internship", "qualified"),
        ("internship", "full_time", "excluded"),
        ("part_time", "part_time", "qualified"),
        ("unknown", "full_time", "pending"),
    ],
)
def test_employment_category_is_a_hard_gate(actual, wanted, expected):
    analysis = {
        "title": "Software Engineer",
        "employment_type": actual,
        "requirements": [],
        "responsibilities": ["Build services."],
    }
    matching = {"assessments": [], "profile_fit": "direct", "preference_fit": "strong"}
    outcome, _ = decide(
        analysis, matching, {"rules": [], "employment_type": wanted}, True, True, {}
    )
    assert outcome == expected


@pytest.mark.parametrize("limit", [3, 50])
def test_search_stops_exactly_at_unique_item_cap(domain, monkeypatch, limit):
    queries = []
    calls = []

    async def search(query):
        queries.append(query)
        rows = []
        for index in range(20):
            rows.append(
                {
                    "url": "https://fixture.invalid/jobs/"
                    + str((len(queries) - 1) * 20 + index),
                    "title": "Software Intern",
                }
            )
        return rows

    async def assess(task_id, request):
        calls.append(request["url"])
        with connect() as db:
            db.execute(
                "INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    task_id,
                    request["url"],
                    request["url"],
                    "Fixture",
                    "Intern",
                    "pending",
                    encode({"reasons": ["资格未知"]}),
                    None,
                    None,
                    now(),
                    now(),
                ),
            )
        return {"job_id": None, "outcome": "pending"}

    monkeypatch.setattr("app.tools.web_read.search", search)
    monkeypatch.setattr("app.services.jobs.assess", assess)
    task = enqueue(
        "search",
        {
            "profile_revision_id": domain["profile"],
            "criteria": intent(limit, min(3, limit)),
        },
        "cap",
    )
    result = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    assert len(calls) == limit and len(set(calls)) == limit
    assert result["summary"]["stop_reason"] == "item_limit"
    assert result["summary"]["processed"] == limit
    assert len(queries) == (limit + 19) // 20
    progress = task_view(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))[
        "progress"
    ]
    assert progress["completed"] == limit and progress["total"] == limit
    assert "internship" in queries[0] and "Preferences:" in queries[0]


def test_duplicate_search_submission_reuses_active_task(domain):
    request = {"profile_revision_id": domain["profile"], "criteria": intent()}
    first = enqueue("search", request, "first-click")
    duplicate = enqueue("search", request, "second-click")
    assert duplicate["task_id"] == first["task_id"]
    with pytest.raises(HTTPException) as error:
        enqueue("search", {**request, "criteria": intent(60)}, "changed-click")
    assert error.value.status_code == 409


def test_dead_sources_are_not_presented_as_jobs(domain, monkeypatch):
    async def search(query):
        return [
            {"url": "https://fixture.invalid/jobs/expired", "title": "Expired vacancy"}
        ]

    async def reader(url):
        raise ValueError("SOURCE_NOT_FOUND：HTTP 404")

    monkeypatch.setattr("app.tools.web_read.search", search)
    monkeypatch.setattr("app.tools.web_read.read_public", reader)
    request = {"profile_revision_id": domain["profile"], "criteria": intent(1, 1)}
    task = enqueue("search", request, "expired")
    result = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    assert candidates() == []
    assert result["summary"]["qualified"] == 0
    assert one("SELECT COUNT(*) total FROM candidates")["total"] == 1


def test_public_availability_dates_are_not_misidentified_as_phone_numbers():
    validate_query("Software internship earliest 2027-06-01 latest 2027-08-31")
    with pytest.raises(ValueError, match="PRIVATE"):
        validate_query("Software internship contact 123-456-7890")


def test_model_failure_reports_safe_specific_reason():
    from openai import AuthenticationError, RateLimitError

    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    auth = AuthenticationError(
        "secret-provider-text", response=httpx.Response(401, request=request), body=None
    )
    assert "MODEL_AUTH_FAILED" in str(model_error(auth))
    assert "secret-provider-text" not in str(model_error(auth))
    quota = RateLimitError(
        "private",
        response=httpx.Response(429, request=request),
        body={"code": "insufficient_quota"},
    )
    assert "MODEL_QUOTA_EXCEEDED" in str(model_error(quota))


@pytest.mark.parametrize(
    "earliest,expected",
    [("2027-06-01", "meets"), ("2027-06-15", "meets"), ("2027-07-01", "conflict")],
)
def test_flexible_start_window_accepts_an_available_date_inside_window(
    earliest, expected
):
    job = requirement("start_date", "2027-06-01")
    job["normalized_value"]["end_date"] = "2027-06-30"
    job["quote"] = "Start between 2027-06-01 and 2027-06-30."
    assessments = deterministic_assessments(
        {"requirements": [job]}, {"rules": [rule("start_date", earliest)]}, {}
    )
    assert all(item["status"] == expected for item in assessments)


def test_search_stops_immediately_when_qualified_target_is_reached(domain, monkeypatch):
    calls = []

    async def search(query):
        rows = []
        for index in range(20):
            rows.append(
                {
                    "url": "https://fixture.invalid/jobs/" + str(index),
                    "title": "Software Intern",
                }
            )
        return rows

    async def assess(task_id, request):
        calls.append(request["url"])
        with connect() as db:
            db.execute(
                "INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    task_id,
                    request["url"],
                    request["url"],
                    "Fixture",
                    "Intern",
                    "qualified",
                    encode({"reasons": []}),
                    domain["job"],
                    None,
                    now(),
                    now(),
                ),
            )
        return {"job_id": domain["job"], "outcome": "qualified"}

    monkeypatch.setattr("app.tools.web_read.search", search)
    monkeypatch.setattr("app.services.jobs.assess", assess)
    task = enqueue(
        "search",
        {"profile_revision_id": domain["profile"], "criteria": intent(50, 1)},
        "early-target",
    )
    result = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    assert len(calls) == 1 and result["summary"]["stop_reason"] == "target_reached"
    assert result["summary"]["processed"] == 1
    again = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    assert len(calls) == 1 and again["summary"]["qualified"] == 1


@pytest.mark.parametrize("weeks,expected", [(4, "qualified"), (20, "excluded")])
def test_full_availability_window_is_used_as_confirmed_intent(weeks, expected):
    criteria = {
        "employment_type": "internship",
        "rules": [rule("start_date", "2027-06-01"), rule("end_date", "2027-08-31")],
    }
    analysis = {
        "title": "Software Intern",
        "requirements": [
            requirement("start_date", "2027-06-10"),
            requirement("duration", weeks),
        ],
        "responsibilities": ["Build tools."],
    }
    assessments = deterministic_assessments(analysis, criteria, {})
    matching = {
        "assessments": assessments,
        "profile_fit": "direct",
        "preference_fit": "strong",
    }
    outcome, _ = decide(analysis, matching, criteria, True, True, {})
    assert outcome == expected
    duration = next(item for item in assessments if item["requirement_index"] == 1)
    assert duration["availability_verified"] and duration["fact_ids"] == []


def test_closed_page_overrides_stale_future_structured_deadline():
    from app.tools.web_read import parse_job_page

    posting = {
        "@type": "JobPosting",
        "title": "Software Intern",
        "description": "Build services. " * 30,
        "validThrough": "2099-12-31T00:00:00Z",
    }
    html = (
        '<script type="application/ld+json">'
        + json.dumps(posting)
        + "</script><main>This job is no longer accepting applications.</main>"
    )
    result = parse_job_page(html, "https://fixture.invalid/jobs/closed")
    assert result["open_status"] == "closed"
