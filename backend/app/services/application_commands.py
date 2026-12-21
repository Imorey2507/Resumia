"""One short transaction for validation, optional fork, mutation and idempotent receipt."""

import json
from fastapi import HTTPException
from app.repositories.db import connect, uid, now, encode, digest
from app.services.applications import get_application, derive_status


def active_event(db, application_id):
    active = None
    rows = db.execute(
        "SELECT * FROM submission_events WHERE application_id=? ORDER BY recorded_at,id",
        (application_id,),
    ).fetchall()
    for row in rows:
        if row["action"] == "marked_submitted":
            active = row["id"]
        elif row["supersedes_event_id"] == active:
            active = None
    return active


def command(
    application_id, base_version, operation, key, request, mutate=None, task_kind=None
):
    if not key:
        raise HTTPException(422, "需要 Idempotency-Key")
    request_hash = digest([application_id, operation, request])
    work_id = None
    if task_kind:
        from app.services.work import current_work

        work_id = current_work()["id"]
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        receipt = db.execute(
            "SELECT * FROM task_runs WHERE idempotency_key=?", (key,)
        ).fetchone()
        if receipt:
            if receipt["input_hash"] != request_hash:
                raise HTTPException(409, "幂等键已用于不同输入")
            result = json.loads(receipt["result_json"])
            if task_kind:
                return {
                    "task_id": receipt["id"],
                    "status": receipt["status"],
                    "application_id": json.loads(receipt["input_json"])[
                        "application_id"
                    ],
                }
            target_id = result["application_id"]
        else:
            row = db.execute(
                "SELECT * FROM application_drafts WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "申请草稿不存在")
            if row["version"] != base_version:
                raise HTTPException(409, "DRAFT_CHANGED：草稿已有新版本")
            row = dict(row)
            payload = json.loads(row["payload_json"])
            if mutate:
                mutate(payload, row, db)
            submitted = active_event(db, application_id)
            target_id = uid() if submitted else application_id
            version = 1 if submitted else row["version"]
            if submitted:
                payload["forked_from"] = application_id
                db.execute(
                    "INSERT INTO application_drafts VALUES (?,?,?,?,?,?,?,?)",
                    (
                        target_id,
                        row["job_id"],
                        row["resume_version_id"],
                        version,
                        "preparing",
                        encode(payload),
                        now(),
                        now(),
                    ),
                )
            resume = db.execute(
                "SELECT * FROM resume_versions WHERE id=?", (row["resume_version_id"],)
            ).fetchone()
            if not resume or resume["job_id"] != row["job_id"]:
                raise HTTPException(422, "简历必须属于同一岗位")
            status = derive_status(payload, resume)
            if not task_kind:
                db.execute(
                    "UPDATE application_drafts SET payload_json=?,resume_version_id=?,status=?,version=?,updated_at=? WHERE id=?",
                    (
                        encode(payload),
                        row["resume_version_id"],
                        status,
                        version + 1,
                        now(),
                        target_id,
                    ),
                )
            task_id = uid()
            task_input = dict(request, application_id=target_id, base_version=version)
            if task_kind:
                task_input["work_id"] = work_id
                task_input["draft_snapshot"] = {
                    "id": target_id,
                    "job_id": row["job_id"],
                    "resume_version_id": row["resume_version_id"],
                    "version": version,
                    "payload": payload,
                }
            db.execute(
                "INSERT INTO task_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    task_kind or "application_edit",
                    "queued" if task_kind else "succeeded",
                    "等待执行" if task_kind else "完成",
                    key,
                    request_hash,
                    encode(task_input),
                    encode({"completed_items": []}),
                    encode({"application_id": target_id}),
                    None,
                    1,
                    now(),
                    now(),
                ),
            )
            if task_kind:
                return {
                    "task_id": task_id,
                    "status": "queued",
                    "application_id": target_id,
                    "forked_from": application_id if submitted else None,
                }
    return get_application(target_id)


def validate_answer(question, body):
    allowed = []
    for option in question["options"]:
        if not option["disabled"]:
            allowed.append(option["id"])
    if len(set(body["selected_option_ids"])) != len(body["selected_option_ids"]):
        raise HTTPException(422, "不能重复选择同一选项")
    for selected in body["selected_option_ids"]:
        if selected not in allowed:
            raise HTTPException(422, "选项必须来自原始启用选项")
    maximum = question.get("max_select")
    minimum = question.get("min_select")
    if question["kind"] in ("single_choice", "select"):
        maximum = 1
    if maximum is not None and len(body["selected_option_ids"]) > maximum:
        raise HTTPException(422, "超出可选项数量上限")
    if (
        body["done"]
        and minimum is not None
        and len(body["selected_option_ids"]) < minimum
    ):
        raise HTTPException(422, "未达到选项数量下限")
    limits = question.get("limits")
    text = body.get("text") or ""
    if limits:
        count = len(text.split()) if limits["unit"] == "words" else len(text)
        if count > limits["maximum"]:
            raise HTTPException(422, "答案超出字数限制")
    if (
        question.get("maximum_characters")
        and len(text) > question["maximum_characters"]
    ):
        raise HTTPException(422, "答案超出字符限制")
    if question["kind"] in ("declaration", "upload") and (
        text or body["selected_option_ids"]
    ):
        raise HTTPException(422, "此事项需本人在招聘网站处理")
    if (
        body["done"]
        and question["required"] is not False
        and question["kind"] == "open_text"
        and not text.strip()
    ):
        raise HTTPException(422, "必要文本题不能标记空答案完成")
    if (
        body["done"]
        and question["required"] is not False
        and question["kind"] in ("single_choice", "multi_choice", "select")
        and not body["selected_option_ids"]
    ):
        raise HTTPException(422, "必要选择题尚未选择")
