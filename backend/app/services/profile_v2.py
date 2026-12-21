"""Immutable V2 profile versions and lossless, model-free V1 projections."""

import json

from app.repositories.db import data_dir, encode, now, uid
from app.schemas.v2 import Period, Preferences, ProfilePayload
from fastapi import HTTPException


def legacy_value(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            parts.append(legacy_value(item))
        return "、".join(parts)
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            parts.append(str(key) + ": " + legacy_value(item))
        return "；".join(parts)
    if value is None:
        return ""
    return str(value)


def migrate_legacy(db):
    if db.execute("SELECT 1 FROM v2_meta WHERE key='legacy_migrated'").fetchone():
        return
    # Old queued tasks keep their original payload and remain paused; the new UI
    # must never spend calls on an invisible V1 generation pipeline after upgrade.
    db.execute(
        "UPDATE task_runs SET status='interrupted' WHERE status='queued' AND json_extract(input_json,'$.flow_version') IS NULL"
    )
    latest = db.execute(
        "SELECT * FROM profile_revisions ORDER BY revision_no DESC LIMIT 1"
    ).fetchone()
    if latest and not db.execute("SELECT 1 FROM v2_profiles").fetchone():
        basic = json.loads(latest["basic_json"])
        knowledge = json.loads((data_dir() / latest["knowledge_path"]).read_text())
        payload = ProfilePayload().model_dump()
        for fact in basic.get("contact", []):
            if (
                fact.get("state") == "confirmed"
                and fact.get("field") in payload["contact"]
            ):
                payload["contact"][fact["field"]] = legacy_value(fact.get("value"))
        for key in ("education", "experiences", "skills", "awards"):
            groups = (
                basic.get(key, []) if key == "education" else knowledge.get(key, [])
            )
            for group in groups:
                names = []
                details = []
                period = {"start": "", "end": "", "ongoing": False}
                for fact in group.get("facts", []):
                    if fact.get("state") != "confirmed" or fact.get("value") is None:
                        continue
                    field = fact["field"]
                    value = fact["value"]
                    if field in (
                        "start",
                        "end",
                        "start_date",
                        "end_date",
                    ) and isinstance(value, dict):
                        value = value.get("value")
                    text = legacy_value(value)
                    if field in (
                        "name",
                        "title",
                        "school",
                        "institution",
                        "university",
                        "degree",
                        "major",
                        "organization",
                        "company",
                        "role",
                        "skill",
                        "skill_name",
                        "project_name",
                    ):
                        names.append(text)
                    elif field in ("start_date", "start"):
                        period["start"] = text
                    elif field in ("end_date", "end"):
                        if text.strip().lower() in ("present", "current", "至今"):
                            period["ongoing"] = True
                        else:
                            period["end"] = text
                    else:
                        details.append(field + ": " + text)
                if not names and not details:
                    continue
                destination = "experiences" if key == "awards" else key
                record = {
                    "id": group["id"],
                    "name": " · ".join(names),
                    "description": "\n".join(details),
                }
                if key != "skills":
                    # Preserve an inconsistent old range without silently changing its dates.
                    try:
                        record["period"] = Period.model_validate(period).model_dump()
                    except ValueError:
                        record["period"] = {"start": "", "end": "", "ongoing": False}
                        record["description"] += (
                            "\n原经历时间：" + period["start"] + " 至 " + period["end"]
                        )
                payload[destination].append(record)
        db.execute(
            "INSERT INTO v2_profiles VALUES (?,?,?,?)",
            (uid(), 1, encode(payload), now()),
        )
    old = db.execute("SELECT * FROM preferences WHERE id=1").fetchone()
    if old and not db.execute("SELECT 1 FROM v2_preferences").fetchone():
        source = json.loads(old["payload_json"])
        result = Preferences().model_dump()
        result["employment_type"] = source.get("employment_type")
        result["target_count"] = source.get("target_qualified", 10)
        result["notes"] = source.get("notes", "")
        operators = {
            "any_of": "满足其中之一：",
            "none_of": "排除：",
            "equals": "为：",
            "on_or_after": "不早于：",
            "on_or_before": "不晚于：",
            "at_least": "至少：",
            "range": "范围：",
        }
        for rule in source.get("rules", []):
            value = rule.get("value")
            if rule["field"] == "pay" and isinstance(value, dict):
                text = (
                    str(value.get("amount", ""))
                    + " "
                    + str(value.get("currency", ""))
                    + " / "
                    + str(value.get("unit", ""))
                )
            else:
                text = legacy_value(value)
            if rule["field"] == "duration_weeks":
                text += " 周"
            result["rules"].append(
                {
                    "field": rule["field"],
                    "mode": rule["mode"],
                    "text": operators.get(rule.get("operator"), "") + text,
                }
            )
        db.execute(
            "INSERT INTO v2_preferences VALUES (1,?,?,?)", (1, encode(result), now())
        )
    db.execute("INSERT INTO v2_meta VALUES ('legacy_migrated','1')")


def profile_view(db, revision_id=None):
    if revision_id:
        row = db.execute(
            "SELECT * FROM v2_profiles WHERE id=?", (revision_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "资料版本不存在")
    else:
        row = db.execute(
            "SELECT * FROM v2_profiles ORDER BY revision_no DESC LIMIT 1"
        ).fetchone()
    payload = json.loads(row["payload_json"]) if row else ProfilePayload().model_dump()
    last_save = row["created_at"] if row else ""
    task = db.execute(
        "SELECT id FROM task_runs WHERE kind='profile_import' AND json_extract(input_json,'$.flow_version')=2 AND (status IN ('queued','running') OR (status IN ('succeeded','interrupted','failed') AND updated_at>?)) ORDER BY created_at DESC LIMIT 1",
        (last_save,),
    ).fetchone()
    return dict(
        payload,
        revision_id=row["id"] if row else None,
        revision_no=row["revision_no"] if row else 0,
        import_task_id=task["id"] if task else None,
    )


def save_profile(db, body):
    latest = db.execute(
        "SELECT id,revision_no FROM v2_profiles ORDER BY revision_no DESC LIMIT 1"
    ).fetchone()
    if body.base_revision_id != (latest["id"] if latest else None):
        raise HTTPException(
            409, "资料已有新版本，当前编辑已保留；请重新打开资料后合并保存"
        )
    payload = body.model_dump(exclude={"base_revision_id"})
    previous_ids = set()
    if latest:
        previous = json.loads(
            db.execute(
                "SELECT payload_json FROM v2_profiles WHERE id=?", (latest["id"],)
            ).fetchone()[0]
        )
        for key in ("education", "experiences", "skills"):
            for record in previous[key]:
                previous_ids.add(record["id"])
    used = set()
    for key in ("education", "experiences", "skills"):
        for record in payload[key]:
            identifier = record.get("id")
            if identifier in used:
                raise HTTPException(422, "存在重复条目，请重新添加")
            if identifier not in previous_ids:
                identifier = uid()
            record["id"] = identifier
            used.add(identifier)
    revision = uid()
    number = latest["revision_no"] + 1 if latest else 1
    db.execute(
        "INSERT INTO v2_profiles VALUES (?,?,?,?)",
        (revision, number, encode(payload), now()),
    )
    return profile_view(db, revision)


def preferences_view(db):
    row = db.execute("SELECT * FROM v2_preferences WHERE id=1").fetchone()
    payload = json.loads(row["payload_json"]) if row else Preferences().model_dump()
    return dict(payload, version=row["version"] if row else 0)


def save_preferences(db, body):
    previous = preferences_view(db)
    if previous["version"] != body.base_version:
        raise HTTPException(409, "求职意愿已有新版本，请重新加载后保存")
    payload = body.model_dump(exclude={"base_version"})
    active_rules = []
    for rule in payload["rules"]:
        if rule["text"].strip():
            active_rules.append(rule)
    payload["rules"] = active_rules
    version = previous["version"] + 1
    db.execute(
        "INSERT OR REPLACE INTO v2_preferences VALUES (1,?,?,?)",
        (version, encode(payload), now()),
    )
    return dict(payload, version=version)
