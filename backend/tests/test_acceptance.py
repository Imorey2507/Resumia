"""Targeted invariants for A01-A12. Every fixture is fictional and temporary."""

import asyncio
import json
from pathlib import Path
import pytest
from fastapi import HTTPException
from app.repositories.db import *
from app.schemas.domain import (
    ProfileSave,
    Criteria,
    AnswerEdit,
    Prepare,
    Submission,
    ResumeEdit,
    ResumeDocument,
)
from app.services.profiles import save_profile
from app.services.rules import compare, deterministic_assessments
from app.main import (
    enqueue,
    resume_task,
    edit_resume,
    preparations,
    answer_edit,
    patch_application,
    delete_question,
    submit,
    correct,
)
from app.services.applications import get_application, prepare
from app.services.application_commands import command


@pytest.fixture
def domain(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    init()
    fact_id = uid()
    profile_id = uid()
    job_id = uid()
    snapshot_id = uid()
    evaluation_id = uid()
    resume_id = uid()
    application_id = uid()
    artifact_id = uid()
    question_id = uid()
    fact = {
        "id": fact_id,
        "field": "task",
        "value": "Built Python tools.",
        "state": "confirmed",
        "source": {"kind": "user_input"},
    }
    profile = save_profile(
        ProfileSave.model_validate(
            {
                "base_revision_id": None,
                "basic": {},
                "knowledge": {
                    "experiences": [{"id": uid(), "kind": "project", "facts": [fact]}]
                },
            }
        )
    )
    profile_id = profile["revision_id"]
    fact_id = profile["knowledge"]["experiences"][0]["facts"][0]["id"]
    supported = {
        "id": uid(),
        "text": "Built Python tools.",
        "fact_refs": [{"profile_revision_id": profile_id, "fact_id": fact_id}],
    }
    document = {
        "schema_version": "1.0",
        "language": "en",
        "header": {"full_name": supported, "contacts": []},
        "sections": [],
    }
    question = {
        "id": question_id,
        "original_text": "Why this role?",
        "kind": "open_text",
        "required": True,
        "options": [],
        "option_completeness": "not_applicable",
        "maximum_characters": 100,
        "source": {
            "kind": "paste",
            "url": None,
            "field_key": None,
            "original_fragment": "Why this role?",
        },
    }
    answer = {
        "question_id": question_id,
        "text": "Built Python tools.",
        "selected_option_ids": [],
        "recommendation": "fact_based",
        "rationale": "Confirmed project",
        "fact_ids": [fact_id],
        "state": "copyable",
        "done": False,
    }
    payload = {
        "criteria": Criteria().model_dump(),
        "questions": [question],
        "answers": [answer],
        "source_scope": {"completeness": "partial", "limitations": ["Known scope"]},
    }
    review = {
        "content_hash": digest(document),
        "content_review": {"issues": []},
        "file_review": {"status": "passed", "page_count": 1, "text_extractable": True},
    }
    with connect() as db:
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                "fixture-identity",
                encode(["fixture-identity"]),
                "Fictional Co",
                "Intern",
                "Remote",
                None,
                None,
                None,
                None,
                now(),
                now(),
            ),
        )
        db.execute(
            "INSERT INTO job_snapshots VALUES (?,?,?,?,?)",
            (
                snapshot_id,
                job_id,
                "fixture-source",
                encode(
                    {
                        "schema_version": "1.0",
                        "raw_text": "Python tools required",
                        "completeness": "full",
                        "source_kind": "user_paste",
                        "source_url": None,
                        "application_url": None,
                        "open_status": "open",
                        "open_evidence": None,
                    }
                ),
                now(),
            ),
        )
        analysis = {
            "company": "Fictional Co",
            "title": "Intern",
            "locations": ["Remote"],
            "requirements": [],
            "responsibilities": ["Build tools"],
            "keywords": ["Python"],
        }
        matching = {
            "assessments": [],
            "profile_fit": "direct",
            "preference_fit": "strong",
            "resume_reasons": ["Tools"],
            "preference_reasons": [],
            "gaps": [],
        }
        db.execute(
            "INSERT INTO job_evaluations VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                evaluation_id,
                job_id,
                snapshot_id,
                profile_id,
                encode(Criteria().model_dump()),
                "fixture-eval",
                "qualified",
                "P1",
                encode({"analysis": analysis, "matching": matching}),
                now(),
            ),
        )
        db.execute(
            "UPDATE jobs SET latest_snapshot_id=?,latest_evaluation_id=? WHERE id=?",
            (snapshot_id, evaluation_id, job_id),
        )
        file = data_dir() / "fixture.pdf"
        file.write_bytes(b"fixture-only-not-a-download-test")
        db.execute(
            "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?)",
            (
                artifact_id,
                "resume_pdf",
                "fixture.pdf",
                "fixture.pdf",
                "application/pdf",
                file.stat().st_size,
                "fixturehash",
                now(),
            ),
        )
        db.execute(
            "INSERT INTO resume_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                resume_id,
                job_id,
                snapshot_id,
                profile_id,
                1,
                None,
                "fixture-resume",
                "generated",
                encode(document),
                encode(review),
                "passed",
                artifact_id,
                now(),
            ),
        )
        db.execute(
            "INSERT INTO application_drafts VALUES (?,?,?,?,?,?,?,?)",
            (
                application_id,
                job_id,
                resume_id,
                1,
                "ready",
                encode(payload),
                now(),
                now(),
            ),
        )
    return {
        "profile": profile_id,
        "job": job_id,
        "snapshot": snapshot_id,
        "resume": resume_id,
        "application": application_id,
        "question": question_id,
        "fact": fact_id,
        "document": document,
    }


def test_A01_duplicate_fact_and_atomic_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    init()
    identifier = uid()
    fact = {
        "id": identifier,
        "field": "task",
        "value": "Test",
        "state": "confirmed",
        "source": {"kind": "user_input"},
    }
    with pytest.raises(ValueError):
        ProfileSave.model_validate(
            {
                "base_revision_id": None,
                "basic": {"contact": [fact, fact]},
                "knowledge": {},
            }
        )
    saved = save_profile(ProfileSave(base_revision_id=None, basic={}, knowledge={}))
    unreferenced = data_dir() / "profile" / "rev_orphan"
    unreferenced.mkdir()
    init()
    assert not unreferenced.exists()
    assert (data_dir() / "profile" / ("rev_" + saved["revision_id"])).exists()


def test_A02_default_and_temporary_criteria(domain):
    original = Criteria().model_dump()
    with connect() as db:
        db.execute(
            "INSERT INTO preferences VALUES (1,1,?,?)", (encode(original), now())
        )
    temporary = dict(original, target_qualified=2)
    task = enqueue(
        "job_import",
        {
            "criteria": temporary,
            "profile_revision_id": domain["profile"],
            "jd_text": "Fictional",
        },
        "temporary-criteria",
    )
    assert (
        json.loads(one("SELECT payload_json FROM preferences")["payload_json"])[
            "target_qualified"
        ]
        == 10
    )
    assert (
        json.loads(
            one("SELECT input_json FROM task_runs WHERE id=?", (task["task_id"],))[
                "input_json"
            ]
        )["criteria"]["target_qualified"]
        == 2
    )


@pytest.mark.parametrize(
    "actual,operator,expected,status",
    [
        ("2027-06-15", "on_or_after", "2027-06-01", "meets"),
        ("2027-05-01", "on_or_after", "2027-06-01", "conflict"),
        ("2027-06", "on_or_after", "2027-06-01", "unknown"),
        (12, "at_least", 10, "meets"),
        (None, "equals", True, "unknown"),
        (["Remote"], "any_of", ["Remote"], "meets"),
        ("Blocked Co", "none_of", ["Blocked Co"], "conflict"),
    ],
)
def test_A04_deterministic_gates(actual, operator, expected, status):
    assert compare(actual, operator, expected) == status


def test_A04_sponsorship_now_not_future(domain):
    analysis = {
        "requirements": [
            {
                "category": "sponsorship",
                "strength": "required",
                "text": "Future sponsorship required?",
                "quote": "Future sponsorship required?",
            }
        ]
    }
    facts = {domain["fact"]: {"field": "sponsorship_now_required", "value": False}}
    result = deterministic_assessments(analysis, {"rules": []}, facts)
    assert result[0]["status"] == "unknown"
    assert result[0]["fact_ids"] == []


def test_A07_edit_version_idempotency_and_frozen_snapshot(domain):
    body = ResumeEdit(content=ResumeDocument.model_validate(domain["document"]))
    before = one(
        "SELECT content_json FROM resume_versions WHERE id=?", (domain["resume"],)
    )["content_json"]
    first = edit_resume(domain["resume"], body, "edit-stable")
    second = edit_resume(domain["resume"], body, "edit-stable")
    assert first["resume"]["id"] == second["resume"]["id"]
    assert first["resume"]["parent_id"] == domain["resume"]
    assert first["resume"]["job_snapshot_id"] == domain["snapshot"]
    assert first["resume"]["review_status"] == "unchecked"
    assert first["review_task_id"] == second["review_task_id"]
    assert (
        one("SELECT content_json FROM resume_versions WHERE id=?", (domain["resume"],))[
            "content_json"
        ]
        == before
    )
    modified = domain["document"].copy()
    modified["language"] = "en"
    modified["header"] = dict(
        modified["header"], contacts=[modified["header"]["full_name"]]
    )
    with pytest.raises(HTTPException):
        edit_resume(
            domain["resume"],
            ResumeEdit(content=ResumeDocument.model_validate(modified)),
            "edit-stable",
        )


def test_A08_length_and_original_options(domain):
    body = AnswerEdit(
        base_version=1,
        text="x" * 101,
        selected_option_ids=[],
        done=True,
        user_decided=True,
    )
    with pytest.raises(HTTPException):
        answer_edit(domain["application"], domain["question"], body, "too-long")
    with connect() as db:
        row = db.execute(
            "SELECT payload_json FROM application_drafts WHERE id=?",
            (domain["application"],),
        ).fetchone()
        payload = json.loads(row[0])
        payload["questions"][0].update(
            kind="single_choice",
            options=[{"id": "real", "text": "Original option", "disabled": False}],
        )
        db.execute(
            "UPDATE application_drafts SET payload_json=? WHERE id=?",
            (encode(payload), domain["application"]),
        )
    with pytest.raises(HTTPException):
        answer_edit(
            domain["application"],
            domain["question"],
            AnswerEdit(
                base_version=1,
                text=None,
                selected_option_ids=["invented"],
                done=True,
                user_decided=True,
            ),
            "fake-option",
        )


def test_A11_all_mutations_fork_atomically_and_replay(domain):
    event = submit(domain["application"], Submission(base_version=1), "submit-stable")
    snapshot = one(
        "SELECT payload_json FROM submission_events WHERE id=?", (event["id"],)
    )["payload_json"]
    body = AnswerEdit(
        base_version=1,
        text="Edited by user",
        selected_option_ids=[],
        done=True,
        user_decided=True,
    )
    first = answer_edit(domain["application"], domain["question"], body, "fork-key")
    second = answer_edit(domain["application"], domain["question"], body, "fork-key")
    assert first["id"] == second["id"] != domain["application"]
    assert first["forked_from"] == domain["application"]
    assert (
        get_application(domain["application"])["answers"][0]["text"]
        == "Built Python tools."
    )
    assert get_application(domain["application"])["display_status"] == "submitted"
    assert (
        one("SELECT payload_json FROM submission_events WHERE id=?", (event["id"],))[
            "payload_json"
        ]
        == snapshot
    )
    with pytest.raises(HTTPException):
        answer_edit(
            domain["application"],
            domain["question"],
            AnswerEdit(
                base_version=1,
                text="Different input",
                selected_option_ids=[],
                done=True,
                user_decided=True,
            ),
            "fork-key",
        )


def test_A11_failed_mutation_does_not_create_fork(domain):
    submit(domain["application"], Submission(base_version=1), "submit-before-invalid")
    before = one("SELECT COUNT(*) AS count FROM application_drafts")["count"]
    with pytest.raises(HTTPException):
        delete_question(domain["application"], "missing-question", 1, "delete-missing")
    assert one("SELECT COUNT(*) AS count FROM application_drafts")["count"] == before


def test_A12_frozen_task_inputs_and_budget_resume(domain):
    accepted = enqueue(
        "resume_generate",
        {"job_ids": [domain["job"]], "profile_revision_id": domain["profile"]},
        "frozen-task",
    )
    raw = one("SELECT input_json FROM task_runs WHERE id=?", (accepted["task_id"],))[
        "input_json"
    ]
    with connect() as db:
        db.execute(
            "UPDATE task_runs SET status='cancelled' WHERE id=?", (accepted["task_id"],)
        )
    from app.schemas.domain import ResumeTaskRequest

    first = resume_task(
        accepted["task_id"], ResumeTaskRequest(add_budget=True), "resume-key"
    )
    second = resume_task(
        accepted["task_id"], ResumeTaskRequest(add_budget=True), "resume-key"
    )
    task = one("SELECT * FROM task_runs WHERE id=?", (accepted["task_id"],))
    assert task["attempt_no"] == 2
    assert json.loads(task["checkpoint_json"])["budget_extensions"] == 1
    assert task["input_json"] == raw
    assert json.loads(raw)["frozen_jobs"][0]["latest_snapshot_id"] == domain["snapshot"]


def test_migration_backup_has_referenced_files(domain):
    target = backup_consistent()
    assert (target / "app.sqlite3").exists()
    assert (
        target / "profile" / ("rev_" + domain["profile"]) / "knowledge.json"
    ).exists()
    assert (target / "fixture.pdf").exists()


def test_A06_unsupported_metrics_blocked(domain):
    from app.services.resumes import check_refs

    document = json.loads(encode(domain["document"]))
    document["header"]["full_name"]["text"] = "Improved performance by 93%"
    with pytest.raises(ValueError):
        check_refs(document, domain["profile"])


def test_A09_missing_future_sponsorship_has_no_selection(domain):
    from app.services.applications import validate_proposal

    question = {
        "id": uid(),
        "kind": "single_choice",
        "original_text": "Will you require sponsorship in the future?",
        "required": True,
        "options": [
            {"id": "yes", "text": "Yes", "disabled": False},
            {"id": "no", "text": "No", "disabled": False},
        ],
        "option_completeness": "complete",
        "maximum_characters": None,
    }
    facts = {domain["fact"]: {"field": "sponsorship_now_required", "value": False}}
    proposed = {
        "question_id": question["id"],
        "text": None,
        "selected_option_ids": ["no"],
        "recommendation": "fact_based",
        "rationale": "Current fact only",
        "fact_ids": [domain["fact"]],
    }
    result = validate_proposal(question, proposed, facts, {"rules": []})
    assert result["state"] == "needs_confirmation"
    assert result["selected_option_ids"] == []


def test_work_publication_and_state_colors(domain):
    from app.services.work import (
        current_work,
        work_status,
        publish,
        PublicationInput,
        completed,
        new_work,
    )

    work = current_work()
    task = enqueue(
        "resume_generate",
        {"job_ids": [domain["job"]], "profile_revision_id": domain["profile"]},
        "node-fixture",
    )
    # Associate the prebuilt material with this work's generation operation.
    with connect() as db:
        db.execute(
            "UPDATE resume_versions SET operation_key=?,created_at=? WHERE id=?",
            (task["task_id"] + ":" + domain["job"], now(), domain["resume"]),
        )
    before = work_status()
    assert before["steps"][3]["state"] == "completed"
    assert before["steps"][4]["state"] == "active"
    body = PublicationInput(resume_id=domain["resume"], confirmed=True)
    first = publish(body, "publish-stable")
    second = publish(body, "publish-stable")
    assert first["id"] == second["id"]
    assert work_status()["steps"][4]["state"] == "completed"
    assert completed()[0]["snapshot"]["resume"]["id"] == domain["resume"]
    assert get_application(domain["application"])["display_status"] != "submitted"
    new_work()
    assert work_status()["counts"]["published"] == 0
    assert completed()[0]["snapshot"]["resume"]["id"] == domain["resume"]


def test_A11_historical_pdf_stays_downloadable_after_reexport_pointer_changes(domain):
    from app.main import download
    from app.services.work import publish, PublicationInput

    artifact = one(
        "SELECT pdf_artifact_id FROM resume_versions WHERE id=?", (domain["resume"],)
    )["pdf_artifact_id"]
    publish(
        PublicationInput(resume_id=domain["resume"], confirmed=True), "historical-pdf"
    )
    with connect() as db:
        db.execute(
            "UPDATE resume_versions SET pdf_artifact_id=NULL,review_status='blocked' WHERE id=?",
            (domain["resume"],),
        )
    assert download(artifact).status_code == 200
