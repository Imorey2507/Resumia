import json
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from app.repositories.db import *
from app.schemas.domain import Analysis, Matching
from app.tools.llm import generate
from app.services.profiles import profile, fact_index

RULES_VERSION = "1.1"


def canonical(url):
    if not url:
        return None
    parsed = urlsplit(url)
    query = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if not key.lower().startswith("utm_") and key not in ("gclid", "fbclid"):
            query.append((key, value))
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path,
            urlencode(query),
            "",
        )
    )


def decide(analysis, matching, criteria, complete, opened, facts):
    statuses = []
    wanted = criteria.get("employment_type")
    if wanted:
        from app.services.rules import employment_kind

        actual = employment_kind(analysis)
        statuses.append(
            "unknown"
            if actual == "unknown"
            else "meets"
            if actual == wanted
            else "conflict"
        )
    covered_requirements = set()
    covered_criteria = set()
    for assessment in matching["assessments"]:
        status = assessment["status"]
        for fact_id in assessment["fact_ids"]:
            if fact_id not in facts:
                raise ValueError("EVIDENCE_INVALID：匹配引用未知事实")
        index = assessment["requirement_index"]
        if index is not None:
            if index < 0 or index >= len(analysis["requirements"]):
                raise ValueError("EVIDENCE_INVALID")
            covered_requirements.add(index)
            if analysis["requirements"][index]["strength"] == "required":
                availability_from_intent = False
                if (
                    assessment.get("availability_verified")
                    and analysis["requirements"][index]["category"] == "duration"
                ):
                    availability_from_intent = True
                for criterion in criteria["rules"]:
                    if (
                        criterion["id"] == assessment.get("criterion_id")
                        and criterion["field"] in ("start_date", "end_date")
                        and analysis["requirements"][index]["category"]
                        == criterion["field"]
                    ):
                        availability_from_intent = True
                if (
                    status == "meets"
                    and not assessment["fact_ids"]
                    and not availability_from_intent
                ):
                    status = "unknown"
                    assessment["status"] = "unknown"
                statuses.append(status)
        criterion_id = assessment["criterion_id"]
        if criterion_id:
            for criterion in criteria["rules"]:
                if criterion["id"] == criterion_id:
                    covered_criteria.add(criterion_id)
                    if criterion["mode"] == "hard":
                        statuses.append(status)
    for index, requirement in enumerate(analysis["requirements"]):
        if requirement["strength"] == "required" and index not in covered_requirements:
            statuses.append("unknown")
    for criterion in criteria["rules"]:
        if criterion["mode"] == "hard" and criterion["id"] not in covered_criteria:
            statuses.append("unknown")
    if opened is False or "conflict" in statuses:
        return "excluded", None
    if (
        not complete
        or opened is not True
        or "unknown" in statuses
        or "limited" in statuses
        or not analysis["responsibilities"]
    ):
        return "pending", None
    priority = "P3"
    if matching["profile_fit"] == "direct" and matching["preference_fit"] == "strong":
        priority = "P1"
    elif (
        matching["profile_fit"] in ("direct", "transferable")
        and matching["preference_fit"] != "weak"
    ):
        priority = "P2"
    return "qualified", priority


async def assess(task_id, request):
    text = request.get("jd_text") or ""
    url = request.get("url")
    complete = request.get("declared_complete", False)
    opened = request.get("user_reported_open")
    if not text:
        from app.tools.web_read import read_public

        from app.tools.gateway import gateway, tool_data

        source = tool_data(await gateway.read_job(url))
        text = source["raw_text"]
        complete = source["completeness"] == "full"
        if source["open_status"] == "open":
            opened = True
        if source["open_status"] == "closed":
            opened = False
    saved_profile = profile(request["profile_revision_id"])
    facts = fact_index(saved_profile)
    from app.skills.job_analysis.handler import run as analyze
    from app.skills.job_matching.handler import run as match

    from app.harness.budget import stage

    stage("读取与分析岗位")
    from app.skills.contracts import unwrap

    # Validate evidence before matching. One fresh extraction can repair model
    # paraphrasing; invalid evidence is never accepted to make the task look green.
    from app.services.evidence import canonical_analysis, quoted_date_matches

    for attempt in range(2):
        analysis = unwrap(await analyze(text))
        try:
            from app.services.evidence import source_quote

            quote = analysis.get("employment_type_quote")
            if analysis.get("employment_type", "unknown") != "unknown":
                original = source_quote(quote, text)
                if original is None:
                    analysis["employment_type"] = "unknown"
                    analysis["employment_type_quote"] = None
                else:
                    analysis["employment_type_quote"] = original
            canonical_analysis(analysis, text, "validation")
            for requirement in analysis["requirements"]:
                if not requirement["quote"] or requirement["quote"] not in text:
                    raise ValueError("EVIDENCE_INVALID：岗位依据必须与原文一致")
            for field in ("deadline", "posted_date"):
                value = analysis.get(field)
                quote = analysis.get(field + "_quote")
                if value and (
                    not quote
                    or quote not in text
                    or not quoted_date_matches(value, quote)
                ):
                    raise ValueError("EVIDENCE_INVALID：日期缺少一致的原文依据")
            break
        except ValueError as error:
            if attempt == 1 or "EVIDENCE_INVALID" not in str(error):
                raise
    for requirement in analysis["requirements"]:
        if not requirement["quote"] or requirement["quote"] not in text:
            raise ValueError("EVIDENCE_INVALID：岗位依据必须与原文一致")
    from datetime import date

    for field in ("deadline", "posted_date"):
        value = analysis.get(field)
        quote = analysis.get(field + "_quote")
        if value:
            parsed = date.fromisoformat(value)
            if field == "deadline" and parsed < date.today():
                opened = False
    matching = unwrap(await match(analysis, request["criteria"], list(facts.values())))
    from app.services.rules import deterministic_assessments

    objective = deterministic_assessments(analysis, request["criteria"], facts)
    for assessment in matching["assessments"]:
        assessment["id"] = uid()
    for field in ("resume_reasons", "preference_reasons"):
        for reason in matching[field]:
            if isinstance(reason, dict) and "assessment_indices" in reason:
                ids = []
                for index in reason["assessment_indices"]:
                    if index < 0 or index >= len(matching["assessments"]):
                        raise ValueError("EVIDENCE_INVALID：理由引用未知评估项")
                    ids.append(matching["assessments"][index]["id"])
                reason["assessment_ids"] = ids
                reason.pop("assessment_indices")
    for item in objective:
        replaced = False
        for index, previous in enumerate(matching["assessments"]):
            same_requirement = (
                item["requirement_index"] is not None
                and previous["requirement_index"] == item["requirement_index"]
            )
            same_criterion = (
                item["criterion_id"] is not None
                and previous["criterion_id"] == item["criterion_id"]
            )
            if same_requirement or same_criterion:
                item["id"] = previous["id"]
                matching["assessments"][index] = item
                replaced = True
                break
        if not replaced:
            item["id"] = uid()
            matching["assessments"].append(item)
    stage("岗位匹配评估")
    source_id = uid()
    for index, requirement in enumerate(analysis["requirements"]):
        requirement["id"] = uid()
        start = text.find(requirement["quote"])
        requirement["source_refs"] = [
            {
                "source_id": source_id,
                "start": start,
                "end": start + len(requirement["quote"]),
                "quote": requirement["quote"],
            }
        ]
    for assessment in matching["assessments"]:
        assessment.setdefault("id", uid())
        assessment["fact_refs"] = []
        for fact_id in assessment["fact_ids"]:
            assessment["fact_refs"].append(
                {
                    "profile_revision_id": request["profile_revision_id"],
                    "fact_id": fact_id,
                }
            )
        index = assessment["requirement_index"]
        assessment["requirement_id"] = (
            analysis["requirements"][index]["id"] if index is not None else None
        )
        assessment["source_refs"] = (
            analysis["requirements"][index]["source_refs"] if index is not None else []
        )
        assessment["relation"] = "direct" if assessment["status"] == "meets" else "none"
    eligibility, priority = decide(
        analysis, matching, request["criteria"], complete, opened, facts
    )
    aliases = []
    if url:
        aliases.append(canonical(url))
    from app.tools.web_read import greenhouse_address

    endpoint = greenhouse_address(url) if url else None
    if endpoint:
        aliases.append(endpoint)
    if not request.get("jd_text") and source.get("final_url"):
        aliases.append(canonical(source["final_url"]))
    candidate_key = endpoint or canonical(url) or digest(text)
    from app.services.evidence import canonical_analysis, canonical_matching

    analysis = canonical_analysis(analysis, text, source_id)
    analysis["application_channel"] = "webpage" if url else "unknown"
    analysis["application_url"] = url
    matching = canonical_matching(
        matching,
        analysis,
        request["profile_revision_id"],
        request["criteria"],
        eligibility,
        priority,
    )
    from app.services.rules import employment_kind

    category_unknown = False
    if request["criteria"].get("employment_type"):
        kind = employment_kind(analysis)
        if kind == "unknown":
            category_unknown = True
            matching["gaps"].append(
                "岗位未披露可核实的求职分类，不能假定符合所选分类。"
            )
            matching.setdefault("missing_items", []).append(
                {
                    "field": "employment_type",
                    "reason": "岗位分类未知",
                    "question": "需核实岗位属于实习、兼职、全职或合同工作。",
                }
            )
        elif kind != request["criteria"]["employment_type"]:
            matching["gaps"].append("岗位分类与所选求职分类不一致。")
    if not aliases:
        aliases.append(candidate_key)
    if not complete:
        matching.setdefault("missing_items", []).append(
            {
                "field": "completeness",
                "reason": "岗位正文不完整",
                "question": "请补充完整 JD",
            }
        )
    if opened is None:
        matching.setdefault("missing_items", []).append(
            {
                "field": "open_status",
                "reason": "开放状态未知",
                "question": "请提供当前可申请的原始依据",
            }
        )
    job_id = None
    with connect() as db:
        task = db.execute(
            "SELECT status FROM task_runs WHERE id=?", (task_id,)
        ).fetchone()
        if task["status"] == "cancelling":
            return None
        placeholders = ",".join("?" for alias in aliases)
        matches = db.execute(
            "SELECT DISTINCT jobs.* FROM jobs,json_each(jobs.aliases_json) WHERE json_each.value IN ("
            + placeholders
            + ")",
            aliases,
        ).fetchall()
        if len(matches) > 1:
            raise ValueError(
                "IDENTITY_CONFLICT：多个历史岗位别名冲突，需人工核对，未合并历史"
            )
        existing = matches[0] if matches else None
        evaluation_id = None
        if eligibility == "qualified" or existing:
            job_id = existing["id"] if existing else uid()
            timestamp = now()
            if not existing:
                db.execute(
                    "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        job_id,
                        candidate_key,
                        encode(aliases),
                        analysis["company"] or "未识别公司",
                        analysis["title"] or "未识别职位",
                        ", ".join(analysis["locations"]) or None,
                        url,
                        url,
                        None,
                        None,
                        timestamp,
                        timestamp,
                    ),
                )
            snapshot = {
                "schema_version": "1.0",
                "raw_text": text,
                "completeness": "full" if complete else "partial",
                "source_kind": "user_paste" if request.get("jd_text") else "official",
                "source_url": url,
                "application_url": url,
                "open_status": "open"
                if opened is True
                else "closed"
                if opened is False
                else "unknown",
                "open_evidence": None,
            }
            if opened is not None:
                if request.get("jd_text"):
                    snapshot["open_evidence"] = {"kind": "user_report"}
                else:
                    snapshot["open_evidence"] = dict(
                        source.get("open_evidence")
                        or {"kind": "jd_deadline" if opened is False else "page"}
                    )
            snapshot["raw_format"] = "plain_text"
            snapshot["final_url"] = (
                url if request.get("jd_text") else source.get("final_url", url)
            )
            snapshot["provider"] = "greenhouse" if endpoint else None
            snapshot["tenant"] = (
                endpoint.split("/boards/")[1].split("/")[0] if endpoint else None
            )
            snapshot["external_job_id"] = (
                endpoint.rsplit("/", 1)[-1] if endpoint else None
            )
            snapshot["locations"] = analysis["locations"]
            snapshot["posted_date"] = analysis.get("posted_date")
            snapshot["deadline"] = analysis.get("deadline")
            source_hash = digest(snapshot)
            snapshot["fetched_at"] = timestamp
            if snapshot["open_evidence"]:
                snapshot["open_evidence"].setdefault("url", snapshot["final_url"])
                snapshot["open_evidence"].update(quote=None, observed_at=timestamp)
            old = db.execute(
                "SELECT id FROM job_snapshots WHERE job_id=? AND source_hash=?",
                (job_id, source_hash),
            ).fetchone()
            snapshot_id = old["id"] if old else source_id
            for collection in ("requirements", "responsibilities", "keywords"):
                for item in analysis[collection]:
                    for reference in item["source_refs"]:
                        reference["source_id"] = snapshot_id
            for assessment in matching["assessments"]:
                for reference in assessment["source_refs"]:
                    reference["source_id"] = snapshot_id
            if existing:
                merged = json.loads(existing["aliases_json"])
                for alias in aliases:
                    if alias not in merged:
                        merged.append(alias)
                db.execute(
                    "UPDATE jobs SET aliases_json=? WHERE id=?",
                    (encode(merged), job_id),
                )
            if not old:
                db.execute(
                    "INSERT INTO job_snapshots VALUES (?,?,?,?,?)",
                    (snapshot_id, job_id, source_hash, encode(snapshot), timestamp),
                )
            key = digest(
                [
                    snapshot_id,
                    request["profile_revision_id"],
                    request["criteria"],
                    RULES_VERSION,
                ]
            )
            old_eval = db.execute(
                "SELECT id FROM job_evaluations WHERE evaluation_key=?", (key,)
            ).fetchone()
            evaluation_id = old_eval["id"] if old_eval else uid()
            matching["sort_tuple"][-1] = job_id
            if not old_eval:
                db.execute(
                    "INSERT INTO job_evaluations VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        evaluation_id,
                        job_id,
                        snapshot_id,
                        request["profile_revision_id"],
                        encode(request["criteria"]),
                        key,
                        eligibility,
                        priority,
                        encode({"analysis": analysis, "matching": matching}),
                        timestamp,
                    ),
                )
            db.execute(
                "UPDATE jobs SET latest_snapshot_id=?,latest_evaluation_id=?,last_seen_at=? WHERE id=?",
                (snapshot_id, evaluation_id, timestamp, job_id),
            )
        missing_questions = []
        for item in matching.get("missing_items", []):
            if item["question"] not in missing_questions:
                missing_questions.append(item["question"])
        summary_reasons = []
        for gap in matching["gaps"]:
            if gap not in missing_questions and gap not in summary_reasons:
                summary_reasons.append(gap)
        summary = {
            "reasons": summary_reasons,
            "missing_items": missing_questions,
            "resume_reasons": [reason["text"] for reason in matching["resume_reasons"]],
            "preference_reasons": [
                reason["text"] for reason in matching["preference_reasons"]
            ],
            "known_information": matching.get("known_information", []),
            "optional_items": [
                item["question"] for item in matching.get("optional_items", [])
            ],
        }
        actions = []
        if eligibility == "pending":
            if not complete or opened is None or category_unknown:
                actions.append("source")
            for item in matching.get("missing_items", []):
                action = item.get("origin")
                if (
                    action in ("source", "profile", "preferences")
                    and action not in actions
                ):
                    actions.append(action)
        summary["actions"] = actions
        if opened is False:
            summary["error_code"] = "JOB_CLOSED"
        db.execute(
            "INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(task_id,candidate_key) DO UPDATE SET "
            "source_url=excluded.source_url,company=excluded.company,title=excluded.title,"
            "outcome=excluded.outcome,summary_json=excluded.summary_json,job_id=excluded.job_id,"
            "evaluation_id=excluded.evaluation_id,updated_at=excluded.updated_at",
            (
                uid(),
                task_id,
                candidate_key,
                url,
                analysis["company"]
                or (source.get("company") if not request.get("jd_text") else None),
                analysis["title"]
                or (source.get("title") if not request.get("jd_text") else None)
                or request.get("source_title"),
                eligibility,
                encode(summary),
                job_id,
                evaluation_id,
                now(),
                now(),
            ),
        )
        checkpoint = json.loads(
            db.execute(
                "SELECT checkpoint_json FROM task_runs WHERE id=?", (task_id,)
            ).fetchone()[0]
        )
        completed = checkpoint.setdefault("completed_items", [])
        if candidate_key not in completed:
            completed.append(candidate_key)
        if url and canonical(url) not in completed:
            completed.append(canonical(url))
        counters = {}
        for count in db.execute(
            "SELECT outcome,COUNT(*) AS total FROM candidates WHERE task_id=? GROUP BY outcome",
            (task_id,),
        ):
            counters[count["outcome"]] = count["total"]
        checkpoint["counters"] = counters
        db.execute(
            "UPDATE task_runs SET checkpoint_json=?,updated_at=? WHERE id=?",
            (encode(checkpoint), now(), task_id),
        )
    return {"job_id": job_id, "outcome": eligibility}


def job_view(row):
    evaluation = one(
        "SELECT * FROM job_evaluations WHERE id=?", (row["latest_evaluation_id"],)
    )
    payload = json.loads(evaluation["payload_json"])
    row["priority"] = evaluation["priority"]
    row["eligibility"] = evaluation["eligibility"]
    row.update(payload)
    row["criteria"] = json.loads(evaluation["criteria_json"])
    row["profile_revision_id"] = evaluation["profile_revision_id"]
    row["snapshot"] = json.loads(
        one(
            "SELECT payload_json FROM job_snapshots WHERE id=?",
            (row["latest_snapshot_id"],),
        )["payload_json"]
    )
    from app.services.evidence import canonical_analysis, canonical_matching

    row["analysis"] = canonical_analysis(
        row["analysis"],
        row["snapshot"]["raw_text"],
        row["latest_snapshot_id"],
        strict=False,
    )
    row["matching"] = canonical_matching(
        row["matching"],
        row["analysis"],
        evaluation["profile_revision_id"],
        row["criteria"],
        evaluation["eligibility"],
        evaluation["priority"],
        row["id"],
    )
    row["stale_reasons"] = []
    if profile()["revision_id"] != evaluation["profile_revision_id"]:
        row["stale_reasons"].append("个人资料已有新版本，请重新评估")
    row["evaluated_at"] = evaluation["evaluated_at"]
    row["deadline"] = row["snapshot"].get("deadline")
    row["main_gap"] = row["matching"]["gaps"][0] if row["matching"]["gaps"] else None
    row["criteria_label"] = "匹配条件保存于 " + evaluation["evaluated_at"]
    row["preparation_state"] = "not_started"
    from app.services.applications import application_view

    drafts = many(
        "SELECT * FROM application_drafts WHERE job_id=? ORDER BY updated_at DESC",
        (row["id"],),
    )
    for draft in drafts:
        state = application_view(draft)["display_status"]
        if row["preparation_state"] == "not_started" or state == "submitted":
            row["preparation_state"] = state
    return row
