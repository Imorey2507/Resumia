from app.skills.contracts import unwrap
import json
from fastapi import HTTPException
from app.repositories.db import connect, one, many, uid, now, encode, digest
from app.services.profiles import profile, fact_index


def application_view(row):
    payload = json.loads(row.pop("payload_json"))
    row.update(payload)
    from app.services.application_commands import active_event

    with connect() as db:
        active = active_event(db, row["id"])
    row["active_submission_event_id"] = active
    resume = one(
        "SELECT * FROM resume_versions WHERE id=?", (row["resume_version_id"],)
    )
    row["stale_reasons"] = []
    if profile()["revision_id"] != resume["profile_revision_id"]:
        row["stale_reasons"].append(
            "个人资料已有新版本，请用新资料重新生成简历并复核答案。"
        )
        for answer in row.get("answers", []):
            answer["stale"] = True
    if row["status"] != "preparing":
        row["status"] = derive_status(row, resume)
    row["display_status"] = "submitted" if active else row["status"]
    return row


def get_application(application_id):
    row = one("SELECT * FROM application_drafts WHERE id=?", (application_id,))
    if not row:
        raise HTTPException(404, "申请草稿不存在")
    return application_view(row)


def verify_version(view, version):
    if view["version"] != version:
        raise HTTPException(409, "DRAFT_CHANGED：草稿已更新，请保留编辑并刷新")


def derive_status(payload, resume):
    if payload.get("paused"):
        return "paused"
    if payload.get("source_scope", {}).get("completeness") == "unknown":
        return "needs_input"
    if payload.get("stale_reasons"):
        return "needs_input"
    if not resume["pdf_artifact_id"] or resume["review_status"] not in (
        "passed",
        "advisory",
    ):
        return "needs_input"
    for question in payload.get("questions", []):
        if question["kind"] in ("upload", "declaration"):
            if question["id"] not in payload.get("acknowledged_manual_items", []):
                return "needs_input"
            continue
        if question["required"] is False:
            continue
        answer = None
        for item in payload.get("answers", []):
            if item["question_id"] == question["id"]:
                answer = item
        if (
            not answer
            or answer.get("stale")
            or answer["state"] not in ("copyable", "done")
        ):
            return "needs_input"
    return "ready"


def frozen_draft(request):
    saved = request.get("draft_snapshot")
    if saved:
        return dict(
            saved["payload"],
            id=saved["id"],
            job_id=saved["job_id"],
            resume_version_id=saved["resume_version_id"],
            version=saved["version"],
        )
    current = get_application(request["application_id"])
    verify_version(current, request["base_version"])
    return current


def validate_proposal(question, answer, facts, criteria):
    answer = dict(answer)
    allowed = []
    for option in question["options"]:
        if not option["disabled"]:
            allowed.append(option["id"])
    for selected in answer["selected_option_ids"]:
        if selected not in allowed:
            raise ValueError("EVIDENCE_INVALID：选项不在原始可选项中")
    for fact_id in answer["fact_ids"]:
        if fact_id not in facts:
            raise ValueError("EVIDENCE_INVALID：答案引用未知事实")
    blocked = question["kind"] in ("unknown", "declaration", "upload")
    if question["options"] and question["option_completeness"] != "complete":
        blocked = True
    if answer["recommendation"] == "fact_based" and not answer["fact_ids"]:
        blocked = True
    if answer["recommendation"] == "preference_based" and not criteria.get("rules"):
        blocked = True
    text = question["original_text"].lower()
    if any(
        word in text
        for word in (
            "disability",
            "veteran",
            "gender",
            "race",
            "ethnicity",
            "pronoun",
            "self-identif",
        )
    ):
        blocked = True
    if "sponsor" in text:
        needed = []
        if "future" in text:
            needed.append("sponsorship_future_required")
        if "now" in text or "currently" in text:
            needed.append("sponsorship_now_required")
        if not needed:
            blocked = True
        fields = set()
        for fact_id in answer["fact_ids"]:
            fields.add(facts[fact_id]["field"])
        for field in needed:
            if field not in fields:
                blocked = True
    if (
        question["kind"] in ("single_choice", "select")
        and len(answer["selected_option_ids"]) > 1
    ):
        blocked = True
    if (
        question.get("max_select") is not None
        and len(answer["selected_option_ids"]) > question["max_select"]
    ):
        blocked = True
    limits = question.get("limits")
    answer_text = answer.get("text") or ""
    answer["word_count"] = len(answer_text.split())
    answer["character_count"] = len(answer_text)
    if limits:
        count = (
            answer["word_count"]
            if limits["unit"] == "words"
            else answer["character_count"]
        )
        if (
            count > limits["maximum"]
            or limits.get("minimum") is not None
            and count < limits["minimum"]
        ):
            blocked = True
    if (
        question.get("maximum_characters")
        and len(answer_text) > question["maximum_characters"]
    ):
        blocked = True
    if question["kind"] == "open_text" and not answer_text.strip():
        blocked = True
    if (
        question["kind"] in ("single_choice", "multi_choice", "select")
        and not answer["selected_option_ids"]
    ):
        blocked = True
    if blocked:
        answer["recommendation"] = "needs_confirmation"
        answer["selected_option_ids"] = []
        answer["rationale"] = "需补充事实、选项或由本人决定。" + answer.get(
            "rationale", ""
        )
    answer["state"] = (
        "needs_confirmation"
        if answer["recommendation"] == "needs_confirmation"
        else "copyable"
    )
    answer["done"] = False
    answer["stale"] = False
    answer["fact_refs"] = []
    return answer


async def generate_answers(questions, view, resume, instruction=None):
    from app.skills.application_assistance.handler import answer as answer_questions

    facts = fact_index(profile(resume["profile_revision_id"]))
    proposed = unwrap(
        await answer_questions(
            questions,
            list(facts.values()),
            json.loads(resume["content_json"]),
            view.get("criteria", {}),
            instruction,
        )
    )
    answers = []
    for question in questions:
        selected = None
        for answer in proposed["answers"]:
            if answer["question_id"] == question["id"]:
                selected = answer
        if selected is None:
            selected = {
                "question_id": question["id"],
                "text": None,
                "selected_option_ids": [],
                "recommendation": "needs_confirmation",
                "rationale": "缺少已确认依据",
                "fact_ids": [],
            }
        answer = validate_proposal(question, selected, facts, view.get("criteria", {}))
        for fact_id in answer["fact_ids"]:
            answer["fact_refs"].append(
                {
                    "profile_revision_id": resume["profile_revision_id"],
                    "fact_id": fact_id,
                }
            )
        answers.append(answer)
    return answers


def question_identity(question):
    source = question.get("source") or {}
    field = source.get("field_key")
    if field:
        return digest([source.get("url"), field])
    options = []
    for option in question["options"]:
        options.append(option["text"])
    return digest(
        [source.get("kind"), source.get("url"), question["original_text"], options]
    )


def save_prepared(request, view, payload):
    from app.harness.budget import ensure_running

    ensure_running()
    with connect() as db:
        current = db.execute(
            "SELECT version FROM application_drafts WHERE id=?", (view["id"],)
        ).fetchone()
        if current["version"] != request["base_version"]:
            return {
                "error": "DRAFT_CHANGED",
                "candidate_output": payload,
                "limitations": ["草稿已变化；候选输出可逐题采用。"],
            }
        resume = db.execute(
            "SELECT * FROM resume_versions WHERE id=?", (view["resume_version_id"],)
        ).fetchone()
        status = derive_status(payload, resume)
        db.execute(
            "UPDATE application_drafts SET payload_json=?,version=version+1,status=?,updated_at=? WHERE id=?",
            (encode(payload), status, now(), view["id"]),
        )
    return {"application_id": view["id"]}


async def prepare(request):
    view = frozen_draft(request)
    source = request["source"]
    text = source.get("text")
    extracted = None
    if source["kind"] == "page":
        from app.tools.web_read import read_public, greenhouse_questions

        extracted = await greenhouse_questions(source["url"])
        if extracted:
            fragments = []
            for question in extracted["questions"]:
                fragments.append(question["original_text"])
                for option in question["options"]:
                    fragments.append(option["text"])
            text = "\n".join(fragments)
        else:
            text = (await read_public(source["url"]))["raw_text"]
    if not text:
        raise ValueError("请粘贴题目及原始选项")
    from app.skills.application_assistance.handler import extract

    if extracted is None:
        extracted = unwrap(await extract(text))
    from app.schemas.domain import Question

    new_questions = []
    omitted = 0
    for raw in extracted["questions"]:
        question = Question.model_validate(raw).model_dump()
        if question["original_text"] not in text:
            raise ValueError("EVIDENCE_INVALID：问题不在原文")
        if question["kind"] == "personal_text":
            omitted += 1
            continue
        question["id"] = uid()
        for option in question["options"]:
            if option["text"] not in text:
                raise ValueError("EVIDENCE_INVALID：选项不在原文")
            option["id"] = uid()
        existing_origin = question.get("source") or {}
        question["source"] = {
            "kind": source["kind"],
            "url": source.get("url"),
            "field_key": existing_origin.get("field_key"),
            "original_fragment": question["original_text"],
        }
        if question["maximum_characters"] and not question["limits"]:
            question["limits"] = {
                "unit": "characters",
                "maximum": question["maximum_characters"],
                "minimum": None,
            }
        new_questions.append(question)
    resume = one(
        "SELECT * FROM resume_versions WHERE id=?", (view["resume_version_id"],)
    )
    payload = {}
    for key in (
        "criteria",
        "questions",
        "answers",
        "source_scope",
        "acknowledged_manual_items",
        "paused",
        "forked_from",
    ):
        if key in view:
            payload[key] = view[key]
    questions = list(payload.get("questions", []))
    generate = []
    for question in new_questions:
        existing = None
        for previous in questions:
            if question_identity(previous) == question_identity(question):
                existing = previous
                break
        if existing:
            old_options = []
            new_options = []
            for option in existing["options"]:
                old_options.append(option["text"])
            for option in question["options"]:
                new_options.append(option["text"])
            if old_options == new_options:
                continue
            question["id"] = existing["id"]
            questions.remove(existing)
            payload["answers"] = [
                answer
                for answer in payload["answers"]
                if answer["question_id"] != existing["id"]
            ]
        questions.append(question)
        generate.append(question)
    answers = await generate_answers(generate, view, resume) if generate else []
    payload["questions"] = questions
    payload.setdefault("answers", []).extend(answers)
    previous_scope = payload.get("source_scope", {})
    payload["source_scope"] = {
        "kind": "user_supplied" if source["kind"] == "paste" else "visible_page",
        "url": source.get("url"),
        "acquired_at": now(),
        "completeness": "partial",
        "limitations": ["仅针对已获取问题；登录、验证码及条件分支由用户补充。"],
        "omitted_personal_text_count": previous_scope.get(
            "omitted_personal_text_count", 0
        )
        + omitted,
    }
    return save_prepared(request, view, payload)


async def regenerate_answers(request):
    view = frozen_draft(request)
    questions = []
    for question in view["questions"]:
        if question["id"] in request["question_ids"]:
            questions.append(question)
    resume = one(
        "SELECT * FROM resume_versions WHERE id=?", (view["resume_version_id"],)
    )
    answers = await generate_answers(
        questions, view, resume, request.get("instruction")
    )
    payload = {}
    for key in (
        "criteria",
        "questions",
        "answers",
        "source_scope",
        "acknowledged_manual_items",
        "paused",
        "forked_from",
    ):
        if key in view:
            payload[key] = view[key]
    retained = []
    for answer in payload["answers"]:
        if answer["question_id"] not in request["question_ids"]:
            retained.append(answer)
    retained.extend(answers)
    payload["answers"] = retained
    return save_prepared(request, view, payload)
