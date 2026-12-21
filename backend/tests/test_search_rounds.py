"""New searches replace the current round; history and completed artifacts survive."""

import asyncio
import json

import pytest
from fastapi import HTTPException

from test_acceptance import domain
from app.main import (
    start_search,
    jobs,
    candidates,
    search_history,
    search_candidates,
    tasks,
    resume_task,
)
from app.schemas.domain import SearchRequest, ResumeTaskRequest
from app.repositories.db import connect, one, now, uid, encode, init
from app.services.work import current_work, work_status


def request(domain):
    return SearchRequest.model_validate(
        {
            "profile_revision_id": domain["profile"],
            "criteria": {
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
                "target_qualified": 1,
                "max_items": 5,
                "max_rounds": 1,
            },
        }
    )


def add_result(domain, task_id, outcome="qualified", suffix="old"):
    job = one("SELECT * FROM jobs WHERE id=?", (domain["job"],))
    with connect() as db:
        db.execute(
            "INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                uid(),
                task_id,
                suffix,
                "https://fixture.invalid/jobs/" + suffix,
                "Fixture",
                "Historical " + suffix,
                outcome,
                encode({"reasons": ["Stored original result"]}),
                domain["job"] if outcome == "qualified" else None,
                job["latest_evaluation_id"] if outcome == "qualified" else None,
                now(),
                now(),
            ),
        )


def test_new_search_clears_current_results_and_preserves_history(domain):
    old = start_search(request(domain), key="round-one")
    add_result(domain, old["task_id"])
    add_result(domain, old["task_id"], "pending", "pending")
    assert len(jobs()) == 1 and len(candidates()) == 1
    with connect() as db:
        db.execute(
            "UPDATE task_runs SET status='succeeded' WHERE id=?", (old["task_id"],)
        )
    old_work = current_work()["id"]
    new = start_search(request(domain), key="round-two")
    assert current_work()["id"] != old_work
    assert (
        one("SELECT status FROM work_runs WHERE id=?", (old_work,))["status"]
        == "archived"
    )
    assert jobs() == [] and candidates() == []
    assert (
        work_status()["counts"]["qualified"] == 0
        and work_status()["counts"]["pending"] == 0
    )
    history = search_history()
    assert [row["id"] for row in history] == [old["task_id"]]
    assert history[0]["counts"] == {"qualified": 1, "pending": 1}
    assert len(search_candidates(old["task_id"])) == 2
    assert [row["id"] for row in tasks()] == [new["task_id"]]
    assert one("SELECT COUNT(*) total FROM jobs")["total"] == 1
    assert one("SELECT COUNT(*) total FROM resume_versions")["total"] == 1


def test_same_http_idempotency_key_does_not_replace_round_twice(domain):
    first = start_search(request(domain), key="same-click")
    work = current_work()["id"]
    again = start_search(request(domain), key="same-click")
    assert again["task_id"] == first["task_id"] and current_work()["id"] == work
    assert (
        one("SELECT status FROM task_runs WHERE id=?", (first["task_id"],))["status"]
        == "queued"
    )
    assert search_history() == []


def test_conflicting_idempotency_key_does_not_cancel_previous_round(domain):
    first = start_search(request(domain), key="fixed-key")
    work = current_work()["id"]
    changed = request(domain)
    changed.criteria.target_qualified = 2
    with pytest.raises(HTTPException) as error:
        start_search(changed, key="fixed-key")
    assert error.value.status_code == 409
    assert current_work()["id"] == work
    assert (
        one("SELECT status FROM task_runs WHERE id=?", (first["task_id"],))["status"]
        == "queued"
    )


def test_previous_queue_is_stopped_and_archived_tasks_cannot_resume(domain):
    old = start_search(request(domain), key="previous")
    start_search(request(domain), key="replacement")
    assert (
        one("SELECT status FROM task_runs WHERE id=?", (old["task_id"],))["status"]
        == "cancelled"
    )
    with pytest.raises(HTTPException, match="历史"):
        resume_task(old["task_id"], ResumeTaskRequest(), key="resume-old")


def test_late_old_results_do_not_leak_into_current_round(domain):
    old = start_search(request(domain), key="old-late")
    start_search(request(domain), key="new-late")
    add_result(domain, old["task_id"])
    add_result(domain, old["task_id"], "pending", "late-pending")
    assert jobs() == [] and candidates() == []
    assert len(search_candidates(old["task_id"])) == 2
    assert search_history()[0]["counts"]["qualified"] == 1


def test_current_round_uses_its_own_evaluation_snapshot(domain):
    old = start_search(request(domain), key="old-evaluation")
    add_result(domain, old["task_id"])
    new = start_search(request(domain), key="new-evaluation")
    add_result(domain, new["task_id"], suffix="current")
    with connect() as db:
        original = db.execute(
            "SELECT * FROM job_evaluations WHERE job_id=?", (domain["job"],)
        ).fetchone()
        copied = list(original)
        copied[0] = uid()
        copied[5] = "different-old-evaluation"
        copied[7] = "P3"
        db.execute("INSERT INTO job_evaluations VALUES (?,?,?,?,?,?,?,?,?,?)", copied)
        db.execute(
            "UPDATE jobs SET latest_evaluation_id=? WHERE id=?",
            (copied[0], domain["job"]),
        )
    assert jobs()[0]["priority"] == "P1"


def test_replacement_interrupts_waiting_model_without_waiting_for_http_timeout(
    domain, monkeypatch
):
    from app.harness.worker import worker_once

    old = start_search(request(domain), key="slow-round")

    async def check():
        entered = asyncio.Event()
        stopped = asyncio.Event()

        async def blocked(task):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        monkeypatch.setattr("app.harness.worker.execute", blocked)
        active = asyncio.create_task(worker_once())
        await asyncio.wait_for(entered.wait(), 1)
        new = start_search(request(domain), key="replace-slow-round")
        await asyncio.wait_for(active, 2)
        assert stopped.is_set()
        assert (
            one("SELECT status FROM task_runs WHERE id=?", (old["task_id"],))["status"]
            == "cancelled"
        )
        assert (
            one("SELECT status FROM task_runs WHERE id=?", (new["task_id"],))["status"]
            == "queued"
        )

    asyncio.run(check())


def test_restart_does_not_turn_superseded_task_into_resumable_interrupted_work(domain):
    old = start_search(request(domain), key="old-crash")
    with connect() as db:
        db.execute(
            "UPDATE task_runs SET status='running' WHERE id=?", (old["task_id"],)
        )
    new = start_search(request(domain), key="new-crash")
    assert (
        one("SELECT status FROM task_runs WHERE id=?", (old["task_id"],))["status"]
        == "cancelling"
    )
    init()
    assert (
        one("SELECT status FROM task_runs WHERE id=?", (old["task_id"],))["status"]
        == "cancelled"
    )
    assert (
        one("SELECT status FROM task_runs WHERE id=?", (new["task_id"],))["status"]
        == "queued"
    )
