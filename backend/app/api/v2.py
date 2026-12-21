"""Authenticated V2 API. All paths inherit account_scope and CSRF from main."""

import json

from app.repositories.db import connect, digest, encode, uid
from app.schemas import v2 as schema
from app.services import flow_v2 as flow
from app.services import profile_v2 as profiles
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse

router = APIRouter(prefix="/api/v2", tags=["V2"])


def mutate(key, phase, payload, action):
    if not key or len(key) > 300:
        raise HTTPException(422, "需要有效的 Idempotency-Key")
    hashed = digest([phase, payload])
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT * FROM v2_operations WHERE operation_key=?", (key,)
        ).fetchone()
        if existing:
            if existing["payload_hash"] != hashed:
                raise HTTPException(409, "同一操作标识不能用于不同内容")
            return json.loads(existing["response_json"])
        result = action(db)
        db.execute(
            "INSERT INTO v2_operations VALUES (?,?,?,?,?,?)",
            (key, hashed, result.get("task_id"), phase, "saved", encode(result)),
        )
        return result


@router.get("/profile", response_model=schema.ProfileView)
def get_profile():
    with connect() as db:
        return profiles.profile_view(db)


@router.put("/profile", response_model=schema.ProfileView)
def save_profile(
    body: schema.ProfileSave, key: str | None = Header(None, alias="Idempotency-Key")
):
    return mutate(
        key, "profile", body.model_dump(), lambda db: profiles.save_profile(db, body)
    )


@router.post("/profile/imports", status_code=202, response_model=schema.TaskAccepted)
def import_profile(
    body: schema.ImportInput, key: str | None = Header(None, alias="Idempotency-Key")
):
    def action(db):
        if body.artifact_id:
            flow.require(
                db.execute(
                    "SELECT id FROM artifacts WHERE id=? AND kind='import_source'",
                    (body.artifact_id,),
                ).fetchone()
            )
        previous = db.execute(
            "SELECT id FROM task_runs WHERE kind='profile_import' AND json_extract(input_json,'$.flow_version')=2 AND status IN ('queued','running') LIMIT 1"
        ).fetchone()
        if previous:
            raise HTTPException(409, "已有资料导入正在处理，请等待完成")
        task_id = flow.enqueue(db, "import", uid(), body.model_dump())
        return {"task_id": task_id, "status": "queued"}

    return mutate(key, "import", body.model_dump(), action)


@router.get("/preferences", response_model=schema.PreferencesView)
def get_preferences():
    with connect() as db:
        return profiles.preferences_view(db)


@router.put("/preferences", response_model=schema.PreferencesView)
def save_preferences(
    body: schema.PreferencesSave,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    return mutate(
        key,
        "preferences",
        body.model_dump(),
        lambda db: profiles.save_preferences(db, body),
    )


@router.post("/work/new", response_model=schema.Confirmed)
def new_work(
    body: schema.NewWork, key: str | None = Header(None, alias="Idempotency-Key")
):
    def action(db):
        result = flow.new_work(db, body.replace_active)
        return dict(result, queue_id="")

    return mutate(key, "new_work", body.model_dump(), action)


@router.get("/work/status", response_model=schema.WorkStatus)
def work_status():
    with connect() as db:
        return flow.work_status(db)


@router.post("/searches", status_code=202, response_model=schema.SearchAccepted)
def start_search(
    body: schema.StartSearch,
    key: str | None = Header(None, alias="Idempotency-Key"),
    ui_language: str = Header("zh", alias="X-UI-Language"),
):
    language = "en" if ui_language == "en" else "zh"
    return mutate(
        key, "start_search", body.model_dump(),
        lambda db: flow.start_search(db, body, language),
    )


@router.get("/searches/{search_id}", response_model=schema.SearchView)
def get_search(search_id: str):
    with connect() as db:
        return flow.search_view(db, search_id)


@router.put("/searches/{search_id}/selection", response_model=schema.SearchView)
def selection(
    search_id: str,
    body: schema.Selection,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    return mutate(
        key,
        "selection:" + search_id,
        body.model_dump(),
        lambda db: flow.select(db, search_id, body),
    )


@router.post("/searches/{search_id}/confirm", response_model=schema.Confirmed)
def confirm(
    search_id: str,
    body: schema.Selection,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    return mutate(
        key,
        "confirm:" + search_id,
        body.model_dump(),
        lambda db: flow.select(db, search_id, body, True),
    )


@router.get("/work/{work_id}/resumes", response_model=schema.QueueView)
def resumes(work_id: str):
    with connect() as db:
        return flow.queue_view(db, work_id)


@router.put("/resume-items/{item_id}/draft", response_model=schema.ResumeItemView)
def draft(
    item_id: str,
    body: schema.AnswersInput,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    return mutate(
        key,
        "draft:" + item_id,
        body.model_dump(),
        lambda db: flow.answers(db, item_id, body),
    )


@router.post("/resume-items/{item_id}/answers", response_model=schema.ResumeItemView)
def answers(
    item_id: str,
    body: schema.AnswersInput,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    return mutate(
        key,
        "answers:" + item_id,
        body.model_dump(),
        lambda db: flow.answers(db, item_id, body, True),
    )


@router.get("/tasks/{task_id}", response_model=schema.TaskView)
def task(task_id: str):
    with connect() as db:
        return flow.task_view(db, task_id)


@router.post("/tasks/{task_id}/resume", response_model=schema.TaskAccepted)
def resume_task(
    task_id: str,
    body: schema.ResumeInput,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    return mutate(
        key,
        "resume:" + task_id,
        body.model_dump(),
        lambda db: flow.resume_task(db, task_id, body),
    )


@router.get("/completed", response_model=list[schema.CompletedGroup])
def completed():
    with connect() as db:
        return flow.completed(db)


@router.get("/artifacts/{artifact_id}/download", response_class=FileResponse)
def download(artifact_id: str):
    with connect() as db:
        flow.require(
            db.execute(
                "SELECT id FROM v2_resume_items WHERE artifact_id=? AND status='ready'",
                (artifact_id,),
            ).fetchone()
        )
        artifact, path = flow.verified_file(db, artifact_id)
    return FileResponse(
        path,
        filename=artifact["file_name"],
        media_type="application/pdf",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
