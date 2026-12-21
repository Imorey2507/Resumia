import json
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel, Field
from app.repositories.db import connect, one, many, uid, now, encode

from app.schemas.views import WorkStatus, PublicationView

router = APIRouter(prefix="/api/v1")


def init_work():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS work_runs (
          id TEXT PRIMARY KEY,title TEXT NOT NULL,status TEXT NOT NULL,
          created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS publications (
          id TEXT PRIMARY KEY,work_id TEXT NOT NULL REFERENCES work_runs(id),
          resume_id TEXT NOT NULL REFERENCES resume_versions(id),
          snapshot_json TEXT NOT NULL,key TEXT NOT NULL UNIQUE,created_at TEXT NOT NULL);
        """)


def current_work():
    init_work()
    row = one(
        "SELECT * FROM work_runs WHERE status='active' ORDER BY created_at DESC LIMIT 1"
    )
    if not row:
        identifier = uid()
        with connect() as db:
            db.execute(
                "INSERT INTO work_runs VALUES (?,?,?,?,?)",
                (identifier, "新的求职工作", "active", now(), now()),
            )
        row = one("SELECT * FROM work_runs WHERE id=?", (identifier,))
    return row


def replace_work(db, title="新的求职工作"):
    """Archive the old round and request cancellation before admitting a new one."""
    identifier = uid()
    timestamp = now()
    db.execute(
        "UPDATE work_runs SET status='archived',updated_at=? WHERE status='active'",
        (timestamp,),
    )
    db.execute(
        "UPDATE task_runs SET status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END,"
        "checkpoint_json=json_set(checkpoint_json,'$.superseded_by',?),updated_at=? "
        "WHERE status IN ('queued','running','cancelling')",
        (identifier, timestamp),
    )
    db.execute(
        "INSERT INTO work_runs VALUES (?,?,?,?,?)",
        (identifier, title, "active", timestamp, timestamp),
    )
    return identifier


@router.post("/work/new", status_code=201)
def new_work():
    init_work()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        replace_work(db)
    return current_work()


@router.get("/work/status", response_model=WorkStatus)
def work_status():
    work = current_work()
    preference = one("SELECT * FROM preferences WHERE id=1")
    tasks = many(
        "SELECT * FROM task_runs WHERE json_extract(input_json,'$.work_id')=? ORDER BY created_at",
        (work["id"],),
    )
    search_tasks = []
    resume_tasks = []
    for task in tasks:
        if task["kind"] in ("search", "job_import", "reevaluate"):
            search_tasks.append(task)
        if task["kind"].startswith("resume_"):
            resume_tasks.append(task)
    qualified = 0
    pending = 0
    for task in search_tasks:
        counts = many(
            "SELECT outcome,COUNT(*) AS total FROM candidates WHERE task_id=? GROUP BY outcome",
            (task["id"],),
        )
        for count in counts:
            if count["outcome"] == "qualified":
                qualified += count["total"]
            if count["outcome"] == "pending":
                pending += count["total"]
    resumes = many(
        "SELECT DISTINCT r.* FROM resume_versions r JOIN task_runs t ON json_extract(t.input_json,'$.work_id')=? JOIN json_each(t.input_json,'$.job_ids') j ON j.value=r.job_id WHERE r.created_at>=?",
        (work["id"], work["created_at"]),
    )
    publications = many("SELECT * FROM publications WHERE work_id=?", (work["id"],))
    steps = [
        {"key": "preferences", "label": "求职意愿", "state": "waiting"},
        {"key": "search", "label": "岗位搜索", "state": "waiting"},
        {"key": "matching", "label": "岗位匹配评估", "state": "waiting"},
        {"key": "resumes", "label": "简历编写", "state": "waiting"},
        {"key": "publish", "label": "简历确认与发布", "state": "waiting"},
    ]
    steps[0]["state"] = "active"
    if preference and json.loads(preference["payload_json"]).get("rules"):
        steps[0]["state"] = "completed"
        steps[1]["state"] = "active"
    if search_tasks:
        steps[1]["state"] = "completed"
        latest = search_tasks[-1]
        if latest["status"] == "cancelled":
            steps[1]["state"] = "cancelled"
        if latest["status"] in ("failed", "interrupted"):
            steps[1]["state"] = "failed"
        if latest["status"] == "partial":
            errors = one(
                "SELECT COUNT(*) AS total FROM candidates WHERE task_id=? AND outcome='error'",
                (latest["id"],),
            )
            if errors["total"]:
                steps[1]["state"] = "partial"
        for task in search_tasks:
            if task["status"] in ("queued", "running", "cancelling"):
                steps[1]["state"] = "active"
                if "分析" in task["step"] or "评估" in task["step"]:
                    steps[2]["state"] = "active"
        if qualified:
            steps[2]["state"] = "completed"
            steps[3]["state"] = "active"
        elif pending:
            steps[2]["state"] = "needs_input"
    if resume_tasks:
        steps[3]["state"] = "active"
        for task in resume_tasks:
            if task["status"] in ("failed", "partial", "interrupted"):
                steps[3]["state"] = "needs_input"
    usable = []
    for resume in resumes:
        if resume["pdf_artifact_id"] and resume["review_status"] in (
            "passed",
            "advisory",
        ):
            usable.append(resume)
    if usable:
        steps[3]["state"] = "completed"
        steps[4]["state"] = "active"
    if publications:
        steps[4]["state"] = "completed"
    return {
        "work": work,
        "steps": steps,
        "counts": {
            "qualified": qualified,
            "pending": pending,
            "resumes": len(resumes),
            "published": len(publications),
        },
        "publishable_resume_ids": [row["id"] for row in usable],
    }


class PublicationInput(BaseModel):
    resume_id: str
    confirmed: bool


@router.post("/work/publications", status_code=201)
def publish(
    body: PublicationInput, key: str | None = Header(None, alias="Idempotency-Key")
):
    if not key or not body.confirmed:
        raise HTTPException(422, "请确认已检查材料，并携带幂等键")
    work = current_work()
    existing = one("SELECT * FROM publications WHERE key=?", (key,))
    if not existing:
        existing = one(
            "SELECT * FROM publications WHERE work_id=? AND resume_id=?",
            (work["id"], body.resume_id),
        )
    if existing:
        if existing["resume_id"] != body.resume_id:
            raise HTTPException(409, "幂等键用于不同材料")
        return existing
    from app.services.resumes import resume_view
    from app.services.jobs import job_view

    resume = one("SELECT * FROM resume_versions WHERE id=?", (body.resume_id,))
    if not resume:
        raise HTTPException(404, "简历不存在")
    if not resume["pdf_artifact_id"] or resume["review_status"] not in (
        "passed",
        "advisory",
    ):
        raise HTTPException(409, "仅可发布通过内容与文件检查的简历")
    job = job_view(one("SELECT * FROM jobs WHERE id=?", (resume["job_id"],)))
    snapshot = {
        "resume": resume_view(resume),
        "job": job,
        "publication_scope": "本地材料发布，未向招聘方提交",
    }
    publication_id = uid()
    with connect() as db:
        db.execute(
            "INSERT INTO publications VALUES (?,?,?,?,?,?)",
            (publication_id, work["id"], body.resume_id, encode(snapshot), key, now()),
        )
    return one("SELECT * FROM publications WHERE id=?", (publication_id,))


@router.get("/work/completed", response_model=list[PublicationView])
def completed():
    init_work()
    rows = many("SELECT * FROM publications ORDER BY created_at DESC")
    for row in rows:
        row["snapshot"] = json.loads(row.pop("snapshot_json"))
    return rows
