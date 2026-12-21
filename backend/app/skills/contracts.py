"""The six capabilities share an envelope; orchestration owns persistence and decisions."""

import time
from functools import wraps
from typing import Generic, TypeVar, Literal
from pydantic import BaseModel, ConfigDict
from app.repositories.db import digest, connect, encode, now

T = TypeVar("T")


class SkillError(BaseModel):
    code: str
    message: str
    retryable: bool
    missing_fields: list[str]


class SkillWarning(BaseModel):
    code: str
    message: str
    target_id: str | None


class SkillMeta(BaseModel):
    prompt_version: str
    rules_version: str
    model: str | None
    input_hash: str
    duration_ms: int
    input_tokens: int | None
    output_tokens: int | None


class SkillResult(BaseModel, Generic[T]):
    schema_version: Literal["1.0"] = "1.0"
    skill: Literal[
        "profile_import_v2",
        "job_search_v2",
        "resume_questions_v2",
        "resume_writing_v2",
        "job_search",
        "job_analysis",
        "job_matching",
        "resume_generation",
        "resume_review",
        "application_assistance",
    ]
    status: Literal["ok", "needs_input", "failed"]
    data: T | None
    warnings: list[SkillWarning]
    error: SkillError | None
    meta: SkillMeta


def capability(name):
    def decorate(function):
        @wraps(function)
        async def wrapped(*args, **kwargs):
            started = time.monotonic()
            from app.services.identity import configuration

            model = configuration()["llm_model"] or None
            error = None
            data = None
            status = "ok"
            try:
                data = await function(*args, **kwargs)
                if name == "application_assistance" and isinstance(data, dict):
                    for answer in data.get("answers", []):
                        if answer.get("recommendation") == "needs_confirmation":
                            status = "needs_input"
            except Exception as exception:
                status = "failed"
                code = str(exception).split("：")[0]
                error = SkillError(
                    code=code,
                    message=str(exception),
                    retryable=False,
                    missing_fields=[],
                )
            result = SkillResult(
                skill=name,
                status=status,
                data=data,
                warnings=[],
                error=error,
                meta=SkillMeta(
                    prompt_version="1.0",
                    rules_version="1.0",
                    model=model,
                    input_hash=digest([args, kwargs]),
                    duration_ms=int((time.monotonic() - started) * 1000),
                    input_tokens=None,
                    output_tokens=None,
                ),
            )
            from app.harness.budget import active_task

            task_id = active_task.get()
            if task_id:
                with connect() as db:
                    row = db.execute(
                        "SELECT checkpoint_json FROM task_runs WHERE id=?", (task_id,)
                    ).fetchone()
                    checkpoint = __import__("json").loads(row[0])
                    # Persist metadata only; full results live in domain snapshots or task results.
                    checkpoint.setdefault("skills", []).append(
                        {
                            "skill": name,
                            "status": status,
                            "meta": result.meta.model_dump(),
                        }
                    )
                    db.execute(
                        "UPDATE task_runs SET checkpoint_json=?,updated_at=? WHERE id=?",
                        (encode(checkpoint), now(), task_id),
                    )
            return result.model_dump()

        return wrapped

    return decorate


def unwrap(result):
    if result["status"] == "failed":
        raise ValueError(result["error"]["message"])
    return result["data"]
