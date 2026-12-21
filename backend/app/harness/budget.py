from contextvars import ContextVar
import json
from app.repositories.db import connect, now

active_task = ContextVar("active_task", default=None)


def consume(resource, limit):
    task_id = active_task.get()
    if not task_id:
        return
    with connect() as db:
        row = db.execute(
            "SELECT status,checkpoint_json,kind FROM task_runs WHERE id=?", (task_id,)
        ).fetchone()
        if row["status"] == "cancelling":
            raise ValueError("TASK_CANCELLED")
        checkpoint = json.loads(row["checkpoint_json"])
        budget = checkpoint.setdefault("budget", {})
        used = budget.get(resource, 0)
        if resource == "model_calls" and row["kind"].startswith("resume_"):
            limit = min(limit, 100)
        limit = limit * (1 + checkpoint.get("budget_extensions", 0))
        if used >= limit:
            raise ValueError("TASK_BUDGET_EXHAUSTED：调用达到本次任务上限")
        budget[resource] = used + 1
        from app.repositories.db import encode

        db.execute(
            "UPDATE task_runs SET checkpoint_json=?,updated_at=? WHERE id=?",
            (encode(checkpoint), now(), task_id),
        )


def ensure_running():
    task_id = active_task.get()
    if task_id:
        from app.repositories.db import one

        row = one("SELECT status FROM task_runs WHERE id=?", (task_id,))
        if row and row["status"] in ("cancelling", "cancelled"):
            raise ValueError("TASK_CANCELLED")


def stage(name):
    task_id = active_task.get()
    if task_id:
        from app.repositories.db import connect, now

        with connect() as db:
            db.execute(
                "UPDATE task_runs SET step=?,updated_at=? WHERE id=?",
                (name, now(), task_id),
            )
