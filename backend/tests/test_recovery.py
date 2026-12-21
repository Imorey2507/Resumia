import asyncio
import json
from contextlib import contextmanager
import pytest
from app.repositories.db import *
from app.schemas.domain import ProfileSave, ResumeTaskRequest
from app.services.profiles import save_profile, profile
from app.main import enqueue, resume_task
from app.harness.worker import execute
from test_acceptance import domain


def test_profile_rename_crash_preserves_old_revision(domain, monkeypatch):
    old = profile()
    original_replace = __import__("os").replace

    def crash(*args):
        raise OSError("fixture crash before atomic rename")

    with monkeypatch.context() as patch:
        patch.setattr("app.services.profiles.os.replace", crash)
        with pytest.raises(OSError):
            save_profile(
                ProfileSave(
                    base_revision_id=old["revision_id"],
                    basic=old["basic"],
                    knowledge=old["knowledge"],
                )
            )
    assert profile()["revision_id"] == old["revision_id"]
    init()
    assert all(
        not path.name.startswith(".tmp_") for path in (data_dir() / "profile").iterdir()
    )


def test_A05_partial_batch_retries_only_failed(domain, monkeypatch):
    calls = []
    failed_id = uid()

    async def fake_generate(job_id, *args):
        calls.append(job_id)
        if job_id == failed_id and calls.count(failed_id) == 1:
            raise ValueError("fixture single item failure")
        return domain["resume"] if job_id == domain["job"] else uid()

    monkeypatch.setattr("app.services.resumes.generate_resume", fake_generate)
    # Second job is a deliberately failing independent item; bypass admission fixture only.
    task = enqueue(
        "resume_generate",
        {"job_ids": [domain["job"]], "profile_revision_id": domain["profile"]},
        "batch-fixture",
    )
    with connect() as db:
        row = db.execute(
            "SELECT input_json FROM task_runs WHERE id=?", (task["task_id"],)
        ).fetchone()
        payload = json.loads(row[0])
        payload["job_ids"].append(failed_id)
        db.execute(
            "UPDATE task_runs SET input_json=? WHERE id=?",
            (encode(payload), task["task_id"]),
        )
    first = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    assert [item["outcome"] for item in first["items"]] == ["succeeded", "failed"]
    second = asyncio.run(
        execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
    )
    assert calls.count(domain["job"]) == 1
    assert calls.count(failed_id) == 2
    assert all(item["outcome"] == "succeeded" for item in second["items"])


def test_A12_queued_cancellation_has_no_external_calls(domain, monkeypatch):
    task = enqueue(
        "job_import",
        {
            "profile_revision_id": domain["profile"],
            "criteria": {"rules": []},
            "jd_text": "fixture",
        },
        "cancel-fixture",
    )
    from app.main import cancel

    assert cancel(task["task_id"])["status"] == "cancelled"
    with connect() as db:
        assert not db.execute(
            "SELECT * FROM task_runs WHERE id=? AND status='queued'", (task["task_id"],)
        ).fetchone()


def test_A12_budget_consumption_is_persisted(domain):
    from app.harness.budget import active_task, consume

    task = enqueue(
        "job_import",
        {"profile_revision_id": domain["profile"], "jd_text": "fixture"},
        "budget-fixture",
    )
    token = active_task.set(task["task_id"])
    try:
        consume("test_calls", 1)
        with pytest.raises(ValueError):
            consume("test_calls", 1)
        assert (
            json.loads(
                one(
                    "SELECT checkpoint_json FROM task_runs WHERE id=?",
                    (task["task_id"],),
                )["checkpoint_json"]
            )["budget"]["test_calls"]
            == 1
        )
    finally:
        active_task.reset(token)


def test_question_generation_conflict_keeps_current_edits(domain, monkeypatch):
    from app.services.applications import regenerate_answers, get_application
    from app.services.application_commands import command

    current = get_application(domain["application"])
    frozen = {
        "id": current["id"],
        "job_id": current["job_id"],
        "resume_version_id": current["resume_version_id"],
        "version": 1,
        "payload": {
            key: current[key]
            for key in ("criteria", "questions", "answers", "source_scope")
        },
    }

    async def generate(*args, **kwargs):
        # A user edit occurs while the model call is in progress.
        def edit(payload, row, db):
            payload["answers"][0]["text"] = "USER EDIT MUST SURVIVE"

        command(current["id"], 1, "fixture-edit", "concurrent-edit", {}, edit)
        return {
            "schema_version": "1.0",
            "skill": "application_assistance",
            "status": "ok",
            "data": {
                "answers": [
                    {
                        "question_id": domain["question"],
                        "text": "MODEL CANDIDATE",
                        "selected_option_ids": [],
                        "recommendation": "fact_based",
                        "rationale": "fixture",
                        "fact_ids": [domain["fact"]],
                    }
                ]
            },
            "warnings": [],
            "error": None,
            "meta": {},
        }

    monkeypatch.setattr("app.skills.application_assistance.handler.answer", generate)
    result = asyncio.run(
        regenerate_answers(
            {
                "application_id": current["id"],
                "base_version": 1,
                "draft_snapshot": frozen,
                "question_ids": [domain["question"]],
            }
        )
    )
    assert result["error"] == "DRAFT_CHANGED"
    assert result["candidate_output"]["answers"][0]["text"] == "MODEL CANDIDATE"
    assert (
        get_application(current["id"])["answers"][0]["text"] == "USER EDIT MUST SURVIVE"
    )
