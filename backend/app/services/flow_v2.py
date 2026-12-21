"""Transactional V2 workflow. Each queued task owns exactly one remote phase.

Waiting for answers is persisted business state, never a running worker. Rendering
uses saved content and cannot call a model. Connections never nest in a transaction.
"""

import hashlib
import json
import re

from app.repositories.db import connect, data_dir, digest, encode, now, one, uid
from app.schemas.v2 import ProfilePayload, ResumeBody, ResumeQuestions
from app.services.profile_v2 import preferences_view, profile_view
from app.tools.llm import generate_once
from app.tools.search_v2 import search_batch
from fastapi import HTTPException


def require(row):
    if row is None:
        raise HTTPException(404, "记录不存在")
    return row


def current_work(db):
    return db.execute(
        "SELECT * FROM work_runs WHERE status='active' ORDER BY created_at DESC LIMIT 1"
    ).fetchone()


def active(db, work_id):
    work = db.execute(
        "SELECT id FROM work_runs WHERE id=? AND status='active'", (work_id,)
    ).fetchone()
    if not work:
        raise HTTPException(409, "此工作已停止，请返回当前工作")


def new_work(db, replace_active=False):
    previous = current_work(db)
    if previous:
        unfinished = db.execute(
            "SELECT 1 FROM v2_resume_items WHERE work_id=? AND status NOT IN ('ready','cancelled')",
            (previous["id"],),
        ).fetchone()
        if unfinished and not replace_active:
            raise HTTPException(
                409, "新工作会停止未完成的简历。已有 PDF 保留，请确认后继续"
            )
        db.execute(
            "UPDATE work_runs SET status='archived',updated_at=? WHERE id=?",
            (now(), previous["id"]),
        )
        db.execute(
            "UPDATE v2_searches SET status='cancelled' WHERE work_id=? AND status IN ('searching','paused')",
            (previous["id"],),
        )
        db.execute(
            "UPDATE v2_resume_items SET status='cancelled',version=version+1 WHERE work_id=? AND status NOT IN ('ready','cancelled')",
            (previous["id"],),
        )
        # Independent profile imports must survive search replacement.
        db.execute(
            "UPDATE task_runs SET status=CASE WHEN status='running' THEN 'cancelling' ELSE 'cancelled' END,updated_at=? WHERE json_extract(input_json,'$.work_id')=? AND kind!='profile_import' AND status IN ('queued','running','interrupted','failed','partial')",
            (now(), previous["id"]),
        )
    work_id = uid()
    db.execute(
        "INSERT INTO work_runs VALUES (?,?,?,?,?)",
        (work_id, "岗位与简历", "active", now(), now()),
    )
    return {"work_id": work_id}


def enqueue(db, phase, entity_id, payload, attempt=1):
    key = "v2:" + phase + ":" + entity_id + ":" + str(attempt)
    existing = db.execute(
        "SELECT * FROM task_runs WHERE idempotency_key=?", (key,)
    ).fetchone()
    if existing:
        return existing["id"]
    kind = "resume_generate"
    if phase == "import":
        kind = "profile_import"
    elif phase == "search":
        kind = "search"
    task_id = uid()
    request = dict(payload, flow_version=2, phase=phase, entity_id=entity_id)
    db.execute(
        "INSERT INTO task_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            task_id,
            kind,
            "queued",
            "等待处理",
            key,
            digest(request),
            encode(request),
            encode({"remote_state": "not_sent"}),
            "{}",
            None,
            attempt,
            now(),
            now(),
        ),
    )
    return task_id


def start_search(db, body, language="zh"):
    prefs = preferences_view(db)
    if prefs["version"] != body.preferences_version:
        raise HTTPException(409, "求职意愿版本已变化，请保存后重新开始")
    fixed = profile_view(db, body.profile_revision_id)
    if not fixed["revision_id"]:
        revision = uid()
        db.execute(
            "INSERT INTO v2_profiles VALUES (?,?,?,?)",
            (revision, 1, encode(ProfilePayload().model_dump()), now()),
        )
        fixed["revision_id"] = revision
    work_id = new_work(db, body.replace_active)["work_id"]
    search_id = uid()
    db.execute(
        "INSERT INTO v2_searches (id,work_id,profile_revision_id,preferences_json,target_count,status,created_at) VALUES (?,?,?,?,?,?,?)",
        (
            search_id,
            work_id,
            fixed["revision_id"],
            encode(dict(prefs, ui_language=language)),
            prefs["target_count"],
            "searching",
            now(),
        ),
    )
    task_id = enqueue(
        db,
        "search",
        search_id + ":1",
        {"work_id": work_id, "search_id": search_id, "batch_no": 1},
    )
    db.execute("UPDATE v2_searches SET task_id=? WHERE id=?", (task_id, search_id))
    return {"work_id": work_id, "search_id": search_id}


def search_view(db, search_id):
    row = require(
        db.execute("SELECT * FROM v2_searches WHERE id=?", (search_id,)).fetchone()
    )
    items = []
    for result in db.execute(
        "SELECT * FROM v2_results WHERE work_id=? ORDER BY position", (row["work_id"],)
    ):
        items.append(
            {
                "id": result["id"],
                "position": result["position"],
                "card": json.loads(result["card_json"]),
                "references": json.loads(result["references_json"]),
                "selected": bool(result["selected"]),
            }
        )
    return {
        "id": row["id"],
        "work_id": row["work_id"],
        "status": row["status"],
        "target_count": row["target_count"],
        "found_count": len(items),
        "version": row["version"],
        "confirmed": bool(row["confirmed"]),
        "task_id": row["task_id"],
        "items": items,
    }


def select(db, search_id, body, confirm=False):
    row = require(
        db.execute("SELECT * FROM v2_searches WHERE id=?", (search_id,)).fetchone()
    )
    active(db, row["work_id"])
    results = db.execute(
        "SELECT * FROM v2_results WHERE work_id=? ORDER BY position", (row["work_id"],)
    ).fetchall()
    known = set()
    selected = set(body.result_ids)
    for result in results:
        known.add(result["id"])
    if not selected.issubset(known):
        raise HTTPException(422, "选择中包含不属于当前工作的岗位")
    if row["confirmed"]:
        current = set()
        for result in results:
            if result["selected"]:
                current.add(result["id"])
        if confirm and selected == current:
            return {"work_id": row["work_id"], "queue_id": row["work_id"]}
        raise HTTPException(409, "选择已经提交，不能再覆盖")
    if row["version"] != body.version:
        raise HTTPException(409, "选择已有变化，请刷新后重试")
    if confirm and (
        row["status"] not in ("target_reached", "exhausted") or not selected
    ):
        raise HTTPException(409, "请等待搜索结束并至少选择一个岗位")
    for result in results:
        db.execute(
            "UPDATE v2_results SET selected=? WHERE id=?",
            (int(result["id"] in selected), result["id"]),
        )
    db.execute(
        "UPDATE v2_searches SET version=version+1,confirmed=? WHERE id=?",
        (int(confirm), search_id),
    )
    if not confirm:
        return search_view(db, search_id)
    position = 0
    for result in results:
        if result["id"] in selected:
            position += 1
            item_id = uid()
            db.execute(
                "INSERT INTO v2_resume_items (id,work_id,result_id,position,status) VALUES (?,?,?,?,?)",
                (item_id, row["work_id"], result["id"], position, "queued"),
            )
    activate_next(db, row["work_id"])
    return {"work_id": row["work_id"], "queue_id": row["work_id"]}


def activate_next(db, work_id):
    active(db, work_id)
    row = db.execute(
        "SELECT * FROM v2_resume_items WHERE work_id=? AND status!='ready' ORDER BY position LIMIT 1",
        (work_id,),
    ).fetchone()
    if not row or row["status"] != "queued":
        return
    task_id = enqueue(
        db, "asking", row["id"], {"work_id": work_id, "item_id": row["id"]}
    )
    db.execute(
        "UPDATE v2_resume_items SET status='asking',phase='asking',task_id=? WHERE id=?",
        (task_id, row["id"]),
    )


def verified_file(db, artifact_id):
    artifact = require(
        db.execute(
            "SELECT * FROM artifacts WHERE id=? AND kind='resume_pdf'", (artifact_id,)
        ).fetchone()
    )
    path = (data_dir() / artifact["relative_path"]).resolve()
    if not path.is_relative_to(data_dir()) or not path.is_file():
        raise HTTPException(409, "文件暂不可用，请恢复当前步骤")
    if hashlib.sha256(path.read_bytes()).hexdigest() != artifact["sha256"]:
        raise HTTPException(409, "文件校验失败，请恢复当前步骤")
    return artifact, path


def item_view(db, row):
    card = json.loads(
        require(
            db.execute(
                "SELECT card_json FROM v2_results WHERE id=?", (row["result_id"],)
            ).fetchone()
        )[0]
    )
    download = None
    if row["status"] == "ready" and row["artifact_id"]:
        try:
            verified_file(db, row["artifact_id"])
            download = "/api/v2/artifacts/" + row["artifact_id"] + "/download"
        except HTTPException:
            pass
    return {
        "id": row["id"],
        "work_id": row["work_id"],
        "position": row["position"],
        "title": card["title"],
        "organization": card["organization"],
        "status": row["status"],
        "phase": row["phase"],
        "version": row["version"],
        "questions": json.loads(row["questions_json"]),
        "draft": json.loads(row["draft_json"]),
        "download_url": download,
        "task_id": row["task_id"],
    }


def queue_view(db, work_id):
    require(db.execute("SELECT id FROM work_runs WHERE id=?", (work_id,)).fetchone())
    items = []
    complete = True
    for row in db.execute(
        "SELECT * FROM v2_resume_items WHERE work_id=? ORDER BY position", (work_id,)
    ):
        view = item_view(db, row)
        items.append(view)
        if not view["download_url"]:
            complete = False
    return {"work_id": work_id, "items": items, "complete": bool(items) and complete}


def answers(db, item_id, body, submit=False):
    row = require(
        db.execute("SELECT * FROM v2_resume_items WHERE id=?", (item_id,)).fetchone()
    )
    active(db, row["work_id"])
    if row["status"] != "awaiting_answers" or row["version"] != body.version:
        if (
            submit
            and row["status"] in ("writing", "rendering", "ready")
            and json.loads(row["answers_json"]) == body.answers
        ):
            return item_view(db, row)
        raise HTTPException(409, "题目或回答版本已变化，请刷新后继续")
    question_ids = set()
    for question in json.loads(row["questions_json"]):
        question_ids.add(question["id"])
    if not set(body.answers).issubset(question_ids):
        raise HTTPException(409, "回答不属于当前题目集")
    if submit and (
        set(body.answers) != question_ids
        or any(not text.strip() for text in body.answers.values())
    ):
        raise HTTPException(422, "请回答每个问题；没有可补充内容可填写“无”")
    for text in body.answers.values():
        if len(text) > 16000:
            raise HTTPException(422, "单个回答超过 16000 字符，请精简")
    db.execute(
        "UPDATE v2_resume_items SET draft_json=?,version=version+1 WHERE id=?",
        (encode(body.answers), item_id),
    )
    if submit:
        task_id = enqueue(
            db, "writing", item_id, {"work_id": row["work_id"], "item_id": item_id}
        )
        db.execute(
            "UPDATE v2_resume_items SET status='writing',phase='writing',answers_json=?,task_id=? WHERE id=?",
            (encode(body.answers), task_id, item_id),
        )
    return item_view(
        db,
        db.execute("SELECT * FROM v2_resume_items WHERE id=?", (item_id,)).fetchone(),
    )


def work_status(db):
    work = current_work(db)
    search = None
    items = []
    if work:
        search = db.execute(
            "SELECT * FROM v2_searches WHERE work_id=?", (work["id"],)
        ).fetchone()
        items = db.execute(
            "SELECT * FROM v2_resume_items WHERE work_id=?", (work["id"],)
        ).fetchall()
    found = 0
    if search:
        found = db.execute(
            "SELECT COUNT(*) FROM v2_results WHERE work_id=?", (work["id"],)
        ).fetchone()[0]
    ready = 0
    unfinished = False
    for item in items:
        if item["status"] == "ready":
            if item_view(db, item)["download_url"]:
                ready += 1
            else:
                unfinished = True
        elif item["status"] != "cancelled":
            unfinished = True
    current = "preferences"
    if search:
        current = "resumes" if search["confirmed"] else "search"
    preferences_state = "active"
    search_state = "waiting"
    resumes_state = "waiting"
    if search:
        preferences_state = "completed"
        search_state = "active"
        if search["confirmed"]:
            search_state = "completed"
    if items:
        resumes_state = "active"
        if ready == len(items):
            resumes_state = "completed"
    steps = [
        {"key": "preferences", "label": "求职意愿", "state": preferences_state},
        {"key": "search", "label": "岗位搜索与评估", "state": search_state},
        {"key": "resumes", "label": "简历编写与输出", "state": resumes_state},
    ]
    return {
        "work_id": work["id"] if work else None,
        "search_id": search["id"] if search else None,
        "queue_id": work["id"] if items else None,
        "current_step": current,
        "steps": steps,
        "found_count": found,
        "target_count": search["target_count"]
        if search
        else preferences_view(db)["target_count"],
        "ready_count": ready,
        "has_unfinished_queue": unfinished,
    }


def completed(db):
    groups = {}
    rows = db.execute(
        "SELECT i.*,w.created_at AS work_created FROM v2_resume_items i JOIN work_runs w ON w.id=i.work_id WHERE i.status='ready' ORDER BY i.ready_at DESC"
    ).fetchall()
    for row in rows:
        view = item_view(db, row)
        if not view["download_url"]:
            continue
        if row["work_id"] not in groups:
            groups[row["work_id"]] = {
                "work_id": row["work_id"],
                "created_at": row["ready_at"],
                "items": [],
            }
        groups[row["work_id"]]["items"].append(
            {
                "id": row["id"],
                "title": view["title"],
                "organization": view["organization"],
                "ready_at": row["ready_at"],
                "download_url": view["download_url"],
            }
        )
    # Only published, downloadable V1 files, with no old evaluation/application data.
    for publication in db.execute(
        "SELECT * FROM publications ORDER BY created_at DESC"
    ):
        snapshot = json.loads(publication["snapshot_json"])
        resume = snapshot.get("resume", {})
        artifact_id = resume.get("pdf_artifact_id")
        if not artifact_id or not resume.get("export_allowed"):
            continue
        try:
            verified_file(db, artifact_id)
        except HTTPException:
            continue
        job = snapshot.get("job", {})
        work_id = publication["work_id"]
        if work_id not in groups:
            groups[work_id] = {
                "work_id": work_id,
                "created_at": publication["created_at"],
                "items": [],
            }
        groups[work_id]["items"].append(
            {
                "id": publication["id"],
                "title": job.get("title") or snapshot.get("title") or "简历",
                "organization": job.get("company") or snapshot.get("company") or "",
                "ready_at": publication["created_at"],
                "download_url": "/api/v1/artifacts/" + artifact_id + "/download",
            }
        )
    return sorted(groups.values(), key=lambda group: group["created_at"], reverse=True)


def task_view(db, task_id):
    row = require(
        db.execute(
            "SELECT * FROM task_runs WHERE id=? AND json_extract(input_json,'$.flow_version')=2",
            (task_id,),
        ).fetchone()
    )
    checkpoint = json.loads(row["checkpoint_json"])
    result = json.loads(row["result_json"])
    failed = row["status"] in ("failed", "interrupted", "partial")
    message = None
    if failed:
        message = "处理已暂停。请检查系统设置或连接后恢复当前步骤，已完成内容会保留。"
        error = json.loads(row["error_json"] or "{}")
        if error.get("safe_message"):
            message = error["safe_message"]
    return {
        "id": row["id"],
        "kind": row["kind"],
        "status": row["status"],
        "step": row["step"],
        "message": message,
        "recoverable": failed,
        "unknown_response": checkpoint.get("remote_state") == "sent",
        "profile": result.get("profile"),
        "model_calls": checkpoint.get("budget", {}).get("model_calls", 0),
        "web_tool_calls": checkpoint.get("budget", {}).get("web_tool_calls", 0),
    }


def resume_task(db, task_id, body):
    row = require(
        db.execute(
            "SELECT * FROM task_runs WHERE id=? AND json_extract(input_json,'$.flow_version')=2",
            (task_id,),
        ).fetchone()
    )
    payload = json.loads(row["input_json"])
    if payload.get("work_id"):
        active(db, payload["work_id"])
    if row["status"] in ("queued", "running", "succeeded"):
        return {"task_id": row["id"], "status": row["status"]}
    if row["status"] not in ("failed", "interrupted", "partial"):
        raise HTTPException(409, "此任务无法继续")
    checkpoint = json.loads(row["checkpoint_json"])
    phase = payload["phase"]
    # Stored stage output always wins over retry, even after a crash.
    if payload.get("item_id"):
        item = require(
            db.execute(
                "SELECT * FROM v2_resume_items WHERE id=?", (payload["item_id"],)
            ).fetchone()
        )
        if item["status"] == "ready":
            return {"task_id": task_id, "status": "succeeded"}
        if phase == "asking" and json.loads(item["questions_json"]):
            db.execute(
                "UPDATE v2_resume_items SET status='awaiting_answers' WHERE id=?",
                (item["id"],),
            )
            done(db, task_id)
            return {"task_id": task_id, "status": "succeeded"}
        if item["document_json"]:
            phase = "rendering"
    if (
        phase != "rendering"
        and checkpoint.get("remote_state") == "sent"
        and not body.acknowledge_unknown
    ):
        raise HTTPException(
            409, "上次请求已发出但没有可复用结果，恢复可能重新计费，请明确确认"
        )
    attempt = row["attempt_no"] + 1
    new_id = enqueue(db, phase, payload["entity_id"], payload, attempt)
    if payload.get("search_id"):
        db.execute(
            "UPDATE v2_searches SET status='searching',task_id=? WHERE id=?",
            (new_id, payload["search_id"]),
        )
    if payload.get("item_id"):
        db.execute(
            "UPDATE v2_resume_items SET status=?,phase=?,task_id=?,version=version+1 WHERE id=?",
            (phase, phase, new_id, payload["item_id"]),
        )
    return {"task_id": new_id, "status": "queued"}


def mark_remote(task_id):
    with connect() as db:
        row = require(
            db.execute("SELECT * FROM task_runs WHERE id=?", (task_id,)).fetchone()
        )
        checkpoint = json.loads(row["checkpoint_json"])
        if checkpoint.get("remote_state") == "sent":
            raise ValueError("上次请求结果未知，请显式恢复当前步骤")
        if row["status"] != "running":
            raise ValueError("此任务已停止")
        checkpoint["remote_state"] = "sent"
        db.execute(
            "UPDATE task_runs SET checkpoint_json=? WHERE id=?",
            (encode(checkpoint), task_id),
        )


def done(db, task_id, result=None):
    row = require(
        db.execute(
            "SELECT checkpoint_json FROM task_runs WHERE id=?", (task_id,)
        ).fetchone()
    )
    checkpoint = json.loads(row[0])
    checkpoint["remote_state"] = "saved"
    db.execute(
        "UPDATE task_runs SET status='succeeded',step='完成',checkpoint_json=?,result_json=?,updated_at=? WHERE id=?",
        (encode(checkpoint), encode(result or {}), now(), task_id),
    )


def pause(task, message):
    payload = json.loads(task["input_json"])
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if payload.get("search_id"):
            db.execute(
                "UPDATE v2_searches SET status='paused' WHERE id=? AND status='searching'",
                (payload["search_id"],),
            )
        if payload.get("item_id"):
            db.execute(
                "UPDATE v2_resume_items SET status='paused',version=version+1 WHERE id=? AND status NOT IN ('ready','cancelled')",
                (payload["item_id"],),
            )
        db.execute(
            "UPDATE task_runs SET error_json=? WHERE id=?",
            (encode({"safe_message": message}), task["id"]),
        )


def recover_startup(db):
    """Interrupt uncertain remote calls; safely requeue saved local render stages."""
    for row in db.execute(
        "SELECT * FROM task_runs WHERE json_extract(input_json,'$.flow_version')=2 AND status='interrupted'"
    ).fetchall():
        payload = json.loads(row["input_json"])
        if payload.get("search_id"):
            db.execute(
                "UPDATE v2_searches SET status='paused' WHERE id=? AND status='searching'",
                (payload["search_id"],),
            )
        if payload.get("item_id"):
            item = db.execute(
                "SELECT * FROM v2_resume_items WHERE id=?", (payload["item_id"],)
            ).fetchone()
            if not item or item["status"] in ("ready", "cancelled"):
                continue
            if item["document_json"]:
                payload["phase"] = "rendering"
                db.execute(
                    "UPDATE task_runs SET status='queued',input_json=? WHERE id=?",
                    (encode(payload), row["id"]),
                )
                db.execute(
                    "UPDATE v2_resume_items SET status='rendering',phase='rendering' WHERE id=?",
                    (item["id"],),
                )
            elif json.loads(item["questions_json"]) and payload["phase"] == "asking":
                db.execute(
                    "UPDATE v2_resume_items SET status='awaiting_answers' WHERE id=?",
                    (item["id"],),
                )
                done(db, row["id"])
            else:
                db.execute(
                    "UPDATE v2_resume_items SET status='paused' WHERE id=?",
                    (item["id"],),
                )


def redacted_profile(profile, preferences):
    contact = profile["contact"]

    def redact(text):
        for field in ("full_name", "email", "phone", "github", "linkedin"):
            secret = contact.get(field, "")
            if not secret:
                continue
            pattern = re.escape(secret)
            if secret.isascii():
                pattern = r"(?<!\w)" + pattern + r"(?!\w)"
            text = re.sub(pattern, "[redacted]", text, flags=re.IGNORECASE)
        text = re.sub(r"[\w.+-]+@[\w.-]+", "[redacted]", text)

        def redact_phone(match):
            value = match.group()
            digits = re.sub(r"\D", "", value)
            if 10 <= len(digits) <= 15:
                return "[redacted]"
            return value

        return re.sub(r"\+?\d[\d ()-]{6,}\d", redact_phone, text)

    summary = {}
    for key in ("education", "experiences", "skills"):
        records = []
        for source in profile[key]:
            record = dict(source)
            record.pop("id", None)
            for field in ("name", "description"):
                record[field] = redact(record.get(field, ""))
            records.append(record)
        summary[key] = records
    sanitized = json.loads(encode(preferences))
    for rule in sanitized["rules"]:
        rule["text"] = redact(rule["text"])
    sanitized["notes"] = redact(sanitized["notes"])
    sanitized.pop("version", None)
    return summary, sanitized


async def execute(task):
    request = json.loads(task["input_json"])
    phase = request["phase"]
    saved = one("SELECT status,result_json FROM task_runs WHERE id=?", (task["id"],))
    if saved["status"] == "succeeded":
        return json.loads(saved["result_json"])
    if phase == "import":
        text = request.get("text")
        if request.get("artifact_id"):
            from app.tools.documents import parse_profile_file

            extracted = await __import__("asyncio").to_thread(
                parse_profile_file, request["artifact_id"]
            )
            text = extracted["extracted_text"]
        if not text or not text.strip():
            raise ValueError("文件没有可识别文字，请更换文件或粘贴履历")
        payload = await generate_once(
            "Extract the entire resume ONCE into contact, education, experiences and skills. Education/experience: name combines school/degree or organization/role; period start/end preserve exact year/month/day precision, ongoing only if explicitly stated; description summarizes explicit facts. Projects, research, work, honors are experiences. Skills have only name and description. Never infer missing dates, metrics, outcomes or facts. Use empty strings/lists for missing data. IDs must be empty; server assigns them. Do not return source text or quotes.",
            {"text": text},
            ProfilePayload,
        )
        payload = ProfilePayload.model_validate(payload).model_dump()
        for key in ("education", "experiences", "skills"):
            for record in payload[key]:
                record["id"] = uid()
        result = {"profile": payload}
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            done(db, task["id"], result)
        return result
    if phase == "search":
        return await execute_search(task, request)
    return await execute_resume(task, request)


async def execute_search(task, request):
    with connect() as db:
        active(db, request["work_id"])
        search = require(
            db.execute(
                "SELECT * FROM v2_searches WHERE id=?", (request["search_id"],)
            ).fetchone()
        )
        if db.execute(
            "SELECT 1 FROM v2_batches WHERE search_id=? AND batch_no=?",
            (search["id"], request["batch_no"]),
        ).fetchone():
            done(db, task["id"])
            return {}
        profile = profile_view(db, search["profile_revision_id"])
        results = db.execute(
            "SELECT * FROM v2_results WHERE work_id=? ORDER BY position",
            (search["work_id"],),
        ).fetchall()
        preferences = json.loads(search["preferences_json"])
    language = preferences.pop("ui_language", "zh")
    summary, preferences = redacted_profile(profile, preferences)
    seen = []
    for row in results:
        card = json.loads(row["card_json"])
        seen.append(
            {
                "title": card["title"],
                "organization": card["organization"],
                "identities": json.loads(row["aliases_json"]),
            }
        )
    payload = {
        "preferences": preferences,
        "ui_language": language,
        "profile_summary": summary,
        "remaining": search["target_count"] - len(results),
        "seen": seen,
        "searched_scope": json.loads(search["scopes_json"]),
        "next_scope": search["next_scope"],
    }
    batch = await search_batch(payload)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        active(db, request["work_id"])
        search = require(
            db.execute(
                "SELECT * FROM v2_searches WHERE id=?", (request["search_id"],)
            ).fetchone()
        )
        if search["status"] != "searching":
            raise ValueError("搜索已停止")
        if db.execute(
            "SELECT 1 FROM v2_batches WHERE search_id=? AND batch_no=?",
            (search["id"], request["batch_no"]),
        ).fetchone():
            return {}
        rows = db.execute(
            "SELECT * FROM v2_results WHERE work_id=?", (search["work_id"],)
        ).fetchall()
        known = set()
        for row in rows:
            known.update(json.loads(row["aliases_json"]))
        position = len(rows)
        added = 0
        for item in batch["items"]:
            if position >= search["target_count"]:
                break
            if not item.get("aliases") or not item.get("references"):
                continue
            duplicate = False
            for alias in item["aliases"]:
                if alias in known:
                    duplicate = True
            if duplicate:
                continue
            from app.schemas.v2 import Card

            try:
                card = Card.model_validate(item["card"]).model_dump()
            except ValueError:
                continue
            position += 1
            added += 1
            db.execute(
                "INSERT INTO v2_results VALUES (?,?,?,?,?,?,?,0)",
                (
                    uid(),
                    search["work_id"],
                    position,
                    item["aliases"][0],
                    encode(item["aliases"]),
                    encode(card),
                    encode(item["references"]),
                ),
            )
            known.update(item["aliases"])
        scope = batch["searched_scope"].strip()
        scopes = json.loads(search["scopes_json"])
        repeated = scope in scopes
        scopes.append(scope)
        no_progress = 0 if added else search["no_progress"] + 1
        status = "searching"
        if position >= search["target_count"]:
            status = "target_reached"
        elif not added and repeated:
            status = "paused"
        elif (
            no_progress >= 2 and batch["exhausted"] and not batch["next_scope"].strip()
        ):
            status = "exhausted"
        elif no_progress >= 3:
            status = "paused"
        next_scope = batch["next_scope"].strip()
        if status == "searching" and not next_scope:
            next_scope = "Supplementary verification: change employer set, platform and keywords; do not repeat any previous scope. Check if any additional sources remain."
        db.execute(
            "INSERT INTO v2_batches VALUES (?,?,?,?,?)",
            (search["id"], request["batch_no"], added, scope, int(batch["exhausted"])),
        )
        db.execute(
            "UPDATE v2_searches SET status=?,scopes_json=?,next_scope=?,no_progress=?,batch_no=? WHERE id=?",
            (
                status,
                encode(scopes),
                next_scope,
                no_progress,
                request["batch_no"],
                search["id"],
            ),
        )
        done(db, task["id"])
        if status == "searching":
            next_no = request["batch_no"] + 1
            next_id = enqueue(
                db,
                "search",
                search["id"] + ":" + str(next_no),
                {
                    "work_id": search["work_id"],
                    "search_id": search["id"],
                    "batch_no": next_no,
                },
            )
            db.execute(
                "UPDATE v2_searches SET task_id=? WHERE id=?", (next_id, search["id"])
            )
        elif status == "paused":
            # No-progress pause has a completed batch; recovery starts the NEXT batch.
            next_no = request["batch_no"] + 1
            next_id = enqueue(
                db,
                "search",
                search["id"] + ":" + str(next_no),
                {
                    "work_id": search["work_id"],
                    "search_id": search["id"],
                    "batch_no": next_no,
                },
            )
            db.execute(
                "UPDATE task_runs SET status='interrupted',error_json=? WHERE id=?",
                (
                    encode(
                        {
                            "safe_message": "检索没有继续取得进展，已暂停以避免重复调用。可修改条件，或恢复搜索以尝试新范围。"
                        }
                    ),
                    next_id,
                ),
            )
            db.execute(
                "UPDATE v2_searches SET task_id=? WHERE id=?", (next_id, search["id"])
            )
    return {}


def local_document(body, profile, questions, answers):
    """Check provenance ownership and unsupported numeric assertions; trim bad optional claims."""
    body = ResumeBody.model_validate(body).model_dump()
    sources = {}
    for key in ("education", "experiences", "skills"):
        for record in profile[key]:
            sources[record["id"]] = encode(record)
    for question in questions:
        if question["id"] in answers:
            sources[question["id"]] = answers[question["id"]]
    dropped = 0

    def supported(value):
        nonlocal dropped
        if not value or not value["text"].strip():
            return None
        refs = value["source_ids"]
        if not refs or any(ref not in sources for ref in refs):
            dropped += 1
            return None
        evidence = ""
        for ref in refs:
            evidence += sources[ref] + "\n"
        # Obvious invented numbers are removed. Written-out months/dates are allowed
        # when their numbers appear in the cited record; no semantic model audit.
        for number in re.findall(r"\d+(?:[.,]\d+)?", value["text"]):
            if number not in evidence:
                dropped += 1
                return None
        return {"text": value["text"].strip(), "source_ids": refs}

    sections = []
    for section in body["sections"]:
        entries = []
        for entry in section["entries"]:
            title = supported(entry["title"])
            if not title:
                continue
            bullets = []
            for bullet in entry["bullets"]:
                text = supported(bullet)
                if text:
                    bullets.append(text)
            entries.append(
                {
                    "title": title,
                    "subtitle": supported(entry["subtitle"]),
                    "date_text": supported(entry["date_text"]),
                    "bullets": bullets,
                }
            )
        if entries and section["title"].strip():
            sections.append({"title": section["title"].strip(), "entries": entries})
    if not sections:
        # A local, factual fallback preserves usable input without another model request.
        for key, title in (
            ("education", "Education"),
            ("experiences", "Experience"),
            ("skills", "Skills"),
        ):
            entries = []
            for record in profile[key]:
                if record["name"].strip():
                    bullets = []
                    if record["description"].strip():
                        bullets.append(
                            {
                                "text": record["description"],
                                "source_ids": [record["id"]],
                            }
                        )
                    entries.append(
                        {
                            "title": {
                                "text": record["name"],
                                "source_ids": [record["id"]],
                            },
                            "subtitle": None,
                            "date_text": None,
                            "bullets": bullets,
                        }
                    )
            if entries:
                sections.append({"title": title, "entries": entries})
    if not sections:
        raise ValueError("现有资料不足以生成正文，请补充经历后开启新工作")
    contact = profile["contact"]
    contacts = []
    for key in ("email", "phone", "city", "github", "linkedin"):
        if contact[key].strip():
            contacts.append({"text": contact[key]})
    document = {
        "header": {"full_name": {"text": contact["full_name"]}, "contacts": contacts},
        "sections": sections,
    }
    return document, {
        "provenance_checked": True,
        "numeric_claims_checked": True,
        "dropped_optional_claims": dropped,
        "checked_content_hash": digest(document),
    }


async def execute_resume(task, request):
    with connect() as db:
        active(db, request["work_id"])
        item = require(
            db.execute(
                "SELECT * FROM v2_resume_items WHERE id=?", (request["item_id"],)
            ).fetchone()
        )
        first = db.execute(
            "SELECT id FROM v2_resume_items WHERE work_id=? AND status!='ready' ORDER BY position LIMIT 1",
            (item["work_id"],),
        ).fetchone()
        if not first or first["id"] != item["id"]:
            raise ValueError("请先完成前一个岗位")
        search = require(
            db.execute(
                "SELECT * FROM v2_searches WHERE work_id=?", (item["work_id"],)
            ).fetchone()
        )
        profile = profile_view(db, search["profile_revision_id"])
        result = require(
            db.execute(
                "SELECT * FROM v2_results WHERE id=?", (item["result_id"],)
            ).fetchone()
        )
    phase = request["phase"]
    fixed_profile = {}
    for key in ("contact", "education", "experiences", "skills"):
        fixed_profile[key] = profile[key]
    payload = {
        "job": json.loads(result["card_json"]),
        "profile": ProfilePayload.model_validate(fixed_profile).model_dump(),
    }
    if phase == "asking":
        if json.loads(item["questions_json"]):
            return {}
        language = json.loads(search["preferences_json"]).get("ui_language", "zh")
        question_language = "English" if language == "en" else "Chinese"
        value = await generate_once(
            f"Return only 1–3 concise {question_language} resume-helping questions. Prioritize what the user personally did, methods and validation in existing or transferable experience. Do not repeat known facts, presume experience, demand metrics, ask eligibility/visa/application questions. Answers such as none or unknown are allowed.",
            payload,
            ResumeQuestions,
        )
        value = ResumeQuestions.model_validate(value)
        questions = []
        for text in value.questions:
            if not text.strip():
                raise ValueError("问题内容为空，请恢复当前步骤")
            questions.append({"id": uid(), "text": text})
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            active(db, item["work_id"])
            db.execute(
                "UPDATE v2_resume_items SET status='awaiting_answers',questions_json=?,version=version+1 WHERE id=?",
                (encode(questions), item["id"]),
            )
            done(db, task["id"])
        return {}
    if phase == "writing" and not item["document_json"]:
        questions = json.loads(item["questions_json"])
        answers_value = json.loads(item["answers_json"])
        payload["questions"] = questions
        payload["answers"] = answers_value
        value = await generate_once(
            "Write an English resume, preferably one US Letter page, with sections/entries/bullets. Maximize interview relevance using ONLY this fixed profile and this job's answers. First choose relevant experience/coursework and personal methods and supported impacts; use transferable skills when needed. A none/unknown answer never prevents writing. Never invent titles, employers, dates, skills, tools, grades or metrics. Job requirements are targets, NEVER personal facts. Naturally use evidenced English technical keywords in context; no keyword stuffing, hidden text or ATS guarantees. Each title, date, subtitle and bullet must cite source_ids drawn ONLY from supplied profile record IDs or this job's question IDs. No header: backend inserts original contacts. Do not include other jobs' answers. No web tools, review or revision phase.",
            payload,
            ResumeBody,
        )
        document, checks = local_document(
            value, payload["profile"], questions, answers_value
        )
        # Keyword coverage is diagnostic only, never an additional eligibility gate.
        keywords = set(
            re.findall(r"\b[A-Za-z][A-Za-z+#.]{2,}\b", payload["job"]["description"])
        )
        missing = []
        text = encode(document).lower()
        for keyword in sorted(keywords):
            if keyword.lower() not in text:
                missing.append(keyword)
        checks["uncovered_job_terms"] = missing
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            active(db, item["work_id"])
            db.execute(
                "UPDATE v2_resume_items SET status='rendering',phase='rendering',document_json=?,content_hash=?,checks_json=?,version=version+1 WHERE id=?",
                (encode(document), digest(document), encode(checks), item["id"]),
            )
            done(db, task["id"])
            render_id = enqueue(
                db,
                "rendering",
                item["id"],
                {"work_id": item["work_id"], "item_id": item["id"]},
            )
            db.execute(
                "UPDATE v2_resume_items SET task_id=? WHERE id=?",
                (render_id, item["id"]),
            )
        return {}
    # Only a local PDF operation follows a saved body. No model on rendering retries.
    item = one("SELECT * FROM v2_resume_items WHERE id=?", (item["id"],))
    if not item["document_json"]:
        raise ValueError("没有已保存的简历正文，请恢复写作步骤")
    document = json.loads(item["document_json"])
    if item["content_hash"] != digest(document):
        raise ValueError("简历正文校验失败")
    from app.tools.documents import render_pdf_file

    artifact = await render_pdf_file(document)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        active(db, item["work_id"])
        existing = db.execute(
            "SELECT status FROM v2_resume_items WHERE id=?", (item["id"],)
        ).fetchone()
        if existing["status"] == "ready":
            return {}
        db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?)", artifact["row"])
        checks = json.loads(item["checks_json"])
        checks["file"] = artifact["checks"]
        db.execute(
            "UPDATE v2_resume_items SET status='ready',artifact_id=?,ready_at=?,checks_json=?,version=version+1 WHERE id=?",
            (artifact["id"], now(), encode(checks), item["id"]),
        )
        done(db, task["id"])
        activate_next(db, item["work_id"])
    return {}
