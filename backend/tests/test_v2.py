"""V2 acceptance at real database/API boundaries with a counted simulated provider."""

import asyncio

import pytest
from app.harness.worker import worker_once
from app.main import app
from app.repositories.db import account_scope, connect, encode, init, one, uid
from app.tools.search_v2 import identity
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    async def idle():
        await asyncio.Event().wait()

    monkeypatch.setattr("app.main.worker", idle)
    with TestClient(app) as client:
        result = client.post(
            "/api/v1/auth/setup",
            json={
                "username": "v2admin",
                "display_name": "Test",
                "password": "test-password-12345",
                "role": "admin",
            },
        ).json()["data"]
        client.headers["X-CSRF-Token"] = result["csrf_token"]
        client.user_id = result["user"]["id"]
        yield client


def write(client, path, body, key=None, method="POST"):
    return client.request(
        method, "/api/v2" + path, json=body, headers={"Idempotency-Key": key or uid()}
    )


def tick(client):
    with account_scope(client.user_id):
        asyncio.run(worker_once())


def profile(client):
    data = {
        "base_revision_id": None,
        "contact": {"full_name": "Test Person", "email": "test@example.com"},
        "education": [],
        "experiences": [
            {
                "name": "Python project",
                "description": "Built Python tools.",
                "period": {"start": "2026-06", "end": "", "ongoing": True},
            }
        ],
        "skills": [{"name": "Python", "description": "Automation"}],
    }
    response = write(client, "/profile", data, method="PUT")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def start(client, target=4):
    p = profile(client)
    response = write(
        client,
        "/preferences",
        {
            "base_version": 0,
            "target_count": target,
            "rules": [
                {
                    "field": "location",
                    "mode": "preference",
                    "text": "加州，靠近 Davis 更好",
                }
            ],
            "notes": "也考虑小公司\n保持换行",
        },
        method="PUT",
    )
    assert response.status_code == 200, response.text
    response = write(
        client,
        "/searches",
        {"profile_revision_id": p["revision_id"], "preferences_version": 1},
    )
    assert response.status_code == 202, response.text
    return response.json()["data"]


def item(number, alias=None):
    return {
        "card": {
            "grade": "A",
            "title": "Test Intern " + str(number),
            "organization": "Example Co",
            "description": "Python automation in Davis.",
            "reason": "匹配地区偏好",
        },
        "references": [
            {"url": "https://example.org/jobs/" + str(number), "title": "Job detail"}
        ],
        "aliases": [alias or "job:" + str(number)],
    }


def test_profile_preferences_conflict_and_precision(client):
    saved = profile(client)
    assert saved["experiences"][0]["period"]["start"] == "2026-06"
    assert saved["experiences"][0]["period"]["ongoing"]
    old_id = saved["experiences"][0]["id"]
    data = dict(saved)
    for key in ("revision_id", "revision_no", "import_task_id"):
        data.pop(key)
    data["base_revision_id"] = saved["revision_id"]
    data["experiences"][0]["description"] = "Edited"
    result = write(client, "/profile", data, method="PUT").json()["data"]
    assert result["experiences"][0]["id"] == old_id
    assert write(client, "/profile", data, method="PUT").status_code == 409
    prefs = {
        "base_version": 0,
        "target_count": 301,
        "rules": [
            {"field": "pay", "mode": "preference", "text": "时薪尽量高"},
            {
                "field": "company_exclusion",
                "mode": "preference",
                "text": "尽量避开 Example",
            },
        ],
        "notes": "中文日期也不解析\n保留换行",
    }
    saved = write(client, "/preferences", prefs, method="PUT").json()["data"]
    assert saved["target_count"] == 301 and saved["employment_type"] is None
    assert saved["notes"] == prefs["notes"]
    assert write(client, "/preferences", prefs, method="PUT").status_code == 409


def test_greenhouse_identity():
    first = "https://job-boards.greenhouse.io/figma/jobs/123?gh_src=a&utm_source=x"
    assert identity(first) == identity(
        "https://boards.greenhouse.io/figma/jobs/123?gh_src=b&gh_jid=123"
    )
    assert identity(first) != identity(
        "https://job-boards.greenhouse.io/figma/jobs/124"
    )
    assert identity("https://careers.example.com/?gh_jid=123") != identity(
        "https://careers.example.com/?gh_jid=124"
    )


def test_three_batches_and_strict_serial_queue(client, monkeypatch):
    from app.services import flow_v2

    calls = []
    batches = [[item(1), item(2)], [item(1), item(3)], [item(4), item(5)]]

    async def search(payload):
        calls.append(("search", payload))
        batch = len(calls)
        return {
            "items": batches[batch - 1],
            "exhausted": False,
            "searched_scope": "scope " + str(batch),
            "next_scope": "next " + str(batch),
        }

    monkeypatch.setattr(flow_v2, "search_batch", search)

    def forbidden(*args, **kwargs):
        raise AssertionError("V1 pipeline must not run")

    monkeypatch.setattr("app.services.jobs.assess", forbidden)
    monkeypatch.setattr("app.skills.resume_review.handler.run", forbidden)
    monkeypatch.setattr("app.tools.web_read.read_public", forbidden)
    result = start(client)
    for _ in range(3):
        tick(client)
    view = client.get("/api/v2/searches/" + result["search_id"]).json()["data"]
    assert view["found_count"] == 4 and view["status"] == "target_reached"
    assert len(calls) == 3
    assert [call[1]["remaining"] for call in calls] == [4, 2, 1]
    ids = [row["id"] for row in view["items"]]
    response = write(
        client,
        "/searches/" + view["id"] + "/confirm",
        {"version": view["version"], "result_ids": [ids[2], ids[0]]},
        key="confirm",
    )
    assert response.status_code == 200, response.text
    assert (
        write(
            client,
            "/searches/" + view["id"] + "/confirm",
            {"version": view["version"], "result_ids": [ids[2], ids[0]]},
            key="confirm",
        ).status_code
        == 200
    )
    queue = client.get("/api/v2/work/" + result["work_id"] + "/resumes").json()["data"]
    assert [row["title"] for row in queue["items"]] == [
        "Test Intern 1",
        "Test Intern 3",
    ]
    model_calls = []

    async def model(purpose, payload, schema):
        model_calls.append((schema.__name__, payload))
        if schema.__name__ == "ResumeQuestions":
            return {"questions": ["你亲自做了什么？"]}
        source = payload["profile"]["experiences"][0]["id"]
        return {
            "sections": [
                {
                    "title": "Experience",
                    "entries": [
                        {
                            "title": {"text": "Python project", "source_ids": [source]},
                            "subtitle": None,
                            "date_text": None,
                            "bullets": [
                                {"text": "Built Python tools.", "source_ids": [source]}
                            ],
                        }
                    ],
                }
            ]
        }

    monkeypatch.setattr(flow_v2, "generate_once", model)
    for index in range(2):
        tick(client)
        q = client.get("/api/v2/work/" + result["work_id"] + "/resumes").json()["data"]
        current = q["items"][index]
        assert current["status"] == "awaiting_answers"
        assert len(model_calls) == index * 2 + 1
        answer = {
            "version": current["version"],
            "answers": {current["questions"][0]["id"]: "无"},
        }
        assert (
            write(
                client,
                "/resume-items/" + current["id"] + "/draft",
                answer,
                method="PUT",
            ).status_code
            == 200
        )
        current = client.get("/api/v2/work/" + result["work_id"] + "/resumes").json()[
            "data"
        ]["items"][index]
        answer["version"] = current["version"]
        response = write(
            client,
            "/resume-items/" + current["id"] + "/answers",
            answer,
            key="answer" + str(index),
        )
        assert response.status_code == 200, response.text
        assert (
            write(
                client,
                "/resume-items/" + current["id"] + "/answers",
                answer,
                key="answer" + str(index),
            ).status_code
            == 200
        )
        tick(client)
        tick(client)  # local render, never another model call
        q = client.get("/api/v2/work/" + result["work_id"] + "/resumes").json()["data"]
        assert q["items"][index]["status"] == "ready"
        pdf = client.get(q["items"][index]["download_url"])
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert q["complete"] and len(model_calls) == 4
    assert len(client.get("/api/v2/completed").json()["data"][0]["items"]) == 2
    write(client, "/work/new", {})
    assert client.get(q["items"][0]["download_url"]).status_code == 200


def test_exhaustion_and_connection_pause_preserve_selection(client, monkeypatch):
    from app.services import flow_v2

    calls = []

    async def search(payload):
        calls.append(payload)
        index = len(calls)
        return {
            "items": [item(1), item(2)] if index == 1 else [],
            "exhausted": True,
            "searched_scope": "different scope " + str(index),
            "next_scope": "",
        }

    monkeypatch.setattr(flow_v2, "search_batch", search)
    accepted = start(client, 5)
    tick(client)
    view = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    selected_id = view["items"][0]["id"]
    response = write(
        client,
        "/searches/" + view["id"] + "/selection",
        {"result_ids": [selected_id], "version": view["version"]},
        method="PUT",
    )
    assert response.status_code == 200
    assert (
        write(
            client,
            "/searches/" + view["id"] + "/confirm",
            {
                "result_ids": [selected_id],
                "version": response.json()["data"]["version"],
            },
        ).status_code
        == 409
    )
    tick(client)
    assert (
        client.get("/api/v2/searches/" + view["id"]).json()["data"]["status"]
        == "searching"
    )
    tick(client)
    view = client.get("/api/v2/searches/" + view["id"]).json()["data"]
    assert (
        view["status"] == "exhausted" and view["found_count"] == 2 and len(calls) == 3
    )
    assert view["items"][0]["selected"]
    assert (
        write(
            client,
            "/searches/" + view["id"] + "/confirm",
            {"result_ids": [selected_id], "version": view["version"]},
        ).status_code
        == 200
    )


def test_fault_resume_and_old_task_apis_cannot_repeat_v2(client, monkeypatch):
    from app.services import flow_v2

    counter = []

    async def broken(payload):
        from app.harness.budget import active_task

        flow_v2.mark_remote(active_task.get())
        counter.append(payload)
        raise ValueError("联网暂时中断，请恢复")

    monkeypatch.setattr(flow_v2, "search_batch", broken)
    accepted = start(client)
    tick(client)
    view = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    assert view["status"] == "paused" and view["found_count"] == 0
    task_id = view["task_id"]
    task = client.get("/api/v2/tasks/" + task_id).json()["data"]
    assert task["unknown_response"] and task["recoverable"]
    assert "input" not in task and "checkpoint" not in task
    assert client.get("/api/v1/tasks/" + task_id).status_code == 404
    assert (
        client.post(
            "/api/v1/tasks/" + task_id + "/resume",
            json={},
            headers={"Idempotency-Key": uid()},
        ).status_code
        == 409
    )
    assert write(client, "/tasks/" + task_id + "/resume", {}).status_code == 409
    restored = write(
        client, "/tasks/" + task_id + "/resume", {"acknowledge_unknown": True}
    ).json()["data"]
    assert restored["task_id"] != task_id

    async def repaired(payload):
        counter.append(payload)
        return {
            "items": [item(1), item(2), item(3), item(4)],
            "exhausted": False,
            "searched_scope": "fixed scope",
            "next_scope": "next",
        }

    monkeypatch.setattr(flow_v2, "search_batch", repaired)
    tick(client)
    view = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    assert view["status"] == "target_reached" and len(counter) == 2


def test_render_failure_only_retries_local_stage(client, monkeypatch):
    from app.services import flow_v2
    from app.tools import documents

    async def search(payload):
        return {
            "items": [item(1)],
            "exhausted": False,
            "searched_scope": "one scope",
            "next_scope": "next",
        }

    monkeypatch.setattr(flow_v2, "search_batch", search)
    accepted = start(client, 1)
    tick(client)
    search = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    write(
        client,
        "/searches/" + search["id"] + "/confirm",
        {"version": search["version"], "result_ids": [search["items"][0]["id"]]},
    )
    count = []

    async def model(purpose, payload, schema):
        count.append(schema.__name__)
        if schema.__name__ == "ResumeQuestions":
            return {"questions": ["补充哪些方法？", "怎样验证？", "还有其他经历吗？"]}
        source = payload["profile"]["experiences"][0]["id"]
        return {
            "sections": [
                {
                    "title": "Experience",
                    "entries": [
                        {
                            "title": {"text": "Python project", "source_ids": [source]},
                            "subtitle": None,
                            "date_text": None,
                            "bullets": [
                                {"text": "Built Python tools.", "source_ids": [source]}
                            ],
                        }
                    ],
                }
            ]
        }

    monkeypatch.setattr(flow_v2, "generate_once", model)
    tick(client)
    current = client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()[
        "data"
    ]["items"][0]
    values = {}
    for question in current["questions"]:
        values[question["id"]] = "没有"
    write(
        client,
        "/resume-items/" + current["id"] + "/answers",
        {"version": current["version"], "answers": values},
    )
    tick(client)
    # Restart after the body has committed but before the local PDF task finishes.
    with account_scope(client.user_id):
        with connect() as db:
            render_task = db.execute(
                "SELECT task_id FROM v2_resume_items WHERE id=?", (current["id"],)
            ).fetchone()[0]
            db.execute(
                "UPDATE task_runs SET status='running' WHERE id=?", (render_task,)
            )
        init()
        assert (
            one("SELECT status FROM task_runs WHERE id=?", (render_task,))["status"]
            == "queued"
        )
    original = documents.render_pdf_file

    async def fail(document):
        raise ValueError("PDF 暂未生成，请恢复")

    monkeypatch.setattr(documents, "render_pdf_file", fail)
    tick(client)
    paused = client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()[
        "data"
    ]
    assert not paused["complete"] and paused["items"][0]["status"] == "paused"
    task_id = paused["items"][0]["task_id"]
    assert not client.get("/api/v2/tasks/" + task_id).json()["data"]["unknown_response"]
    restored = write(client, "/tasks/" + task_id + "/resume", {}).json()["data"]
    monkeypatch.setattr(documents, "render_pdf_file", original)
    tick(client)
    queue = client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()[
        "data"
    ]
    assert queue["complete"] and count == ["ResumeQuestions", "ResumeBody"]
    # A second account cannot see any work, item, task or file by guessing its ID.
    created = client.post(
        "/api/v1/users",
        json={
            "username": "other",
            "display_name": "Other",
            "password": "other-password-12345",
            "role": "user",
        },
    )
    assert created.status_code == 201
    with TestClient(app) as other:
        login = other.post(
            "/api/v1/auth/login",
            json={"username": "other", "password": "other-password-12345"},
        ).json()["data"]
        other.headers["X-CSRF-Token"] = login["csrf_token"]
        for path in (
            "/api/v2/work/" + accepted["work_id"] + "/resumes",
            "/api/v2/searches/" + search["id"],
            "/api/v2/tasks/" + restored["task_id"],
            queue["items"][0]["download_url"],
        ):
            assert other.get(path).status_code == 404, path
        assert other.get("/api/v2/completed").json()["data"] == []
        assert (
            write(
                other,
                "/resume-items/" + current["id"] + "/draft",
                {"version": 1, "answers": {}},
                method="PUT",
            ).status_code
            == 404
        )
    artifact_url = queue["items"][0]["download_url"]
    with account_scope(client.user_id):
        artifact_id = artifact_url.split("/")[-2]
        with connect() as db:
            path = db.execute(
                "SELECT relative_path FROM artifacts WHERE id=?", (artifact_id,)
            ).fetchone()[0]
        from app.repositories.db import data_dir

        (data_dir() / path).write_bytes(b"corrupted")
    assert client.get(artifact_url).status_code == 409
    assert not client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()[
        "data"
    ]["complete"]


def test_import_once_empty_zero_and_no_original_leak(client, monkeypatch):
    from app.services import flow_v2

    count = []

    async def model(purpose, payload, schema):
        count.append(payload["text"])
        return {
            "contact": {"full_name": "Taylor"},
            "education": [
                {
                    "name": "School",
                    "period": {"start": "2026", "end": "", "ongoing": True},
                    "description": "",
                }
            ],
            "experiences": [],
            "skills": [],
        }

    monkeypatch.setattr(flow_v2, "generate_once", model)
    assert write(client, "/profile/imports", {"text": "   "}).status_code == 422
    assert not count
    response = write(
        client, "/profile/imports", {"text": "Private resume source"}, key="import"
    )
    task_id = response.json()["data"]["task_id"]
    assert (
        write(
            client, "/profile/imports", {"text": "Private resume source"}, key="import"
        ).json()["data"]["task_id"]
        == task_id
    )
    tick(client)
    response = client.get("/api/v2/tasks/" + task_id)
    assert (
        response.json()["data"]["profile"]["education"][0]["period"]["start"] == "2026"
    )
    assert len(count) == 1 and "Private resume source" not in response.text
    assert client.get("/api/v2/profile").json()["data"]["import_task_id"] == task_id
    assert "quote" not in response.text and "input_json" not in response.text
    with account_scope(client.user_id):
        init()
    tick(client)
    assert len(count) == 1


def test_replacement_does_not_cancel_profile_import(client, monkeypatch):
    accepted = start(client)
    imported = write(client, "/profile/imports", {"text": "Independent resume"}).json()[
        "data"
    ]["task_id"]
    write(client, "/work/new", {})
    with account_scope(client.user_id):
        assert (
            one("SELECT status FROM task_runs WHERE id=?", (imported,))["status"]
            == "queued"
        )
        search = one(
            "SELECT status FROM v2_searches WHERE id=?", (accepted["search_id"],)
        )
        assert search["status"] == "cancelled"


def test_retired_production_routes(client):
    for path in (
        "/api/v1/jobs",
        "/api/v1/candidates",
        "/api/v1/searches/old",
        "/api/v1/work/completed",
    ):
        assert client.get(path).status_code == 410
    assert (
        client.post("/api/v1/applications/anything/submissions", json={}).status_code
        == 410
    )
    assert client.post("/api/v1/work/publications", json={}).status_code == 410


def test_startup_reuses_saved_output_and_pauses_unknown_model_result(
    client, monkeypatch
):
    from app.services import flow_v2

    async def search(payload):
        return {
            "items": [item(1)],
            "exhausted": False,
            "searched_scope": "scope",
            "next_scope": "next",
        }

    monkeypatch.setattr(flow_v2, "search_batch", search)
    accepted = start(client, 1)
    tick(client)
    view = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    write(
        client,
        "/searches/" + view["id"] + "/confirm",
        {"version": view["version"], "result_ids": [view["items"][0]["id"]]},
    )
    row = client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()["data"][
        "items"
    ][0]
    with account_scope(client.user_id):
        with connect() as db:
            db.execute(
                "UPDATE task_runs SET status='running',checkpoint_json=? WHERE id=?",
                (encode({"remote_state": "sent"}), row["task_id"]),
            )
        init()
    task = client.get("/api/v2/tasks/" + row["task_id"]).json()["data"]
    assert task["recoverable"] and task["unknown_response"]
    assert (
        client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()["data"][
            "items"
        ][0]["status"]
        == "paused"
    )
    # Simulate a persisted question set discovered on recovery. No remote call needed.
    with account_scope(client.user_id):
        with connect() as db:
            db.execute(
                "UPDATE v2_resume_items SET questions_json=? WHERE id=?",
                (encode([{"id": uid(), "text": "已保存的问题"}]), row["id"]),
            )
            db.execute(
                "UPDATE task_runs SET status='running' WHERE id=?", (row["task_id"],)
            )
        init()
    row = client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()["data"][
        "items"
    ][0]
    assert row["status"] == "awaiting_answers"
    assert (
        client.get("/api/v2/tasks/" + row["task_id"]).json()["data"]["status"]
        == "succeeded"
    )
    with account_scope(client.user_id):
        assert (
            one(
                "SELECT COUNT(*) AS count FROM task_runs WHERE json_extract(input_json,'$.phase')='asking'"
            )["count"]
            == 1
        )


def test_cross_tab_version_conflicts_and_locked_selection(client, monkeypatch):
    from app.services import flow_v2

    async def search(payload):
        return {
            "items": [item(1), item(2)],
            "exhausted": False,
            "searched_scope": "scope",
            "next_scope": "next",
        }

    monkeypatch.setattr(flow_v2, "search_batch", search)
    accepted = start(client, 2)
    tick(client)
    view = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    first, second = view["items"]
    saved = write(
        client,
        "/searches/" + view["id"] + "/selection",
        {"version": view["version"], "result_ids": [first["id"]]},
        method="PUT",
    ).json()["data"]
    assert (
        write(
            client,
            "/searches/" + view["id"] + "/selection",
            {"version": view["version"], "result_ids": [second["id"]]},
            method="PUT",
        ).status_code
        == 409
    )
    assert (
        write(
            client,
            "/searches/" + view["id"] + "/confirm",
            {"version": saved["version"], "result_ids": [first["id"]]},
        ).status_code
        == 200
    )
    assert (
        write(
            client,
            "/searches/" + view["id"] + "/selection",
            {"version": saved["version"], "result_ids": [second["id"]]},
            method="PUT",
        ).status_code
        == 409
    )
    assert write(client, "/work/new", {}).status_code == 409
    assert write(client, "/work/new", {"replace_active": True}).status_code == 200


def test_search_redacts_contacts_without_changing_natural_dates():
    from app.schemas.v2 import ProfilePayload
    from app.services.flow_v2 import redacted_profile

    data = ProfilePayload.model_validate(
        {
            "contact": {
                "full_name": "Li",
                "email": "private@example.org",
                "phone": "5305551234",
            },
            "experiences": [
                {
                    "name": "California project",
                    "description": "Contact Li, private@example.org, 5305551234, and someone@example.org.",
                }
            ],
        }
    ).model_dump()
    preferences = {
        "version": 2,
        "rules": [
            {
                "field": "start_date",
                "mode": "hard",
                "text": "2027-06-11 之后，加州 California",
            }
        ],
        "notes": "电话 415-555-1234",
    }
    profile, criteria = redacted_profile(data, preferences)
    text = encode([profile, criteria])
    assert "California" in text and "2027-06-11" in text
    assert (
        "private@example.org" not in text
        and "5305551234" not in text
        and "415-555-1234" not in text
    )


def test_awaiting_answers_releases_worker_for_another_account(client, monkeypatch):
    from app.services import flow_v2

    async def search(payload):
        return {
            "items": [item(1)],
            "exhausted": False,
            "searched_scope": "scope",
            "next_scope": "next",
        }

    async def model(purpose, payload, schema):
        return {"questions": ["做过什么？"]}

    monkeypatch.setattr(flow_v2, "search_batch", search)
    monkeypatch.setattr(flow_v2, "generate_once", model)
    accepted = start(client, 1)
    tick(client)
    view = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    write(
        client,
        "/searches/" + view["id"] + "/confirm",
        {"version": view["version"], "result_ids": [view["items"][0]["id"]]},
    )
    tick(client)
    queue = client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()[
        "data"
    ]
    assert queue["items"][0]["status"] == "awaiting_answers"
    client.post(
        "/api/v1/users",
        json={
            "username": "second",
            "display_name": "Second",
            "password": "second-password-12345",
            "role": "user",
        },
    )
    with TestClient(app) as other:
        session = other.post(
            "/api/v1/auth/login",
            json={"username": "second", "password": "second-password-12345"},
        ).json()["data"]
        other.headers["X-CSRF-Token"] = session["csrf_token"]
        other.user_id = session["user"]["id"]
        second = start(other, 1)
        tick(other)
        assert (
            other.get("/api/v2/searches/" + second["search_id"]).json()["data"][
                "status"
            ]
            == "target_reached"
        )
    assert (
        client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()["data"][
            "items"
        ][0]["status"]
        == "awaiting_answers"
    )


@pytest.mark.parametrize("language", ["en", "zh"])
def test_work_language_for_search_and_questions(client, monkeypatch, language):
    from app.services import flow_v2

    async def search(payload):
        assert payload["ui_language"] == language
        return {
            "items": [item(1)],
            "exhausted": False,
            "searched_scope": "scope 1",
            "next_scope": "",
        }

    expected = "English" if language == "en" else "Chinese"
    question = "What did you personally do?" if language == "en" else "你亲自做了什么？"

    async def model(purpose, payload, schema):
        assert expected + " resume-helping questions" in purpose
        return {"questions": [question]}

    monkeypatch.setattr(flow_v2, "search_batch", search)
    monkeypatch.setattr(flow_v2, "generate_once", model)
    client.headers["X-UI-Language"] = language
    accepted = start(client, target=1)
    tick(client)
    view = client.get("/api/v2/searches/" + accepted["search_id"]).json()["data"]
    assert view["found_count"] == 1
    # A later login with a different language does not change an existing work.
    client.headers["X-UI-Language"] = "zh" if language == "en" else "en"
    selected = write(
        client,
        "/searches/" + accepted["search_id"] + "/confirm",
        {"version": view["version"], "result_ids": [view["items"][0]["id"]]},
    )
    assert selected.status_code == 200
    tick(client)
    queue = client.get("/api/v2/work/" + accepted["work_id"] + "/resumes").json()["data"]
    assert queue["items"][0]["status"] == "awaiting_answers"
    assert queue["items"][0]["questions"][0]["text"] == question
