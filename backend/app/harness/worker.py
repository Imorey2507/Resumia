import asyncio
import json
from app.repositories.db import *
from app.services.profiles import profile
from app.schemas.domain import ProfileExtraction
from app.tools.llm import generate


async def execute(task):
    request = json.loads(task["input_json"])
    if request.get("flow_version") == 2:
        from app.services.flow_v2 import execute as execute_v2

        return await execute_v2(task)
    kind = task["kind"]
    result = json.loads(task["result_json"])
    result.setdefault("items", [])
    result.setdefault("limitations", [])
    if kind == "profile_import":
        from app.harness.budget import stage
        from app.services.evidence import source_quote

        stage("读取履历文件")
        extracted = {}
        text = request.get("text")
        if not text and request.get("artifact_id"):
            from app.tools.gateway import gateway, tool_data

            extracted = tool_data(
                await gateway.parse_profile_file(request["artifact_id"])
            )
            text = extracted["extracted_text"]
        if not text or not text.strip():
            raise ValueError("NO_TEXT：请粘贴可提取的履历文本")
        stage("识别履历中的资料与经历")
        evidence_warnings = []
        for attempt in range(2):
            draft = await generate(
                "Extract resume facts with verbatim source quotes. Copy the source words and punctuation exactly, retaining PDF line breaks where possible. All facts are unconfirmed draft. Do not infer missing facts. Exclude any fact without an exact source passage.",
                {"text": text},
                ProfileExtraction,
            )
            verified = []
            invalid = 0
            for fact in draft["facts"]:
                quote = source_quote(fact["quote"], text)
                if quote is None:
                    invalid += 1
                    continue
                fact["quote"] = quote
                verified.append(fact)
            if not invalid:
                break
            if attempt == 1:
                if not verified:
                    raise ValueError(
                        "IMPORT_EVIDENCE_INVALID：履历已读取，但模型引用与原文不一致；重新提取后仍未通过。请重试或粘贴需要导入的段落。"
                    )
                draft["facts"] = verified
                evidence_warnings.append(
                    str(invalid)
                    + " 项无法定位原文，已略过；下方只保留通过原文校验的草稿，请检查是否遗漏。"
                )
        if not draft["facts"]:
            raise ValueError(
                "IMPORT_NO_FACTS：文件已读取，但未识别到可导入资料，请检查内容或粘贴履历文本。"
            )
        draft["source_artifact_id"] = request.get("artifact_id")
        draft["warnings"] = (
            extracted.get("warnings", []) if request.get("artifact_id") else []
        )
        draft["warnings"].extend(evidence_warnings)
        result["profile_import_draft"] = draft
    elif kind in ("job_import", "reevaluate"):
        from app.services.jobs import assess

        item = await assess(task["id"], request)
        if item:
            result["items"].append(item)
    elif kind == "search":
        from app.skills.job_search.handler import run as search
        from app.services.jobs import assess, canonical

        checkpoint = json.loads(task["checkpoint_json"])
        seen = set(checkpoint.get("completed_items", []))
        roles = []
        for rule in request["criteria"]["rules"]:
            if rule["field"] == "role":
                if isinstance(rule["value"], list):
                    roles.extend(rule["value"])
        if not roles:
            raise ValueError("至少设置一个岗位方向")
        limit = request["criteria"].get("max_items", 50)
        attempted = set(checkpoint.get("attempted_sources", []))
        for row in many(
            "SELECT source_url FROM candidates WHERE task_id=?", (task["id"],)
        ):
            if row["source_url"]:
                attempted.add(canonical(row["source_url"]))
        category = {
            "internship": "internship",
            "part_time": "part-time",
            "full_time": "full-time",
            "contract": "contract",
        }.get(request["criteria"].get("employment_type"), "internship")
        public_rules = []
        for rule in request["criteria"]["rules"]:
            public_rules.append(
                {
                    "field": rule["field"],
                    "mode": rule["mode"],
                    "operator": rule["operator"],
                    "value": rule["value"],
                }
            )
        stop_reason = "rounds_exhausted"
        qualified = one(
            "SELECT COUNT(DISTINCT job_id) AS total FROM candidates WHERE task_id=? AND outcome='qualified'",
            (task["id"],),
        )["total"]
        rounds_processed = checkpoint.get("round_no", 0)
        for round_no in range(request["criteria"]["max_rounds"]):
            if qualified >= request["criteria"]["target_qualified"]:
                stop_reason = "target_reached"
                break
            if len(attempted) >= limit:
                stop_reason = "item_limit"
                break
            query = (
                " ".join(roles)
                + " "
                + category
                + " jobs "
                + [
                    "official employer careers and common recruiting sites",
                    "Greenhouse Lever Ashby SmartRecruiters",
                    "LinkedIn Indeed Handshake and employer originals",
                ][round_no % 3]
                + " Preferences: "
                + json.dumps(public_rules, ensure_ascii=False)
                + "; discovery round "
                + str(round_no + 1)
            )
            current_checkpoint = json.loads(
                one("SELECT checkpoint_json FROM task_runs WHERE id=?", (task["id"],))[
                    "checkpoint_json"
                ]
            )
            queries = current_checkpoint.setdefault("queries", {})
            if query in queries:
                found = queries[query]
            else:
                from app.harness.budget import stage

                stage("岗位搜索 / 第 " + str(round_no + 1) + " 轮")
                from app.skills.contracts import unwrap

                found = unwrap(await search(query))
                # Search/model budgets and skill metadata were persisted during the call.
                # Reload before adding the cache so those updates survive task recovery.
                current_checkpoint = json.loads(
                    one(
                        "SELECT checkpoint_json FROM task_runs WHERE id=?",
                        (task["id"],),
                    )["checkpoint_json"]
                )
                queries = current_checkpoint.setdefault("queries", {})
                queries[query] = found
                current_checkpoint["round_no"] = round_no + 1
                with connect() as db:
                    db.execute(
                        "UPDATE task_runs SET checkpoint_json=? WHERE id=?",
                        (encode(current_checkpoint), task["id"]),
                    )
            rounds_processed = max(rounds_processed, round_no + 1)
            for source in found[:20]:
                current = one("SELECT status FROM task_runs WHERE id=?", (task["id"],))
                if current["status"] == "cancelling":
                    return result
                key = canonical(source["url"])
                if key in seen:
                    continue
                if key not in attempted and len(attempted) >= limit:
                    stop_reason = "item_limit"
                    break
                seen.add(key)
                attempted.add(key)
                with connect() as db:
                    saved_checkpoint = json.loads(
                        db.execute(
                            "SELECT checkpoint_json FROM task_runs WHERE id=?",
                            (task["id"],),
                        ).fetchone()[0]
                    )
                    saved_checkpoint["attempted_sources"] = sorted(attempted)
                    db.execute(
                        "UPDATE task_runs SET checkpoint_json=? WHERE id=?",
                        (encode(saved_checkpoint), task["id"]),
                    )
                from app.harness.budget import stage

                stage("读取与评估岗位 " + str(len(attempted)) + "/" + str(limit))
                candidate = dict(
                    request,
                    url=source["url"],
                    jd_text=None,
                    declared_complete=False,
                    user_reported_open=None,
                    source_title=source.get("title"),
                )
                try:
                    item = await assess(task["id"], candidate)
                    if item:
                        result["items"].append(item)
                except Exception as error:
                    if "CANCELLED" in str(error) or "BUDGET_EXHAUSTED" in str(error):
                        raise
                    conflict = "IDENTITY_CONFLICT" in str(error)
                    code = str(error).split("：")[0]
                    messages = {
                        "SOURCE_ACCESS_DENIED": "招聘来源拒绝自动读取；自动读取受限，可以重试或查看原始来源。",
                        "SOURCE_NOT_FOUND": "招聘来源已移除或链接失效，未将其视为开放岗位。",
                        "SOURCE_UNREACHABLE": "招聘来源连接失败，自动重试后仍不可达。",
                        "SOURCE_HTTP_ERROR": "招聘来源暂时不可用，自动重试后仍未恢复。",
                        "NOT_JOB_DETAIL": "来源不是单一岗位详情，不能进行岗位评估。",
                        "EVIDENCE_INVALID": "模型提取的依据未通过原文校验，重新提取后仍不一致。",
                        "MODEL_FAILED": "岗位正文已读取，但模型调用或结构校验未完成。",
                        "MODEL_REFUSED": "模型未完成本次评估。",
                        "IDENTITY_CONFLICT": "岗位身份与多个历史记录冲突，请核对；未合并历史。",
                        "READ_EMPTY": "来源未返回可评估的岗位正文。",
                        "LLM_NOT_CONFIGURED": "尚未配置 OpenAI API Key 或模型，请先完成系统设置。",
                    }
                    message = messages.get(
                        code, "岗位处理未完成，未将技术错误判为个人资料缺失；可以重试。"
                    )
                    model_codes = (
                        "MODEL_AUTH_FAILED",
                        "MODEL_PERMISSION_DENIED",
                        "MODEL_NOT_FOUND",
                        "MODEL_QUOTA_EXCEEDED",
                        "MODEL_RATE_LIMITED",
                        "MODEL_REQUEST_INVALID",
                        "MODEL_SERVICE_ERROR",
                        "LLM_NOT_CONFIGURED",
                        "MODEL_NETWORK_ERROR",
                        "MODEL_SCHEMA_INVALID",
                        "MODEL_INCOMPLETE",
                    )
                    if code in model_codes:
                        # These messages are produced by model_error, never raw SDK bodies.
                        message = str(error).split("：", 1)[-1]
                        messages[code] = message
                    if code not in messages:
                        code = "ASSESSMENT_FAILED"
                    with connect() as db:
                        db.execute(
                            "INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                            "ON CONFLICT(task_id,candidate_key) DO UPDATE SET "
                            "outcome=excluded.outcome,summary_json=excluded.summary_json,updated_at=excluded.updated_at",
                            (
                                uid(),
                                task["id"],
                                key,
                                source["url"],
                                None,
                                source.get("title"),
                                "pending"
                                if conflict
                                else "excluded"
                                if code in ("SOURCE_NOT_FOUND", "NOT_JOB_DETAIL")
                                else "error",
                                encode(
                                    {
                                        "reasons": [message],
                                        "error_code": code,
                                        "actions": ["retry"],
                                    }
                                ),
                                None,
                                None,
                                now(),
                                now(),
                            ),
                        )
                    result["limitations"].append(message)
                    if code in (
                        "MODEL_AUTH_FAILED",
                        "MODEL_PERMISSION_DENIED",
                        "MODEL_NOT_FOUND",
                        "MODEL_QUOTA_EXCEEDED",
                        "MODEL_RATE_LIMITED",
                        "MODEL_NETWORK_ERROR",
                        "MODEL_SERVICE_ERROR",
                    ):
                        raise ValueError(code + "：" + message) from None
                qualified = one(
                    "SELECT COUNT(DISTINCT job_id) AS total FROM candidates WHERE task_id=? AND outcome='qualified'",
                    (task["id"],),
                )["total"]
                if qualified >= request["criteria"]["target_qualified"]:
                    stop_reason = "target_reached"
                    break
            qualified = one(
                "SELECT COUNT(DISTINCT job_id) AS total FROM candidates WHERE task_id=? AND outcome='qualified'",
                (task["id"],),
            )["total"]
            if qualified >= request["criteria"]["target_qualified"]:
                stop_reason = "target_reached"
                break
            if len(attempted) >= limit:
                stop_reason = "item_limit"
                break
        counts = many(
            "SELECT outcome,COUNT(*) AS total FROM candidates WHERE task_id=? GROUP BY outcome",
            (task["id"],),
        )
        result["summary"] = {
            "zero_qualified": qualified == 0,
            "rounds": rounds_processed,
            "counts": counts,
            "qualified": qualified,
            "processed": len(attempted),
            "max_items": limit,
            "target_qualified": request["criteria"]["target_qualified"],
            "stop_reason": stop_reason,
        }
        # Rebuild current failures after recovery; stale error text must not keep
        # a successfully recovered task in 'partial' forever.
        result["limitations"] = []
        failures = many(
            "SELECT summary_json FROM candidates WHERE task_id=? AND outcome='error'",
            (task["id"],),
        )
        for failure in failures:
            for message in json.loads(failure["summary_json"]).get("reasons", []):
                if message not in result["limitations"]:
                    result["limitations"].append(message)
        processed = 0
        for count in counts:
            if count["outcome"] != "error":
                processed += count["total"]
        with connect() as db:
            db.execute(
                "UPDATE task_runs SET result_json=? WHERE id=?",
                (encode(result), task["id"]),
            )
        if result["limitations"] and not processed:
            raise ValueError(
                "SEARCH_SOURCES_FAILED：" + "；".join(result["limitations"][:4])
            )
    elif kind in ("resume_generate", "resume_revise"):
        from app.services.resumes import generate_resume

        retained = []
        completed = set()
        for item in result["items"]:
            if item.get("outcome") == "succeeded":
                retained.append(item)
                completed.add(item.get("job_id"))
        result["items"] = retained
        for job_id in request["job_ids"]:
            if job_id in completed:
                continue
            if (
                one("SELECT status FROM task_runs WHERE id=?", (task["id"],))["status"]
                == "cancelling"
            ):
                break
            try:
                parent = None
                if request.get("parent_id"):
                    parent = one(
                        "SELECT * FROM resume_versions WHERE id=?",
                        (request["parent_id"],),
                    )
                frozen_job = None
                for frozen in request.get("frozen_jobs", []):
                    if frozen["id"] == job_id:
                        frozen_job = frozen
                resume_id = await generate_resume(
                    job_id,
                    request["profile_revision_id"],
                    task["id"] + ":" + job_id,
                    request.get("instruction"),
                    parent,
                    frozen_job,
                )
                stored = one("SELECT * FROM resume_versions WHERE id=?", (resume_id,))
                outcome = "succeeded"
                if stored and (
                    stored["review_status"] == "blocked"
                    or not stored["pdf_artifact_id"]
                ):
                    outcome = "needs_input"
                result["items"].append(
                    {
                        "job_id": job_id,
                        "resume_version_id": resume_id,
                        "outcome": outcome,
                    }
                )
            except Exception as error:
                result["items"].append(
                    {"job_id": job_id, "outcome": "failed", "error": str(error)}
                )
            with connect() as db:
                db.execute(
                    "UPDATE task_runs SET result_json=? WHERE id=?",
                    (encode(result), task["id"]),
                )
    elif kind == "resume_review":
        from app.services.resumes import review_existing

        result = await review_existing(request["resume_id"])
    elif kind == "resume_export":
        from app.tools.documents import export_pdf

        row = one("SELECT * FROM resume_versions WHERE id=?", (request["resume_id"],))
        if row["review_status"] == "blocked":
            raise ValueError("CONTENT_BLOCKED")
        result["artifact_id"] = await export_pdf(row)
    elif kind == "application_regenerate":
        from app.services.applications import regenerate_answers

        result = await regenerate_answers(request)
    elif kind == "application_prepare":
        from app.services.applications import prepare

        result = await prepare(request)
    else:
        raise ValueError("任务类型尚未实现")
    return result


async def worker():
    from app.services.identity import auth_db

    while True:
        with auth_db() as identity:
            users = identity.execute(
                "SELECT id FROM users WHERE enabled=1 ORDER BY created_at"
            ).fetchall()
        user_ids = []
        for user in users:
            user_ids.append(user["id"])
        if not user_ids:
            await asyncio.sleep(0.4)
            continue
        for user_id in user_ids:
            with account_scope(user_id):
                await worker_once()
        await asyncio.sleep(0.4)


async def execute_cancellable(task):
    execution = asyncio.create_task(execute(task))
    deadline = asyncio.get_running_loop().time() + 1800
    try:
        while True:
            finished, _ = await asyncio.wait([execution], timeout=0.2)
            if finished:
                return await execution
            state = one("SELECT status FROM task_runs WHERE id=?", (task["id"],))
            if state["status"] in ("cancelling", "cancelled"):
                raise ValueError("TASK_CANCELLED：本轮操作已停止，历史结果保留。")
            if asyncio.get_running_loop().time() >= deadline:
                raise ValueError(
                    "TASK_TIMEOUT：处理超过 30 分钟，已保留完成结果，可恢复当前任务。"
                )
    finally:
        if not execution.done():
            execution.cancel()
        await asyncio.gather(execution, return_exceptions=True)


async def worker_once():
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM task_runs WHERE status='queued' AND kind NOT IN ('application_create','application_edit','resume_edit') ORDER BY created_at,rowid LIMIT 1"
        ).fetchone()
        task = dict(row) if row else None
        if task:
            db.execute(
                "UPDATE task_runs SET status='running',step=?,updated_at=? WHERE id=? AND status='queued'",
                (task["kind"], now(), task["id"]),
            )
    if not task:
        await asyncio.sleep(0.4)
        return
    try:
        from app.harness.budget import active_task

        token = active_task.set(task["id"])
        try:
            result = await execute_cancellable(task)
        finally:
            active_task.reset(token)
        status = "succeeded"
        for item in result.get("items", []):
            if item.get("outcome") in ("failed", "needs_input"):
                status = "partial"
        items = result.get("items", [])
        if items and all(item.get("outcome") == "failed" for item in items):
            status = "failed"
        if result.get("limitations"):
            status = "partial"
        if (
            one("SELECT status FROM task_runs WHERE id=?", (task["id"],))["status"]
            == "cancelling"
        ):
            status = "cancelled"
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT status FROM task_runs WHERE id=?", (task["id"],)
            ).fetchone()
            if current["status"] in ("cancelling", "cancelled"):
                status = "cancelled"
            db.execute(
                "UPDATE task_runs SET status=?,step=?,result_json=?,updated_at=? WHERE id=?",
                (
                    status,
                    "完成" if status == "succeeded" else status,
                    encode(result),
                    now(),
                    task["id"],
                ),
            )
    except asyncio.CancelledError:
        raise
    except Exception as error:
        is_v2 = json.loads(task["input_json"]).get("flow_version") == 2
        message = str(error)
        if is_v2:
            from app.services.flow_v2 import pause
            from pydantic import ValidationError

            if not isinstance(error, ValueError) or isinstance(error, ValidationError):
                message = "处理暂时中断，请检查连接或设置后恢复当前步骤"
            pause(task, message)
        elif not isinstance(error, ValueError):
            message = "TASK_FAILED：操作失败，请检查配置或稍后重试"
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT status FROM task_runs WHERE id=?", (task["id"],)
            ).fetchone()
            stopped = (
                current["status"] in ("cancelling", "cancelled")
                or "TASK_CANCELLED" in message
            )
            db.execute(
                "UPDATE task_runs SET status=?,error_json=?,updated_at=? WHERE id=?",
                (
                    "cancelled"
                    if stopped
                    else "partial"
                    if "BUDGET_EXHAUSTED" in message
                    else "failed",
                    encode(
                        {
                            "message": message,
                            "code": "V2_PAUSED" if is_v2 else message.split(":")[0],
                            "safe_message": message if is_v2 else None,
                        }
                    ),
                    now(),
                    task["id"],
                ),
            )
