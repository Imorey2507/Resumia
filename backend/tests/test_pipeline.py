import asyncio
import json
from app.repositories.db import *
from app.main import enqueue
from app.harness.worker import execute
from test_acceptance import domain


def test_A03_search_automatically_saves_only_qualified(domain, monkeypatch):
    async def search(query):
        return [
            {
                "title": "Fictional Intern",
                "url": "https://fixture.invalid/jobs/" + suffix,
            }
            for suffix in ("qualified", "pending", "closed", "qualified")
        ]

    async def reader(url):
        return {
            "raw_text": "Python required. Build tools.",
            "final_url": url,
            "completeness": "partial" if url.endswith("pending") else "full",
            "open_status": "closed" if url.endswith("closed") else "open",
            "limitations": [],
        }

    async def generate(purpose, payload, schema):
        if schema.__name__ == "Analysis":
            return {
                "company": "Fictional Search Co",
                "title": "Intern",
                "locations": ["Remote"],
                "requirements": [
                    {
                        "text": "Python",
                        "category": "skill",
                        "strength": "required",
                        "quote": "Python required.",
                    }
                ],
                "responsibilities": ["Build tools."],
                "keywords": ["Python"],
            }
        return {
            "assessments": [
                {
                    "requirement_index": 0,
                    "criterion_id": None,
                    "status": "meets",
                    "fact_ids": [domain["fact"]],
                    "explanation": "Confirmed Python tools",
                },
                {
                    "requirement_index": None,
                    "criterion_id": "role-fixture",
                    "status": "meets",
                    "fact_ids": [],
                    "explanation": "Intern role matches",
                },
            ],
            "profile_fit": "direct",
            "preference_fit": "strong",
            "resume_reasons": ["Confirmed tools"],
            "preference_reasons": ["No additional preferences"],
            "gaps": [],
        }

    monkeypatch.setattr("app.tools.web_read.search", search)
    monkeypatch.setattr("app.tools.web_read.read_public", reader)
    monkeypatch.setattr("app.skills.job_analysis.handler.generate", generate)
    monkeypatch.setattr("app.skills.job_matching.handler.generate", generate)
    criteria = {
        "schema_version": "1.0",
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
        "target_qualified": 10,
        "max_rounds": 1,
    }
    accepted = enqueue(
        "search",
        {"profile_revision_id": domain["profile"], "criteria": criteria},
        "auto-search",
    )
    result = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (accepted["task_id"],)))
    )
    assert result["summary"]["qualified"] == 1
    counts = {
        row["outcome"]: row["total"]
        for row in many(
            "SELECT outcome,COUNT(*) total FROM candidates WHERE task_id=? GROUP BY outcome",
            (accepted["task_id"],),
        )
    }
    assert counts == {"qualified": 1, "pending": 1, "excluded": 1}
    # Existing fixture job plus one qualified discovered job; unknown/closed never enter the main library.
    assert one("SELECT COUNT(*) total FROM jobs")["total"] == 2
    stored = one(
        "SELECT * FROM job_evaluations WHERE evaluation_key!=?", ("fixture-eval",)
    )
    assert stored["eligibility"] == "qualified" and stored["priority"] == "P1"
    payload = json.loads(stored["payload_json"])
    reference = payload["analysis"]["requirements"][0]["source_refs"][0]
    snapshot = json.loads(
        one(
            "SELECT payload_json FROM job_snapshots WHERE id=?",
            (reference["source_id"],),
        )["payload_json"]
    )
    assert (
        snapshot["raw_text"][reference["start"] : reference["end"]]
        == reference["quote"]
    )
    # A second run of the same interrupted task does not duplicate domain versions.
    before = one("SELECT COUNT(*) total FROM job_evaluations")["total"]
    asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (accepted["task_id"],)))
    )
    assert one("SELECT COUNT(*) total FROM job_evaluations")["total"] == before
