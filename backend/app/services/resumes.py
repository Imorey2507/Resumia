from app.skills.contracts import unwrap
import json
from fastapi import HTTPException
from app.repositories.db import *
from app.schemas.domain import ResumeDocument, Review
from app.services.profiles import profile, fact_index
from app.tools.llm import generate


def supported_texts(document):
    result = [document["header"]["full_name"]]
    result.extend(document["header"]["contacts"])
    for section in document["sections"]:
        for entry in section["entries"]:
            result.append(entry["title"])
            for key in ("subtitle", "date_text"):
                if entry[key]:
                    result.append(entry[key])
            result.extend(entry["bullets"])
    return result


def check_refs(document, profile_id):
    facts = fact_index(profile(profile_id))
    for item in supported_texts(document):
        if not item["text"].strip() or not item["fact_refs"]:
            raise ValueError("CONTENT_BLOCKED：事实性文本缺少来源")
        for ref in item["fact_refs"]:
            if ref["profile_revision_id"] != profile_id or ref["fact_id"] not in facts:
                raise ValueError("CONTENT_BLOCKED：引用不是当前资料的已确认事实")
        import re

        supported_numbers = set()
        for ref in item["fact_refs"]:
            source_text = encode(facts[ref["fact_id"]]["value"])
            for number in re.findall(r"\b\d+(?:\.\d+)?\b", source_text):
                supported_numbers.add(number)
        for number in re.findall(r"\b\d+(?:\.\d+)?\b", item["text"]):
            if number not in supported_numbers:
                raise ValueError(
                    "CONTENT_BLOCKED：数值 " + number + " 缺少关联事实支持"
                )


async def save_document(
    document, job, profile_id, operation, parent=None, origin="generated"
):
    program_issues = []
    try:
        check_refs(document, profile_id)
    except ValueError as error:
        program_issues.append(
            {"severity": "blocker", "target_path": "/", "message": str(error)}
        )
    from app.skills.resume_review.handler import run as review_content

    try:
        review = unwrap(
            await review_content(
                document,
                list(fact_index(profile(profile_id)).values()),
                job["snapshot"]["raw_text"],
            )
        )
    except ValueError:
        review = {
            "issues": [
                {
                    "severity": "blocker",
                    "target_path": "/",
                    "message": "MODEL_REVIEW_FAILED：审核未完成，请重新检查。",
                }
            ]
        }
    review["keyword_coverage"] = keyword_coverage(
        document, fact_index(profile(profile_id)), job["analysis"]
    )
    review["scope"] = "content"
    review["checked_content_hash"] = digest(document)
    review["conclusion"] = "advisory" if review["issues"] else "passed"
    for issue in review["issues"]:
        if issue["severity"] == "blocker":
            review["conclusion"] = "blocked"
    review["issues"].extend(program_issues)
    if program_issues:
        review["conclusion"] = "blocked"
    status = "unchecked"
    for issue in review["issues"]:
        if issue["severity"] == "blocker":
            status = "blocked"
    from app.harness.budget import ensure_running

    ensure_running()
    resume_id = uid()
    with connect() as db:
        existing = db.execute(
            "SELECT id FROM resume_versions WHERE operation_key=?", (operation,)
        ).fetchone()
        if existing:
            return existing["id"]
        number = db.execute(
            "SELECT COALESCE(MAX(version_no),0)+1 FROM resume_versions WHERE job_id=?",
            (job["id"],),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO resume_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                resume_id,
                job["id"],
                job["latest_snapshot_id"],
                profile_id,
                number,
                parent,
                operation,
                origin,
                encode(document),
                encode(
                    {
                        "content_hash": digest(document),
                        "content_review": review,
                        "file_review": None,
                    }
                ),
                status,
                None,
                now(),
            ),
        )
    if status != "blocked":
        from app.tools.documents import export_pdf

        try:
            await export_pdf(
                one("SELECT * FROM resume_versions WHERE id=?", (resume_id,))
            )
        except Exception:
            with connect() as db:
                stored = json.loads(
                    db.execute(
                        "SELECT review_json FROM resume_versions WHERE id=?",
                        (resume_id,),
                    ).fetchone()[0]
                )
                stored["file_review"] = {
                    "status": "failed",
                    "errors": ["PDF 导出或文件检查失败，可单独重试。"],
                }
                db.execute(
                    "UPDATE resume_versions SET review_json=? WHERE id=?",
                    (encode(stored), resume_id),
                )
    return resume_id


async def generate_resume(
    job_id,
    profile_id,
    operation,
    instruction=None,
    parent=None,
    frozen_job=None,
    auto_round=0,
):
    existing = one(
        "SELECT id FROM resume_versions WHERE operation_key=? OR operation_key LIKE ? ORDER BY version_no DESC LIMIT 1",
        (operation, operation + ":repair:%"),
    )
    if existing:
        return existing["id"]
    from app.services.jobs import job_view

    row = one("SELECT * FROM jobs WHERE id=?", (job_id,))
    if not row:
        raise ValueError("JOB_NOT_FOUND")
    job = frozen_job or job_view(row)
    if job["eligibility"] != "qualified":
        raise ValueError("JOB_NOT_QUALIFIED")
    saved = profile(profile_id)
    from app.skills.resume_generation.handler import run as generate_content

    document = unwrap(
        await generate_content(
            {
                "profile_revision_id": profile_id,
                "facts": list(fact_index(saved).values()),
                "style": saved["writing_style_md"],
                "job": job["analysis"],
                "instruction": instruction,
                "previous": parent,
            }
        )
    )
    # Contacts are exact program-controlled values, never model rewrites.
    from app.schemas.domain import ResumeDocument

    document = ResumeDocument.model_validate(document).model_dump()
    contacts = []
    for fact in saved["basic"]["contact"]:
        if fact["state"] != "confirmed" or not fact["value"]:
            continue
        supported = {
            "id": uid(),
            "text": str(fact["value"]),
            "fact_refs": [{"profile_revision_id": profile_id, "fact_id": fact["id"]}],
        }
        if fact["field"] == "full_name":
            document["header"]["full_name"] = supported
        else:
            contacts.append(supported)
    document["header"]["contacts"] = contacts
    # Stable content IDs are retained when the new output keeps an existing path.
    previous_document = None
    if parent:
        previous_document = json.loads(parent["content_json"])
    assign_stable_ids(document, previous_document)
    resume_id = await save_document(
        document,
        job,
        profile_id,
        operation,
        parent["id"] if parent else None,
        "ai_revision" if parent else "generated",
    )
    saved_row = one("SELECT * FROM resume_versions WHERE id=?", (resume_id,))
    if saved_row["review_status"] == "blocked" and auto_round < 2:
        issues = json.loads(saved_row["review_json"])["content_review"]["issues"]
        repairable = True
        for issue in issues:
            message = issue["message"].lower()
            if any(
                word in message
                for word in ("缺少个人", "missing personal", "缺失事实", "unknown fact")
            ):
                repairable = False
        if repairable:
            root = operation.split(":repair:")[0]
            return await generate_resume(
                job_id,
                profile_id,
                root + ":repair:" + str(auto_round + 1),
                "Correct these review issues using only existing confirmed facts: "
                + encode(issues),
                saved_row,
                job,
                auto_round + 1,
            )
    return resume_id


def assign_stable_ids(document, previous=None):
    def identity(value, exact=False):
        if not isinstance(value, dict):
            return None
        if "kind" in value and "entries" in value:
            return ("section", value["kind"])
        supported = value.get("title", value)
        if isinstance(supported, dict) and "fact_refs" in supported:
            references = []
            for ref in supported["fact_refs"]:
                references.append((ref["profile_revision_id"], ref["fact_id"]))
            references.sort()
            key = ("facts", tuple(references))
            if exact:
                key = key + (supported.get("text", ""),)
            return key
        return None

    def transfer(new, old):
        if isinstance(new, dict):
            if "id" in new:
                new["id"] = old.get("id", uid()) if isinstance(old, dict) else uid()
            for key, value in new.items():
                if key != "id":
                    transfer(value, old.get(key) if isinstance(old, dict) else None)
        elif isinstance(new, list):
            old_list = old if isinstance(old, list) else []
            used = set()
            for index, value in enumerate(new):
                selected = None
                for exact in (True, False):
                    target = identity(value, exact)
                    if target is None:
                        continue
                    for old_index, candidate in enumerate(old_list):
                        if (
                            old_index not in used
                            and identity(candidate, exact) == target
                        ):
                            selected = old_index
                            break
                    if selected is not None:
                        break
                if (
                    selected is None
                    and identity(value) is None
                    and index < len(old_list)
                    and index not in used
                ):
                    selected = index
                previous_value = old_list[selected] if selected is not None else None
                if selected is not None:
                    used.add(selected)
                transfer(value, previous_value)

    transfer(document, previous)


async def review_existing(resume_id):
    row = one("SELECT * FROM resume_versions WHERE id=?", (resume_id,))
    if not row:
        raise ValueError("RESUME_NOT_FOUND")
    document = json.loads(row["content_json"])
    snapshot = json.loads(
        one(
            "SELECT payload_json FROM job_snapshots WHERE id=?",
            (row["job_snapshot_id"],),
        )["payload_json"]
    )
    from app.skills.resume_review.handler import run as review_content

    result = unwrap(
        await review_content(
            document,
            list(fact_index(profile(row["profile_revision_id"])).values()),
            snapshot["raw_text"],
        )
    )
    try:
        check_refs(document, row["profile_revision_id"])
    except ValueError as error:
        result["issues"].append(
            {"severity": "blocker", "target_path": "/", "message": str(error)}
        )
    status = "unchecked"
    for issue in result["issues"]:
        if issue["severity"] == "blocker":
            status = "blocked"
    evaluation = one(
        "SELECT payload_json FROM job_evaluations WHERE job_snapshot_id=? ORDER BY evaluated_at DESC LIMIT 1",
        (row["job_snapshot_id"],),
    )
    analysis = (
        json.loads(evaluation["payload_json"])["analysis"]
        if evaluation
        else {"keywords": []}
    )
    result["keyword_coverage"] = keyword_coverage(
        document, fact_index(profile(row["profile_revision_id"])), analysis
    )
    result["scope"] = "content"
    result["checked_content_hash"] = digest(document)
    result["conclusion"] = (
        "blocked"
        if status == "blocked"
        else "advisory"
        if result["issues"]
        else "passed"
    )
    review = json.loads(row["review_json"])
    review["content_review"] = result
    review["content_hash"] = digest(document)
    if status != "blocked" and row["pdf_artifact_id"]:
        status = "advisory" if result["issues"] else "passed"
    from app.harness.budget import ensure_running

    ensure_running()
    with connect() as db:
        db.execute(
            "UPDATE resume_versions SET review_json=?,review_status=? WHERE id=?",
            (encode(review), status, resume_id),
        )
    return {"resume_version_id": resume_id, "review_status": status}


def resume_view(row):
    row["content"] = json.loads(row.pop("content_json"))
    row["review"] = json.loads(row.pop("review_json"))
    row["export_allowed"] = row["pdf_artifact_id"] is not None and row[
        "review_status"
    ] in ("passed", "advisory")
    row["stale_reasons"] = []
    if row["profile_revision_id"] != profile()["revision_id"]:
        row["stale_reasons"].append("资料已更新，此版本保留原资料引用")
    return row


def keyword_coverage(document, facts, analysis):
    text = ""
    for item in supported_texts(document):
        text += " " + item["text"]
    sources = ""
    for fact in facts.values():
        sources += " " + encode(fact["value"])
    result = []
    for keyword in analysis["keywords"]:
        term = keyword["term"] if isinstance(keyword, dict) else keyword
        supported = term.lower() in sources.lower()
        present = term.lower() in text.lower()
        result.append(
            {
                "term": term,
                "factual_support": "yes" if supported else "unknown",
                "present": present,
                "target_paths": [],
                "suggestion": "可用已确认事实补充该关键词"
                if supported and not present
                else None,
            }
        )
    return result
