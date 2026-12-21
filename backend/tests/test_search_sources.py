"""Regressions for the real failed-source batch, using no paid API calls."""

import asyncio
import json
import httpx
import pytest

from test_tools import mock_http
from test_acceptance import domain
from app.repositories.db import connect, encode, many, now, one, uid
from app.tools.web_read import fetch_public, job_detail_url, parse_job_page, read_public
from app.main import candidates, enqueue
from app.harness.worker import execute


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=123",
        "https://www.creativebloq.com/features/advice-for-2027",
        "https://news.cognizant.com/internship-rankings?asPDF=1",
        "https://careers.example.invalid/jobs",
    ],
)
def test_non_vacancy_sources_are_not_candidates(url):
    assert not job_detail_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.smartrecruiters.com/experian/32007272-10a0-4292-8063-5eed14c1ef54",
        "https://jobs.lever.co/example/1234-abcd",
        "https://www.disneycareers.com/zh-hant/工作/city/intern/391/104766673776",
        "https://jobs.sap.com/en/jobs/744000161297575/sap-ixp-intern/",
        "https://jobs.ashbyhq.com/etched/05d67dff-a7a4-4ece-a809-3200d95e7440/",
        "https://jobs.apple.com/en-us/details/200691169/machine-learning-research-intern-llm",
        "https://www.bmwgroup.jobs/en/jobfinder/job-description-copy.200408.html",
    ],
)
def test_real_detail_route_shapes_are_supported(url):
    assert job_detail_url(url)


def test_structured_jd_is_full_with_explicit_current_expiry():
    posting = {
        "@type": "JobPosting",
        "title": "Software Intern",
        "hiringOrganization": {"name": "Fixture"},
        "description": "<h2>Responsibilities</h2>Build tools. " * 20,
        "validThrough": "2099-12-31T23:59:59Z",
    }
    html = (
        '<script type="application/ld+json">'
        + json.dumps({"@graph": [posting]})
        + "</script><main><h1>Software Intern</h1></main>"
    )
    result = parse_job_page(html, "https://fixture.invalid/jobs/1")
    assert result["completeness"] == "full"
    assert result["open_status"] == "open"
    assert result["company"] == "Fixture" and "Build tools." in result["raw_text"]
    posting["validThrough"] = "2000-01-01"
    closed = parse_job_page(
        '<script type="application/ld+json">' + json.dumps(posting) + "</script>",
        "https://fixture.invalid/jobs/1",
    )
    assert closed["open_status"] == "closed"


def test_js_shell_is_never_accepted_as_full_or_open():
    result = parse_job_page(
        '<main><h1>Careers</h1><div id="app">Loading</div></main>',
        "https://fixture.invalid/jobs/1",
    )
    assert result["completeness"] == "partial" and result["open_status"] == "unknown"


def test_public_pdf_text_is_read_without_inventing_open_status(mock_http):
    import pymupdf

    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((40, 60), "Software Intern. Python required. Build tools.")
        content = document.tobytes()
    requests = mock_http(lambda request: httpx.Response(200, content=content))
    result = asyncio.run(fetch_public("https://fixture.invalid/docs/internship.pdf"))
    assert "Python required." in result["raw_text"]
    assert result["open_status"] == "unknown"
    assert len(requests) == 1 and requests[0].method == "GET"


def test_static_jd_application_link_is_only_observed_not_followed(mock_http):
    description = "Responsibilities: Build services. Qualifications: Python. " * 15
    html = (
        '<main><h1>Intern</h1><div id="job-description">'
        + description
        + '</div><a href="/apply">Apply now</a></main>'
    )
    requests = mock_http(lambda request: httpx.Response(200, text=html))
    result = asyncio.run(fetch_public("https://fixture.invalid/jobs/1"))
    assert result["completeness"] == "full" and result["open_status"] == "open"
    assert len(requests) == 1 and requests[0].method == "GET"


def test_smartrecruiters_uses_public_posting_api(mock_http):
    payload = {
        "name": "Intern",
        "company": {"name": "Fixture"},
        "jobAd": {
            "sections": {
                "jobDescription": {
                    "title": "Responsibilities",
                    "text": "Build tools. " * 20,
                },
                "qualifications": {
                    "title": "Qualifications",
                    "text": "Python required.",
                },
            }
        },
    }
    requests = mock_http(lambda request: httpx.Response(200, json=payload))
    result = asyncio.run(
        read_public("https://jobs.smartrecruiters.com/Fixture/123456-software-intern")
    )
    assert result["completeness"] == "full" and result["open_status"] == "open"
    assert requests[0].headers["Host"] == "api.smartrecruiters.com"
    assert requests[0].url.path == "/v1/companies/Fixture/postings/123456"


def test_ashby_selects_exact_posting_and_keeps_unlisted_published_links(mock_http):
    url = "https://jobs.ashbyhq.com/fixture/05d67dff-a7a4-4ece-a809-3200d95e7440"
    payload = {
        "jobs": [
            {
                "jobUrl": url,
                "title": "Intern",
                "descriptionPlain": "Build services. " * 20,
                "isListed": False,
            }
        ]
    }
    requests = mock_http(lambda request: httpx.Response(200, json=payload))
    result = asyncio.run(read_public(url + "/"))
    assert result["completeness"] == "full" and result["open_status"] == "open"
    assert requests[0].headers["Host"] == "api.ashbyhq.com"
    assert result["open_evidence"]["url"].startswith(
        "https://api.ashbyhq.com/posting-api/job-board/fixture"
    )
    payload["jobs"][0]["jobUrl"] = "https://jobs.ashbyhq.com/fixture/different-id"
    with pytest.raises(ValueError, match="SOURCE_NOT_FOUND"):
        asyncio.run(read_public(url))


@pytest.mark.parametrize(
    "status,code,calls",
    [
        (403, "SOURCE_ACCESS_DENIED", 1),
        (404, "SOURCE_NOT_FOUND", 1),
        (503, "SOURCE_HTTP_ERROR", 2),
    ],
)
def test_source_errors_keep_specific_category_after_bounded_retry(
    mock_http, status, code, calls
):
    requests = mock_http(lambda request: httpx.Response(status))
    with pytest.raises(ValueError, match=code):
        asyncio.run(fetch_public("https://fixture.invalid/jobs/1"))
    assert len(requests) == calls


def request_for(domain):
    return {
        "profile_revision_id": domain["profile"],
        "criteria": {
            "schema_version": "1.0",
            "rules": [],
            "target_qualified": 10,
            "max_rounds": 1,
        },
    }


def install_models(monkeypatch, invalid_first=False, unknown_skill=False):
    calls = []

    async def model(purpose, payload, schema):
        calls.append(schema.__name__)
        if schema.__name__ == "Analysis":
            duty = "Build tools."
            if invalid_first and calls.count("Analysis") == 1:
                duty = "An unsupported paraphrase."
            return {
                "company": "Fixture",
                "title": "Intern",
                "locations": [],
                "requirements": [
                    {
                        "text": "Python",
                        "category": "skill",
                        "strength": "required",
                        "quote": "Python required.",
                    }
                ],
                "responsibilities": [duty],
                "keywords": ["Python"],
            }
        return {
            "assessments": [
                {
                    "requirement_index": 0,
                    "criterion_id": None,
                    "status": "unknown" if unknown_skill else "meets",
                    "fact_ids": [] if unknown_skill else [domain_fact[0]],
                    "explanation": "缺少个人依据" if unknown_skill else "已确认",
                }
            ],
            "profile_fit": "direct",
            "preference_fit": "strong",
            "resume_reasons": [],
            "preference_reasons": [],
            "gaps": ["缺少个人技能依据"] if unknown_skill else [],
        }

    # Explicitly populated by each test; no access to real profile data.
    domain_fact = []
    monkeypatch.setattr("app.skills.job_analysis.handler.generate", model)
    monkeypatch.setattr("app.skills.job_matching.handler.generate", model)
    return calls, domain_fact


def test_evidence_retry_and_missing_profile_are_separate_from_jd(domain, monkeypatch):
    calls, facts = install_models(monkeypatch, invalid_first=True, unknown_skill=True)
    facts.append(domain["fact"])

    async def reader(url):
        return {
            "raw_text": "Python required. Build tools.",
            "final_url": url,
            "completeness": "full",
            "open_status": "open",
            "limitations": [],
        }

    monkeypatch.setattr("app.tools.web_read.read_public", reader)
    request = request_for(domain)
    request["url"] = "https://fixture.invalid/jobs/1"
    task = enqueue("job_import", request, "repair-evidence")
    asyncio.run(execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],))))
    row = one("SELECT * FROM candidates WHERE task_id=?", (task["task_id"],))
    summary = json.loads(row["summary_json"])
    assert calls == ["Analysis", "Analysis", "Matching"]
    assert row["outcome"] == "pending" and summary["actions"] == ["profile"]
    assert not any("JD" in item for item in summary["missing_items"])


def test_search_resume_replaces_failed_candidate_and_clears_stale_error(
    domain, monkeypatch
):
    calls, facts = install_models(monkeypatch)
    facts.append(domain["fact"])
    attempts = []

    async def search(query):
        return [{"url": "https://fixture.invalid/jobs/1", "title": "Intern"}]

    async def reader(url):
        attempts.append(url)
        if len(attempts) == 1:
            raise ValueError("SOURCE_ACCESS_DENIED：HTTP 403")
        return {
            "raw_text": "Python required. Build tools.",
            "final_url": url,
            "completeness": "full",
            "open_status": "open",
            "limitations": [],
        }

    monkeypatch.setattr("app.tools.web_read.search", search)
    monkeypatch.setattr("app.tools.web_read.read_public", reader)
    task = enqueue(
        "search",
        {
            **request_for(domain),
            "criteria": {
                **request_for(domain)["criteria"],
                "rules": [
                    {
                        "id": "role",
                        "field": "role",
                        "mode": "hard",
                        "operator": "any_of",
                        "value": ["Intern"],
                        "weight": None,
                    }
                ],
            },
        },
        "retry-source",
    )
    # The role is deliberately satisfied by the deterministic role assessment.
    with pytest.raises(ValueError, match="SEARCH_SOURCES_FAILED"):
        asyncio.run(
            execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
        )
    error = one("SELECT * FROM candidates WHERE task_id=?", (task["task_id"],))
    assert json.loads(error["summary_json"])["error_code"] == "SOURCE_ACCESS_DENIED"
    result = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    rows = many("SELECT * FROM candidates WHERE task_id=?", (task["task_id"],))
    assert len(rows) == 1 and rows[0]["outcome"] != "error"
    assert result["limitations"] == []


def test_latest_result_supersedes_old_error_without_deleting_history(domain):
    task = enqueue("job_import", request_for(domain), "history")
    url = "https://fixture.invalid/jobs/1"
    with connect() as db:
        for index, outcome in enumerate(("error", "qualified")):
            # Different tasks normally provide these two records; distinct keys
            # isolate the view's URL deduplication rule here.
            db.execute(
                "INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    task["task_id"],
                    str(index),
                    url,
                    "Fixture",
                    "Intern",
                    outcome,
                    encode({"reasons": []}),
                    None,
                    None,
                    now(),
                    now(),
                ),
            )
    assert candidates() == []
    assert one("SELECT COUNT(*) total FROM candidates")["total"] == 2


def test_failed_search_does_not_show_matching_as_running(domain):
    from app.services.work import work_status

    task = enqueue("search", request_for(domain), "failed-workflow")
    with connect() as db:
        db.execute(
            "UPDATE task_runs SET status='failed' WHERE id=?", (task["task_id"],)
        )
    steps = work_status()["steps"]
    assert steps[1]["state"] == "failed" and steps[2]["state"] == "waiting"


@pytest.mark.parametrize(
    "quote",
    ["Deadline December 31st, 2027.", "Apply by 2027-12-31.", "截止2027年12月31日"],
)
def test_normalized_date_does_not_require_iso_literal_in_source(quote):
    from app.services.evidence import quoted_date_matches

    assert quoted_date_matches("2027-12-31", quote)
    assert not quoted_date_matches("2026-12-31", quote)
