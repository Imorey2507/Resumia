import asyncio
import contextlib
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, HTTPException, Header, UploadFile, File, Request
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse
from dotenv import load_dotenv
from app.repositories.db import *
from app.schemas.domain import *
from app.schemas.views import *
from fastapi import Header
from app.services.profiles import profile, save_profile
from app.services.jobs import job_view
from app.services.resumes import resume_view
from app.services.applications import get_application, application_view, verify_version
from app.harness.worker import worker

load_dotenv(ROOT / ".env")


@asynccontextmanager
async def lifespan(app):
    from app.services.identity import initialize_identity, auth_db

    initialize_identity()
    with auth_db() as identity:
        users = identity.execute("SELECT id FROM users").fetchall()
    if not users:
        init()
    for user in users:
        with account_scope(user["id"]):
            init()
    running = asyncio.create_task(worker())
    yield
    running.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await running


from app.api.envelopes import EnvelopeResponse, http_error, validation_error
from fastapi.exceptions import RequestValidationError

app = FastAPI(
    title="Resumia",
    version="2.0",
    lifespan=lifespan,
    default_response_class=EnvelopeResponse,
)
app.add_exception_handler(HTTPException, http_error)
app.add_exception_handler(RequestValidationError, validation_error)


@app.middleware("http")
async def local_only(request: Request, call_next):
    # Local service: reject cross-origin mutation, including malicious remote webpages.
    origin = request.headers.get("origin")
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and origin
        and origin not in os.getenv("APP_ALLOWED_ORIGINS", "").split(",")
        and origin
        not in (
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        )
    ):
        return JSONResponse({"detail": "不允许跨域写入"}, 403)
    public_paths = ("/api/v1/auth/status", "/api/v1/auth/setup", "/api/v1/auth/login")
    if request.url.path in public_paths or not request.url.path.startswith("/api/"):
        return await call_next(request)
    from app.services.identity import lookup_session

    user = lookup_session(request)
    if not user:
        return JSONResponse({"detail": "请先登录", "code": "UNAUTHENTICATED"}, 401)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        import hmac

        if not hmac.compare_digest(
            request.headers.get("X-CSRF-Token", ""), user["csrf"]
        ):
            return JSONResponse(
                {"detail": "会话验证失败，请刷新后重试", "code": "CSRF_INVALID"}, 403
            )
    retired = (
        "/api/v1/jobs",
        "/api/v1/candidates",
        "/api/v1/searches",
        "/api/v1/resumes",
        "/api/v1/applications",
        "/api/v1/work",
        "/api/v1/profile/imports",
        "/api/v1/preferences/parse",
    )
    if any(
        request.url.path == prefix or request.url.path.startswith(prefix + "/")
        for prefix in retired
    ):
        return JSONResponse(
            {"detail": "此旧入口已停用，请使用当前工作中的三步流程"}, 410
        )
    request.state.user = user
    with account_scope(user["id"]):
        response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(ValueError)
async def invalid(request, error):
    return JSONResponse(
        {
            "error": {
                "code": str(error).split("：")[0],
                "message": str(error),
                "retryable": False,
            },
            "request_id": uid(),
        },
        422,
    )


def required(row):
    if row is None:
        raise HTTPException(404, "记录不存在")
    return row


def task_view(row):
    row = required(row)
    if json.loads(row["input_json"]).get("flow_version") == 2:
        raise HTTPException(404, "请使用 V2 任务接口")
    for key in ("input_json", "checkpoint_json", "result_json", "error_json"):
        row[key.removesuffix("_json")] = json.loads(row.pop(key) or "null")
    row["progress"] = {"label": row["step"], "completed": None, "total": None}
    if row["kind"] == "search":
        attempted = row["checkpoint"].get("attempted_sources", [])
        completed = one(
            "SELECT COUNT(*) AS total FROM candidates WHERE task_id=?", (row["id"],)
        )["total"]
        row["progress"].update(
            completed=completed,
            total=row["input"].get("criteria", {}).get("max_items", 50),
            discovered=len(attempted),
            round=row["checkpoint"].get("round_no", 0),
        )
    if row["kind"].startswith("resume_") and row["input"].get("job_ids"):
        row["progress"].update(
            completed=len(row["result"].get("items", [])),
            total=len(row["input"]["job_ids"]),
        )
    return row


def enqueue(kind, payload, key, new_search=False):
    if not key:
        raise HTTPException(422, "需要 Idempotency-Key")
    original_hash = digest([kind, payload])
    from app.services.work import current_work

    payload = dict(payload)
    payload.setdefault("work_id", current_work()["id"])
    if kind in ("resume_generate", "resume_revise") and "frozen_jobs" not in payload:
        frozen = []
        for job_id in payload["job_ids"]:
            row = required(one("SELECT * FROM jobs WHERE id=?", (job_id,)))
            frozen_job = job_view(row)
            if payload.get("parent_id"):
                parent = required(
                    one(
                        "SELECT * FROM resume_versions WHERE id=?",
                        (payload["parent_id"],),
                    )
                )
                frozen_job["latest_snapshot_id"] = parent["job_snapshot_id"]
                frozen_job["snapshot"] = json.loads(
                    required(
                        one(
                            "SELECT payload_json FROM job_snapshots WHERE id=?",
                            (parent["job_snapshot_id"],),
                        )
                    )["payload_json"]
                )
            frozen.append(frozen_job)
        payload["frozen_jobs"] = frozen
    hashed = original_hash
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT * FROM task_runs WHERE idempotency_key=?", (key,)
        ).fetchone()
        if existing:
            if existing["input_hash"] != hashed:
                raise HTTPException(409, "幂等键已用于不同输入")
            return {"task_id": existing["id"], "status": existing["status"]}
        if new_search:
            from app.services.work import replace_work

            payload["work_id"] = replace_work(db, "新的岗位搜索")
        if kind in ("search", "profile_import"):
            active = db.execute(
                "SELECT * FROM task_runs WHERE kind=? AND json_extract(input_json,'$.work_id')=? AND status IN ('queued','running','cancelling') ORDER BY created_at DESC LIMIT 1",
                (kind, payload["work_id"]),
            ).fetchone()
            if active:
                if active["input_hash"] == hashed:
                    return {"task_id": active["id"], "status": active["status"]}
                raise HTTPException(409, "同类任务正在处理中，请等待完成或停止后再开始")
        if kind in (
            "resume_generate",
            "resume_revise",
            "application_prepare",
            "resume_export",
        ):
            duplicate = db.execute(
                "SELECT id,status FROM task_runs WHERE kind=? AND input_hash=? AND json_extract(input_json,'$.work_id')=? AND status IN ('queued','running') LIMIT 1",
                (kind, hashed, payload["work_id"]),
            ).fetchone()
            if duplicate:
                return {"task_id": duplicate["id"], "status": duplicate["status"]}
        task_id = uid()
        db.execute(
            "INSERT INTO task_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                task_id,
                kind,
                "queued",
                "等待执行",
                key,
                hashed,
                encode(payload),
                encode({"completed_items": []}),
                encode({}),
                None,
                1,
                now(),
                now(),
            ),
        )
    return {"task_id": task_id, "status": "queued"}


@app.get("/api/v1/health", response_model=HealthView)
def health():
    from app.services.identity import configuration

    return {
        "database_ok": one("SELECT 1 AS ok")["ok"] == 1,
        "capabilities": {
            "llm": bool(
                configuration()["openai_api_key"] and configuration()["llm_model"]
            ),
            "search": bool(
                configuration()["openai_api_key"] and configuration()["llm_model"]
            ),
            "browser_read": False,
            "mcp": False,
        },
        "demo_mode": False,
    }


@app.get("/api/v1/profile", response_model=ProfileView)
def get_profile():
    return profile()


@app.get("/api/v1/profile/revisions/{revision_id}", response_model=ProfileView)
def get_revision(revision_id: str):
    return profile(revision_id)


@app.post("/api/v1/profile/revisions", status_code=201, response_model=ProfileView)
def post_profile(body: ProfileSave):
    return save_profile(body)


@app.post("/api/v1/profile/imports", status_code=202, response_model=TaskAccepted)
def import_profile(
    body: ProfileImport, key: str | None = Header(None, alias="Idempotency-Key")
):
    if bool(body.text) == bool(body.artifact_id):
        raise ValueError("文本与文件应提供其中一项")
    if body.artifact_id:
        required(one("SELECT id FROM artifacts WHERE id=?", (body.artifact_id,)))
    return enqueue("profile_import", body.model_dump(), key)


@app.post("/api/v1/artifacts/import", status_code=201)
async def upload(file: UploadFile = File(...)):
    import hashlib, zipfile, io

    content = await file.read(10 * 1024 * 1024 + 1)
    if len(content) > 10 * 1024 * 1024:
        raise ValueError("文件超过 10MiB")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix == ".pdf":
        if not content.startswith(b"%PDF-") or file.content_type not in (
            "application/pdf",
            "application/octet-stream",
        ):
            raise ValueError("PDF 格式不匹配")
    elif suffix == ".docx":
        if file.content_type not in (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/octet-stream",
        ):
            raise ValueError("DOCX MIME 类型不匹配")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                size = 0
                for item in archive.infolist():
                    size += item.file_size
                if (
                    size > 30 * 1024 * 1024
                    or "word/document.xml" not in archive.namelist()
                ):
                    raise ValueError("DOCX 格式无效或解压体积过大")
                for name in archive.namelist():
                    if "vbaproject" in name.lower():
                        raise ValueError("不支持含宏的文档")
        except zipfile.BadZipFile:
            raise ValueError("DOCX 文件损坏或并非有效的 Office 文档") from None
    else:
        raise ValueError("仅支持 PDF/DOCX")
    artifact_id = uid()
    folder = data_dir() / "imports" / artifact_id
    folder.mkdir(parents=True)
    path = folder / ("original" + suffix)
    path.write_bytes(content)
    with connect() as db:
        db.execute(
            "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?)",
            (
                artifact_id,
                "import_source",
                str(path.relative_to(data_dir())),
                file.filename,
                file.content_type,
                len(content),
                hashlib.sha256(content).hexdigest(),
                now(),
            ),
        )
    return {
        "artifact_id": artifact_id,
        "file_name": file.filename,
        "size_bytes": len(content),
    }


@app.get("/api/v1/preferences", response_model=PreferencesView)
def preferences():
    row = one("SELECT * FROM preferences WHERE id=1")
    return (
        {"version": row["version"], "criteria": json.loads(row["payload_json"])}
        if row
        else {"version": 0, "criteria": Criteria().model_dump()}
    )


@app.put("/api/v1/preferences", response_model=PreferencesView)
def put_preferences(body: PreferencesSave):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT version FROM preferences WHERE id=1").fetchone()
        version = old["version"] if old else 0
        if body.base_version != version:
            raise HTTPException(409, "默认条件已更新")
        db.execute(
            "INSERT OR REPLACE INTO preferences VALUES (1,?,?,?)",
            (version + 1, encode(body.criteria.model_dump()), now()),
        )
    return preferences()


@app.post("/api/v1/jobs/imports", status_code=202, response_model=TaskAccepted)
def import_job(
    body: ImportJob, key: str | None = Header(None, alias="Idempotency-Key")
):
    profile(body.profile_revision_id)
    if not body.url and not body.jd_text:
        raise ValueError("需要链接或 JD 正文")
    return enqueue("job_import", body.model_dump(), key)


@app.post("/api/v1/searches", status_code=202, response_model=TaskAccepted)
def start_search(
    body: SearchRequest, key: str | None = Header(None, alias="Idempotency-Key")
):
    profile(body.profile_revision_id)
    return enqueue("search", body.model_dump(), key, new_search=True)


@app.get("/api/v1/jobs", response_model=list[JobView])
def jobs(
    include_inactive: bool = False,
    include_submitted: bool = False,
    search_task_id: str | None = None,
    priority: str | None = None,
    offset: int = 0,
    limit: int = 100,
    include_history: bool = False,
):
    from app.services.work import current_work

    work_id = current_work()["id"]
    result = []
    for row in many("SELECT * FROM jobs ORDER BY last_seen_at DESC"):
        if search_task_id or not include_history:
            if search_task_id:
                scope = "c.task_id=?"
                scope_value = search_task_id
            else:
                scope = "json_extract(t.input_json,'$.work_id')=?"
                scope_value = work_id
            candidate = one(
                "SELECT c.* FROM candidates c JOIN task_runs t ON t.id=c.task_id WHERE "
                + scope
                + " AND c.job_id=? AND c.evaluation_id IS NOT NULL ORDER BY c.updated_at DESC,c.rowid DESC LIMIT 1",
                (scope_value, row["id"]),
            )
            if not candidate:
                continue
            evaluation = one(
                "SELECT * FROM job_evaluations WHERE id=?",
                (candidate["evaluation_id"],),
            )
            row["latest_evaluation_id"] = evaluation["id"]
            row["latest_snapshot_id"] = evaluation["job_snapshot_id"]
        value = job_view(row)
        if not include_inactive:
            from datetime import date

            deadline = value.get("snapshot", {}).get("deadline")
            if (
                value.get("snapshot", {}).get("open_status") == "closed"
                or deadline
                and deadline < date.today().isoformat()
            ):
                continue
        if priority and value["priority"] != priority:
            continue
        submitted = False
        for draft in many(
            "SELECT * FROM application_drafts WHERE job_id=?", (row["id"],)
        ):
            if application_view(draft)["display_status"] == "submitted":
                submitted = True
        if (include_inactive or value["eligibility"] == "qualified") and (
            include_submitted or not submitted
        ):
            result.append(value)
    return result[max(offset, 0) : max(offset, 0) + min(max(limit, 1), 100)]


@app.get("/api/v1/jobs/{job_id}", response_model=JobView)
def get_job(job_id: str):
    return job_view(required(one("SELECT * FROM jobs WHERE id=?", (job_id,))))


@app.get("/api/v1/candidates", response_model=list[CandidateView])
def candidates(include_history: bool = False):
    from app.services.jobs import canonical
    from app.tools.web_read import job_detail_url

    result = []
    seen = set()
    from app.services.work import current_work

    if include_history:
        rows = many("SELECT * FROM candidates ORDER BY updated_at DESC, rowid DESC")
    else:
        rows = many(
            "SELECT c.* FROM candidates c JOIN task_runs t ON t.id=c.task_id WHERE json_extract(t.input_json,'$.work_id')=? ORDER BY c.updated_at DESC,c.rowid DESC",
            (current_work()["id"],),
        )
    for row in rows:
        identity = canonical(row["source_url"]) or row["candidate_key"]
        if identity in seen:
            continue
        seen.add(identity)
        if row["outcome"] == "qualified":
            continue
        row["summary"] = json.loads(row.pop("summary_json"))
        if (
            row["outcome"] == "error"
            and row["summary"].get("error_code") == "READ_OR_ASSESS_FAILED"
        ):
            if row["source_url"] and not job_detail_url(row["source_url"]):
                row["outcome"] = "excluded"
                row["summary"] = {
                    "reasons": [
                        "旧搜索来源未被识别为单一岗位详情，未进入评估；这不代表招聘方没有该岗位。"
                    ],
                    "actions": [],
                    "error_code": "NOT_JOB_DETAIL",
                }
            else:
                row["summary"] = {
                    "reasons": [
                        "旧任务未保存具体失败原因；请重新读取与评估以取得准确结果。"
                    ],
                    "actions": ["retry"],
                    "error_code": "LEGACY_FAILURE",
                }
        if row["summary"].get("error_code") in (
            "SOURCE_NOT_FOUND",
            "NOT_JOB_DETAIL",
            "JOB_CLOSED",
        ):
            continue
        result.append(row)
    return result


@app.get("/api/v1/searches/history")
def search_history(offset: int = 0, limit: int = 50):
    from app.services.work import current_work

    current = current_work()["id"]
    result = []
    for row in many(
        "SELECT * FROM task_runs WHERE kind IN ('search','job_import','reevaluate') AND COALESCE(json_extract(input_json,'$.work_id'),'') != ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
        (current, min(max(limit, 1), 100), max(offset, 0)),
    ):
        value = task_view(row)
        counts = {}
        for item in many(
            "SELECT outcome,COUNT(*) total FROM candidates WHERE task_id=? GROUP BY outcome",
            (value["id"],),
        ):
            counts[item["outcome"]] = item["total"]
        value["counts"] = counts
        result.append(value)
    return result


@app.get("/api/v1/searches/{task_id}/candidates", response_model=list[CandidateView])
def search_candidates(task_id: str):
    required(one("SELECT id FROM task_runs WHERE id=?", (task_id,)))
    result = many(
        "SELECT * FROM candidates WHERE task_id=? ORDER BY created_at", (task_id,)
    )
    for row in result:
        row["summary"] = json.loads(row.pop("summary_json"))
    return result


@app.post("/api/v1/candidates/{candidate_id}/reevaluations", status_code=202)
def reevaluate(
    candidate_id: str,
    body: ImportJob,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    required(one("SELECT * FROM candidates WHERE id=?", (candidate_id,)))
    return enqueue("reevaluate", body.model_dump(), key)


@app.get("/api/v1/tasks", response_model=list[TaskView])
def tasks(include_history: bool = False):
    result = []
    from app.services.work import current_work

    if include_history:
        rows = many("SELECT * FROM task_runs ORDER BY created_at DESC LIMIT 30")
    else:
        rows = many(
            "SELECT * FROM task_runs WHERE json_extract(input_json,'$.work_id')=? ORDER BY created_at DESC LIMIT 30",
            (current_work()["id"],),
        )
    for row in rows:
        if json.loads(row["input_json"]).get("flow_version") != 2:
            result.append(task_view(row))
    return result


@app.get("/api/v1/tasks/{task_id}", response_model=TaskView)
def task(task_id: str):
    return task_view(one("SELECT * FROM task_runs WHERE id=?", (task_id,)))


@app.post("/api/v1/tasks/{task_id}/cancel")
def cancel(task_id: str):
    task(task_id)
    with connect() as db:
        db.execute(
            "UPDATE task_runs SET status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END WHERE id=? AND status IN ('queued','running')",
            (task_id,),
        )
    return task(task_id)


@app.post("/api/v1/tasks/{task_id}/resume", status_code=202)
def resume_task(
    task_id: str,
    body: ResumeTaskRequest,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    if not key:
        raise HTTPException(422, "需要 Idempotency-Key")
    from app.services.work import current_work

    work_id = current_work()["id"]
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM task_runs WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise HTTPException(404, "任务不存在")
        if json.loads(row["input_json"]).get("flow_version") == 2:
            raise HTTPException(409, "请使用 V2 任务恢复入口")
        original_work = json.loads(row["input_json"]).get("work_id")
        if original_work and original_work != work_id:
            raise HTTPException(
                409, "该任务已归档为历史，不能恢复到当前搜索；请开始新搜索。"
            )
        checkpoint = json.loads(row["checkpoint_json"])
        resumes = checkpoint.setdefault("resume_requests", {})
        if key in resumes:
            if resumes[key] != digest(body.model_dump()):
                raise HTTPException(409, "幂等键用于不同恢复参数")
            return {"task_id": task_id, "status": row["status"]}
        if row["status"] not in ("failed", "partial", "cancelled", "interrupted"):
            raise HTTPException(409, "当前任务无法恢复")
        if body.add_budget:
            checkpoint["budget_extensions"] = checkpoint.get("budget_extensions", 0) + 1
        resumes[key] = digest(body.model_dump())
        db.execute(
            "UPDATE task_runs SET status='queued',attempt_no=attempt_no+1,error_json=NULL,checkpoint_json=?,updated_at=? WHERE id=?",
            (encode(checkpoint), now(), task_id),
        )
    return {"task_id": task_id, "status": "queued"}


@app.post("/api/v1/resumes/generations", status_code=202, response_model=TaskAccepted)
def generate_resumes(
    body: GenerateRequest, key: str | None = Header(None, alias="Idempotency-Key")
):
    profile(body.profile_revision_id)
    return enqueue("resume_generate", body.model_dump(), key)


@app.get("/api/v1/jobs/{job_id}/resumes", response_model=list[ResumeView])
def resumes(job_id: str):
    result = []
    for row in many(
        "SELECT * FROM resume_versions WHERE job_id=? ORDER BY version_no DESC",
        (job_id,),
    ):
        result.append(resume_view(row))
    return result


@app.get("/api/v1/resumes/{resume_id}", response_model=ResumeView)
def get_resume(resume_id: str):
    return resume_view(
        required(one("SELECT * FROM resume_versions WHERE id=?", (resume_id,)))
    )


@app.get("/api/v1/resumes/{resume_id}/preview", response_class=HTMLResponse)
def preview(resume_id: str):
    from app.tools.documents import render

    return HTMLResponse(
        render(get_resume(resume_id)["content"]),
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'"
        },
    )


@app.post(
    "/api/v1/resumes/{resume_id}/exports", status_code=202, response_model=TaskAccepted
)
def export(resume_id: str, key: str | None = Header(None, alias="Idempotency-Key")):
    get_resume(resume_id)
    return enqueue("resume_export", {"resume_id": resume_id}, key)


@app.post(
    "/api/v1/resumes/{resume_id}/revisions",
    status_code=202,
    response_model=TaskAccepted,
)
def revise(
    resume_id: str,
    body: RevisionRequest,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    saved = get_resume(resume_id)
    return enqueue(
        "resume_revise",
        {
            "job_ids": [saved["job_id"]],
            "profile_revision_id": saved["profile_revision_id"],
            "parent_id": resume_id,
            "instruction": body.instruction,
        },
        key,
    )


@app.post("/api/v1/resumes/{resume_id}/edits", status_code=201)
def edit_resume(
    resume_id: str,
    body: ResumeEdit,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    if not key:
        raise HTTPException(422, "需要 Idempotency-Key")
    request_hash = digest([resume_id, body.model_dump()])
    document = body.content.model_dump()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        receipt = db.execute(
            "SELECT * FROM task_runs WHERE idempotency_key=?", (key,)
        ).fetchone()
        if receipt:
            if receipt["input_hash"] != request_hash:
                raise HTTPException(409, "幂等键用于不同编辑内容")
            result = json.loads(receipt["result_json"])
            new_id = result["resume_id"]
            review_id = result["review_task_id"]
        else:
            parent = db.execute(
                "SELECT * FROM resume_versions WHERE id=?", (resume_id,)
            ).fetchone()
            if not parent:
                raise HTTPException(404, "简历不存在")
            new_id = uid()
            review_id = uid()
            number = db.execute(
                "SELECT COALESCE(MAX(version_no),0)+1 FROM resume_versions WHERE job_id=?",
                (parent["job_id"],),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO resume_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id,
                    parent["job_id"],
                    parent["job_snapshot_id"],
                    parent["profile_revision_id"],
                    number,
                    resume_id,
                    "edit:" + key,
                    "user_edit",
                    encode(document),
                    encode(
                        {
                            "content_hash": digest(document),
                            "content_review": {"issues": []},
                            "file_review": None,
                        }
                    ),
                    "unchecked",
                    None,
                    now(),
                ),
            )
            db.execute(
                "INSERT INTO task_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    review_id,
                    "resume_review",
                    "queued",
                    "等待内容检查",
                    None,
                    digest(new_id),
                    encode({"resume_id": new_id}),
                    encode({"completed_items": []}),
                    encode({}),
                    None,
                    1,
                    now(),
                    now(),
                ),
            )
            db.execute(
                "INSERT INTO task_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    "resume_edit",
                    "succeeded",
                    "完成",
                    key,
                    request_hash,
                    encode({"resume_id": resume_id}),
                    encode({}),
                    encode({"resume_id": new_id, "review_task_id": review_id}),
                    None,
                    1,
                    now(),
                    now(),
                ),
            )
    return {"resume": get_resume(new_id), "review_task_id": review_id}


@app.get("/api/v1/artifacts/{artifact_id}/download")
def download(artifact_id: str):
    row = required(one("SELECT * FROM artifacts WHERE id=?", (artifact_id,)))
    if row["kind"] == "resume_pdf":
        v2_table = one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='v2_resume_items'"
        )
        v2_item = (
            one(
                "SELECT id FROM v2_resume_items WHERE artifact_id=? AND status='ready'",
                (artifact_id,),
            )
            if v2_table
            else None
        )
        if v2_item:
            from app.services.flow_v2 import verified_file

            with connect() as db:
                artifact, path = verified_file(db, artifact_id)
            return FileResponse(
                path, filename=artifact["file_name"], media_type="application/pdf"
            )
        valid = one(
            "SELECT id FROM resume_versions WHERE pdf_artifact_id=? AND review_status IN ('passed','advisory')",
            (artifact_id,),
        )
        if not valid:
            valid = one(
                "SELECT id FROM submission_events WHERE action='marked_submitted' AND json_extract(payload_json,'$.snapshot.resume.pdf_artifact_id')=? AND json_extract(payload_json,'$.snapshot.resume.export_allowed')=1 LIMIT 1",
                (artifact_id,),
            )
        if not valid:
            valid = one(
                "SELECT id FROM publications WHERE json_extract(snapshot_json,'$.resume.pdf_artifact_id')=? AND json_extract(snapshot_json,'$.resume.export_allowed')=1 LIMIT 1",
                (artifact_id,),
            )
        if not valid:
            raise HTTPException(409, "文件尚未通过检查")
    return FileResponse(
        data_dir() / row["relative_path"],
        filename=row["file_name"],
        media_type=row["mime_type"],
    )


@app.post("/api/v1/applications", status_code=201, response_model=ApplicationView)
def create_application(
    body: ApplicationCreate, key: str | None = Header(None, alias="Idempotency-Key")
):
    saved = get_resume(body.resume_version_id)
    if saved["job_id"] != body.job_id:
        raise ValueError("简历不属于该岗位")
    task_response = enqueue("application_create", body.model_dump(), key)
    with connect() as db:
        receipt = db.execute(
            "SELECT result_json FROM task_runs WHERE id=?", (task_response["task_id"],)
        ).fetchone()
        result = json.loads(receipt[0])
        if result.get("application_id"):
            application_id = result["application_id"]
        else:
            application_id = uid()
            payload = {
                "criteria": body.criteria.model_dump(),
                "questions": [],
                "answers": [],
                "source_scope": {
                    "completeness": "unknown",
                    "limitations": ["尚未获取申请问题"],
                },
            }
            db.execute(
                "INSERT INTO application_drafts VALUES (?,?,?,?,?,?,?,?)",
                (
                    application_id,
                    body.job_id,
                    body.resume_version_id,
                    1,
                    "needs_input",
                    encode(payload),
                    now(),
                    now(),
                ),
            )
            db.execute(
                "UPDATE task_runs SET status='succeeded',result_json=? WHERE id=?",
                (encode({"application_id": application_id}), task_response["task_id"]),
            )
    return get_application(application_id)


@app.get("/api/v1/applications", response_model=list[ApplicationView])
def applications():
    result = []
    for row in many("SELECT * FROM application_drafts ORDER BY updated_at DESC"):
        view = application_view(row)
        view["job"] = get_job(view["job_id"])
        result.append(view)
    return result


@app.get("/api/v1/applications/{application_id}", response_model=ApplicationView)
def application(application_id: str):
    return get_application(application_id)


@app.post("/api/v1/applications/{application_id}/preparations", status_code=202)
def preparations(
    application_id: str,
    body: Prepare,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    from app.services.application_commands import command

    return command(
        application_id,
        body.base_version,
        "prepare",
        key,
        body.model_dump(),
        task_kind="application_prepare",
    )


@app.put("/api/v1/applications/{application_id}/answers/{question_id}")
def answer_edit(
    application_id: str,
    question_id: str,
    body: AnswerEdit,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    from app.services.application_commands import command, validate_answer

    def edit(payload, row, db):
        question = None
        for item in payload["questions"]:
            if item["id"] == question_id:
                question = item
        if not question:
            raise HTTPException(404, "题目不存在")
        validate_answer(question, body.model_dump())
        previous = None
        for answer in payload["answers"]:
            if answer["question_id"] == question_id:
                previous = answer
        if previous is None:
            raise HTTPException(404, "答案不存在")
        changed = (
            previous.get("text") != body.text
            or previous.get("selected_option_ids") != body.selected_option_ids
        )
        if changed and not body.user_decided:
            raise HTTPException(
                422, "编辑后的内容需用户明确确认，不能冒充已验证的模型建议"
            )
        state = "done" if body.done else "copyable"
        if changed and not body.done:
            state = "needs_confirmation"
        previous.update(
            text=body.text,
            selected_option_ids=body.selected_option_ids,
            done=body.done,
            state=state,
        )
        if changed:
            previous["recommendation"] = "user_decided"

    return command(
        application_id,
        body.base_version,
        "answer:" + question_id,
        key,
        body.model_dump(),
        edit,
    )


def submission_view(row):
    payload = json.loads(row["payload_json"])
    return {
        "id": row["id"],
        "application_id": row["application_id"],
        "action": row["action"],
        "supersedes_event_id": row["supersedes_event_id"],
        "recorded_at": row["recorded_at"],
        "submitted_at": payload.get("submitted_at"),
        "note": payload.get("note"),
        "receipt_reference": payload.get("receipt_reference"),
        "reason": payload.get("reason"),
        "snapshot": payload.get("snapshot"),
    }


@app.post("/api/v1/applications/{application_id}/submissions", status_code=201)
def submit(
    application_id: str,
    body: Submission,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    if not key:
        raise HTTPException(422, "需要 Idempotency-Key")
    request_hash = digest([application_id, body.model_dump()])
    view = get_application(application_id)
    material = get_resume(view["resume_version_id"])
    snapshot = {
        "application": view,
        "resume": material,
        "profile": profile(material["profile_revision_id"]),
        "job_snapshot": json.loads(
            required(
                one(
                    "SELECT payload_json FROM job_snapshots WHERE id=?",
                    (material["job_snapshot_id"],),
                )
            )["payload_json"]
        ),
    }
    if body.submitted_at and datetime.fromisoformat(body.submitted_at).tzinfo is None:
        raise HTTPException(422, "提交时间必须带时区")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT * FROM submission_events WHERE idempotency_key=?", (key,)
        ).fetchone()
        if existing:
            if json.loads(existing["payload_json"])["request_hash"] != request_hash:
                raise HTTPException(409, "幂等键用于不同记录")
            return submission_view(existing)
        row = db.execute(
            "SELECT * FROM application_drafts WHERE id=?", (application_id,)
        ).fetchone()
        if row["version"] != body.base_version:
            raise HTTPException(409, "DRAFT_CHANGED")
        from app.services.application_commands import active_event

        if active_event(db, application_id):
            raise HTTPException(409, "已有有效提交记录，请先更正或查看历史")
        payload = dict(
            body.model_dump(),
            request_hash=request_hash,
            submitted_at=body.submitted_at or now(),
            snapshot=snapshot,
        )
        event_id = uid()
        db.execute(
            "INSERT INTO submission_events VALUES (?,?,?,?,?,?,?)",
            (
                event_id,
                application_id,
                "marked_submitted",
                None,
                key,
                encode(payload),
                now(),
            ),
        )
        result = db.execute(
            "SELECT * FROM submission_events WHERE id=?", (event_id,)
        ).fetchone()
        return submission_view(result)


@app.get("/api/v1/applications/{application_id}/submission-events")
def events(application_id: str):
    get_application(application_id)
    result = []
    for row in many(
        "SELECT * FROM submission_events WHERE application_id=? ORDER BY recorded_at",
        (application_id,),
    ):
        result.append(submission_view(row))
    return result


@app.post("/api/v1/applications/{application_id}/corrections", status_code=201)
def correct(
    application_id: str,
    body: Correction,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    data = (
        body.model_dump()
        if isinstance(body, Correction)
        else Correction.model_validate(body).model_dump()
    )
    if not key:
        raise HTTPException(422, "需要 Idempotency-Key")
    request_hash = digest([application_id, data])
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT * FROM submission_events WHERE idempotency_key=?", (key,)
        ).fetchone()
        if existing:
            if json.loads(existing["payload_json"]).get("request_hash") != request_hash:
                raise HTTPException(409, "幂等键用于不同更正")
            return submission_view(existing)
        row = db.execute(
            "SELECT * FROM application_drafts WHERE id=?", (application_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "申请不存在")
        from app.services.application_commands import active_event

        if active_event(db, application_id) != data["event_id"]:
            raise HTTPException(409, "只能更正当前有效记录")
        event_id = uid()
        db.execute(
            "INSERT INTO submission_events VALUES (?,?,?,?,?,?,?)",
            (
                event_id,
                application_id,
                "corrected",
                data["event_id"],
                key,
                encode(dict(data, request_hash=request_hash)),
                now(),
            ),
        )
        payload = json.loads(row["payload_json"])
        payload["paused"] = data["replacement_status"] == "paused"
        db.execute(
            "UPDATE application_drafts SET status=?,payload_json=?,version=version+1,updated_at=? WHERE id=?",
            (data["replacement_status"], encode(payload), now(), application_id),
        )
        return submission_view(
            db.execute(
                "SELECT * FROM submission_events WHERE id=?", (event_id,)
            ).fetchone()
        )


@app.get("/api/v1/resumes/{resume_id}/diff")
def diff_resume(resume_id: str, against: str):
    new = get_resume(resume_id)
    old = get_resume(against)
    if old["job_id"] != new["job_id"]:
        raise ValueError("只能比较同一岗位的简历")
    changes = []

    def compare(before, after, path):
        if isinstance(before, dict) and isinstance(after, dict):
            keys = set(before) | set(after)
            for key in sorted(keys):
                if key != "id":
                    compare(before.get(key), after.get(key), path + "/" + key)
        elif isinstance(before, list) and isinstance(after, list):
            can_align = True
            for item in before + after:
                if not isinstance(item, dict) or not item.get("id"):
                    can_align = False
            if can_align:
                old_by_id = {}
                new_ids = []
                old_ids = []
                for item in before:
                    old_by_id[item["id"]] = item
                    old_ids.append(item["id"])
                for index, item in enumerate(after):
                    new_ids.append(item["id"])
                    compare(old_by_id.get(item["id"]), item, path + "/" + str(index))
                for index, item in enumerate(before):
                    if item["id"] not in new_ids:
                        compare(item, None, path + "/" + str(index))
                if old_ids != new_ids:
                    changes.append(
                        {
                            "path": path + "/order",
                            "before": encode(old_ids),
                            "after": encode(new_ids),
                        }
                    )
            else:
                for index in range(max(len(before), len(after))):
                    left = before[index] if index < len(before) else None
                    right = after[index] if index < len(after) else None
                    compare(left, right, path + "/" + str(index))
        elif before != after:
            changes.append(
                {
                    "path": path,
                    "before": before
                    if isinstance(before, (str, type(None)))
                    else encode(before),
                    "after": after
                    if isinstance(after, (str, type(None)))
                    else encode(after),
                }
            )

    compare(old["content"], new["content"], "")
    return {"old_id": against, "new_id": resume_id, "changes": changes}


from app.schemas.domain import ApplicationPatch


@app.patch("/api/v1/applications/{application_id}")
def patch_application(
    application_id: str,
    body: ApplicationPatch,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    from app.services.application_commands import command

    def edit(payload, row, db):
        if body.status:
            payload["paused"] = body.status == "paused"
        if body.acknowledged_manual_items is not None:
            valid = []
            for question in payload["questions"]:
                if question["kind"] in ("upload", "declaration"):
                    valid.append(question["id"])
            for question_id in body.acknowledged_manual_items:
                if question_id not in valid:
                    raise HTTPException(422, "未知的本人处理事项")
            payload["acknowledged_manual_items"] = body.acknowledged_manual_items
        if body.user_declares_scope_complete is not None:
            payload["source_scope"]["completeness"] = (
                "user_declared_complete"
                if body.user_declares_scope_complete
                else "partial"
            )
        if body.resume_version_id:
            row["resume_version_id"] = body.resume_version_id

    return command(
        application_id, body.base_version, "patch", key, body.model_dump(), edit
    )


from app.services.identity import router as identity_router

app.include_router(identity_router)

from app.services.work import router as work_router

app.include_router(work_router)


@app.post("/api/v1/applications/{application_id}/regenerations", status_code=202)
def regenerate(
    application_id: str,
    body: Regenerate,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    from app.services.application_commands import command

    def validate(payload, row, db):
        known = []
        for question in payload["questions"]:
            known.append(question["id"])
        for question_id in body.question_ids:
            if question_id not in known:
                raise HTTPException(422, "未知的题目 ID")

    return command(
        application_id,
        body.base_version,
        "regenerate",
        key,
        body.model_dump(),
        validate,
        task_kind="application_regenerate",
    )


@app.delete("/api/v1/applications/{application_id}/questions/{question_id}")
def delete_question(
    application_id: str,
    question_id: str,
    base_version: int,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    from app.services.application_commands import command

    def edit(payload, row, db):
        questions = []
        answers = []
        found = False
        for question in payload["questions"]:
            if question["id"] == question_id:
                found = True
            else:
                questions.append(question)
        if not found:
            raise HTTPException(404, "题目不存在")
        for answer in payload["answers"]:
            if answer["question_id"] != question_id:
                answers.append(answer)
        payload["questions"] = questions
        payload["answers"] = answers

    return command(
        application_id,
        base_version,
        "delete:" + question_id,
        key,
        {"base_version": base_version},
        edit,
    )


@app.post("/api/v1/applications/{application_id}/adoptions")
def adopt_questions(
    application_id: str,
    body: Adoption,
    key: str | None = Header(None, alias="Idempotency-Key"),
):
    from app.services.application_commands import command

    def edit(payload, row, db):
        task = db.execute(
            "SELECT * FROM task_runs WHERE id=?", (body.task_id,)
        ).fetchone()
        if not task:
            raise HTTPException(404, "候选任务不存在")
        task_input = json.loads(task["input_json"])
        if task_input.get("application_id") != application_id:
            raise HTTPException(422, "任务不属于此草稿")
        result = json.loads(task["result_json"])
        candidate = result.get("candidate_output")
        if not candidate:
            raise HTTPException(409, "此任务没有待采用输出")
        for question_id in body.question_ids:
            proposed_question = None
            proposed_answer = None
            for question in candidate["questions"]:
                if question["id"] == question_id:
                    proposed_question = question
            for answer in candidate["answers"]:
                if answer["question_id"] == question_id:
                    proposed_answer = answer
            if proposed_question is None or proposed_answer is None:
                raise HTTPException(422, "候选题目不存在")
            from app.services.application_commands import validate_answer

            validate_answer(proposed_question, dict(proposed_answer, done=False))
            payload["questions"] = [
                q for q in payload["questions"] if q["id"] != question_id
            ]
            payload["answers"] = [
                a for a in payload["answers"] if a["question_id"] != question_id
            ]
            payload["questions"].append(proposed_question)
            payload["answers"].append(proposed_answer)

    return command(
        application_id, body.base_version, "adopt", key, body.model_dump(), edit
    )


@app.post(
    "/api/v1/resumes/{resume_id}/reviews", status_code=202, response_model=TaskAccepted
)
def reviews(resume_id: str, key: str | None = Header(None, alias="Idempotency-Key")):
    get_resume(resume_id)
    return enqueue("resume_review", {"resume_id": resume_id}, key)


@app.post("/api/v1/jobs/{job_id}/reevaluations", status_code=202)
def reevaluate_job(
    job_id: str, body: dict, key: str | None = Header(None, alias="Idempotency-Key")
):
    saved = get_job(job_id)
    refresh = body.get("refresh_source", False)
    return enqueue(
        "reevaluate",
        {
            "profile_revision_id": body["profile_revision_id"],
            "criteria": body["criteria"],
            "url": saved["source_url"],
            "jd_text": None if refresh else saved["snapshot"]["raw_text"],
            "declared_complete": saved["snapshot"]["completeness"] == "full",
            "user_reported_open": True
            if saved["snapshot"]["open_status"] == "open"
            else None,
        },
        key,
    )


@app.get("/api/v1/searches/{task_id}")
def get_search(task_id: str):
    value = task(task_id)
    if value["kind"] not in ("search", "job_import"):
        raise HTTPException(422, "不是搜索任务")
    return {
        "task": value,
        "summary": value["result"].get("summary", {}),
        "limitations": value["result"].get("limitations", []),
    }


@app.post("/api/v1/preferences/parse")
async def parse_preferences(body: dict):
    from app.tools.llm import generate

    result = await generate(
        "Parse user intent into criteria and employment_type (internship, part_time, full_time, contract); null category means preserve the base. start_date always means earliest available start (on_or_after); end_date means latest internship completion (on_or_before). Preserve existing explicitly set constraints unless the user explicitly changes them. value_json is a JSON encoded typed value. Ambiguities must be listed, not guessed. Do not save preferences.",
        {"text": body["text"], "base_criteria": body["base_criteria"]},
        ParsedCriteria,
    )
    rules = []
    for item in result["rules"]:
        item["value"] = json.loads(item.pop("value_json"))
        item["id"] = uid()
        rules.append(Criterion.model_validate(item).model_dump())
    criteria = Criteria.model_validate(
        dict(
            body["base_criteria"],
            rules=rules,
            employment_type=result.get("employment_type")
            or body["base_criteria"].get("employment_type"),
        )
    )
    return {"criteria": criteria.model_dump(), "ambiguities": result["ambiguities"]}


from app.api.v2 import router as v2_router

app.include_router(v2_router)

# Keep the documented HTTP response shape identical to the JSON response encoder.
_original_openapi = app.openapi


def documented_openapi():
    schema = _original_openapi()
    if schema.get("x-response-envelope"):
        return schema
    for path in schema["paths"].values():
        for operation in path.values():
            if not isinstance(operation, dict):
                continue
            for status, response in operation.get("responses", {}).items():
                content = response.get("content", {}).get("application/json")
                if status.startswith("2") and content and "schema" in content:
                    content["schema"] = {
                        "type": "object",
                        "required": ["data", "request_id"],
                        "properties": {
                            "data": content["schema"],
                            "request_id": {"type": "string"},
                        },
                    }
    schema["x-response-envelope"] = True
    return schema


app.openapi = documented_openapi

# Serve the built application from the same origin as its authenticated API.
from fastapi.staticfiles import StaticFiles

_frontend_dist = ROOT / "frontend" / "dist"
if (_frontend_dist / "assets").exists():
    app.mount(
        "/assets", StaticFiles(directory=_frontend_dist / "assets"), name="assets"
    )


@app.get("/{path:path}", include_in_schema=False)
def frontend_application(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "接口不存在")
    index = _frontend_dist / "index.html"
    if not index.exists():
        raise HTTPException(503, "前端尚未构建，请先运行 frontend 中的 npm run build")
    return FileResponse(
        index,
        headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; frame-src 'self'; connect-src 'self'; base-uri 'self'; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff",
        },
    )
