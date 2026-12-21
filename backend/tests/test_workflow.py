"""Fictional fixtures only; no external recruiting requests or model calls."""

import asyncio
import json
from app.repositories.db import *
from app.schemas.domain import ProfileSave
from app.services.profiles import save_profile
from app.services.jobs import assess
from app.services.resumes import generate_resume, resume_view
from app.services.applications import prepare, get_application
from app.main import enqueue, create_application, submit, correct
from app.schemas.domain import ApplicationCreate, Criteria, Submission


def test_material_to_manual_history(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    init()
    fact_id = uid()

    def fact(field, value):
        return {
            "id": uid(),
            "field": field,
            "value": value,
            "state": "confirmed",
            "source": {"kind": "user_input"},
        }

    name = fact("full_name", "Alex Example")
    email = fact("email", "alex@example.invalid")
    skill = fact("task", "Built Python tools.")
    revision = save_profile(
        ProfileSave.model_validate(
            {
                "base_revision_id": None,
                "basic": {"contact": [name, email]},
                "knowledge": {
                    "experiences": [{"id": uid(), "kind": "project", "facts": [skill]}]
                },
            }
        )
    )["revision_id"]
    from app.services.profiles import profile as get_profile

    saved = get_profile(revision)
    for fact in saved["basic"]["contact"]:
        if fact["field"] == "full_name":
            name = fact
        if fact["field"] == "email":
            email = fact
    skill = saved["knowledge"]["experiences"][0]["facts"][0]
    criteria = {
        "schema_version": "1.0",
        "rules": [],
        "target_qualified": 10,
        "max_rounds": 3,
    }
    request = {
        "profile_revision_id": revision,
        "criteria": criteria,
        "jd_text": "Example Inc\nPython required\nBuild tools",
        "url": "https://example.invalid/jobs/123",
        "declared_complete": True,
        "user_reported_open": True,
    }
    task = enqueue("job_import", request, "job-key")

    async def fake_generate(purpose, payload, schema):
        if schema.__name__ == "Analysis":
            return {
                "company": "Example Inc (fictional)",
                "title": "Intern",
                "locations": ["Remote"],
                "requirements": [
                    {
                        "text": "Python",
                        "strength": "required",
                        "category": "skill",
                        "quote": "Python required",
                    }
                ],
                "responsibilities": ["Build tools"],
                "keywords": ["Python"],
            }
        if schema.__name__ == "Matching":
            return {
                "assessments": [
                    {
                        "requirement_index": 0,
                        "criterion_id": None,
                        "status": "meets",
                        "fact_ids": [skill["id"]],
                        "explanation": "confirmed Python tools",
                    }
                ],
                "profile_fit": "direct",
                "preference_fit": "strong",
                "resume_reasons": ["Python tools"],
                "preference_reasons": ["No extra preferences"],
                "gaps": [],
            }

        def supported(text, fact):
            return {
                "id": "temporary",
                "text": text,
                "fact_refs": [{"profile_revision_id": revision, "fact_id": fact["id"]}],
            }

        if schema.__name__ == "ResumeDocument":
            return {
                "schema_version": "1.0",
                "language": "en",
                "header": {
                    "full_name": supported(name["value"], name),
                    "contacts": [supported(email["value"], email)],
                },
                "sections": [
                    {
                        "id": "temporary",
                        "kind": "projects",
                        "title": "Projects",
                        "entries": [
                            {
                                "id": "temporary",
                                "title": supported("Python tools", skill),
                                "subtitle": None,
                                "date_text": None,
                                "bullets": [supported(skill["value"], skill)],
                            }
                        ],
                    }
                ],
            }
        if schema.__name__ == "Review":
            return {"issues": []}
        if schema.__name__ == "Questions":
            return {
                "questions": [
                    {
                        "id": "tmp",
                        "original_text": "Why this role?",
                        "kind": "open_text",
                        "required": True,
                        "options": [],
                        "option_completeness": "not_applicable",
                        "maximum_characters": 500,
                    }
                ]
            }
        if schema.__name__ == "Answers":
            return {
                "answers": [
                    {
                        "question_id": payload["questions"][0]["id"],
                        "text": "I built Python tools.",
                        "selected_option_ids": [],
                        "recommendation": "fact_based",
                        "rationale": "Confirmed project",
                        "fact_ids": [skill["id"]],
                    }
                ]
            }
        raise AssertionError(schema)

    for module in (
        "job_analysis",
        "job_matching",
        "resume_generation",
        "resume_review",
        "application_assistance",
    ):
        monkeypatch.setattr("app.skills." + module + ".handler.generate", fake_generate)
    result = asyncio.run(assess(task["task_id"], request))
    assert result["outcome"] == "qualified"
    resume_id = asyncio.run(generate_resume(result["job_id"], revision, "resume-op"))
    row = one("SELECT * FROM resume_versions WHERE id=?", (resume_id,))
    assert row["pdf_artifact_id"], row
    pdf = (
        data_dir()
        / one(
            "SELECT relative_path FROM artifacts WHERE id=?", (row["pdf_artifact_id"],)
        )["relative_path"]
    )
    assert pdf.exists()
    assert (
        asyncio.run(generate_resume(result["job_id"], revision, "resume-op"))
        == resume_id
    )
    application = create_application(
        ApplicationCreate(
            job_id=result["job_id"], resume_version_id=resume_id, criteria=Criteria()
        ),
        "create-app",
    )
    asyncio.run(
        prepare(
            {
                "application_id": application["id"],
                "base_version": 1,
                "source": {"kind": "paste", "text": "Why this role?", "url": None},
            }
        )
    )
    application = get_application(application["id"])
    assert application["answers"][0]["state"] == "copyable"
    assert application["display_status"] != "submitted"
    event = submit(
        application["id"],
        Submission(base_version=application["version"]),
        "manual-submit",
    )
    snapshot = one(
        "SELECT payload_json FROM submission_events WHERE id=?", (event["id"],)
    )["payload_json"]
    assert get_application(application["id"])["display_status"] == "submitted"
    correct(
        application["id"],
        {
            "event_id": event["id"],
            "reason": "Marked by mistake",
            "replacement_status": "preparing",
        },
        "correct-key",
    )
    assert get_application(application["id"])["display_status"] != "submitted"
    assert (
        one("SELECT payload_json FROM submission_events WHERE id=?", (event["id"],))[
            "payload_json"
        ]
        == snapshot
    )
