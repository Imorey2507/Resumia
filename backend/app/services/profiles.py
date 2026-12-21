import json
import os
from fastapi import HTTPException
from app.repositories.db import connect, one, uid, now, data_dir, encode, digest
from app.schemas.domain import Basic, Knowledge


def profile(revision_id=None):
    row = (
        one("SELECT * FROM profile_revisions WHERE id=?", (revision_id,))
        if revision_id
        else one("SELECT * FROM profile_revisions ORDER BY revision_no DESC LIMIT 1")
    )
    if not row:
        if revision_id:
            raise HTTPException(404, "资料版本不存在")
        return {
            "revision_id": None,
            "revision_no": 0,
            "basic": Basic().model_dump(),
            "knowledge": Knowledge().model_dump(),
            "writing_style_md": "",
        }
    return {
        "revision_id": row["id"],
        "revision_no": row["revision_no"],
        "basic": json.loads(row["basic_json"]),
        "knowledge": json.loads((data_dir() / row["knowledge_path"]).read_text()),
        "writing_style_md": (data_dir() / row["style_path"]).read_text(),
    }


def save_profile(request):
    value = request.model_dump()
    previous = profile()
    known = set()
    previous_groups = list(previous["basic"]["education"])
    for key in ("experiences", "skills", "awards"):
        previous_groups.extend(previous["knowledge"][key])
    for fact in previous["basic"]["contact"] + previous["basic"]["application_facts"]:
        known.add(fact["id"])
    for group in previous_groups:
        known.add(group["id"])
        for fact in group["facts"]:
            known.add(fact["id"])
    groups = list(value["basic"]["education"])
    for key in ("experiences", "skills", "awards"):
        groups.extend(value["knowledge"][key])
    remapping = {}
    facts = list(value["basic"]["contact"]) + list(value["basic"]["application_facts"])
    for group in groups:
        if group["id"] not in known:
            replacement = uid()
            remapping[group["id"]] = replacement
            group["id"] = replacement
        facts.extend(group["facts"])
    for fact in facts:
        if fact["id"] not in known:
            fact["id"] = uid()
        artifact_id = fact["source"].get("artifact_id")
        if artifact_id and not one(
            "SELECT id FROM artifacts WHERE id=?", (artifact_id,)
        ):
            raise HTTPException(422, "事实来源文件不属于当前用户")
    for skill in value["knowledge"]["skills"]:
        skill["experience_ids"] = [
            remapping.get(identifier, identifier)
            for identifier in skill["experience_ids"]
        ]
    for collection in ("contact", "application_facts"):
        confirmed = {}
        for fact in value["basic"][collection]:
            if fact["state"] == "confirmed" and fact["value"] is not None:
                if (
                    fact["field"] in confirmed
                    and confirmed[fact["field"]] != fact["value"]
                ):
                    raise HTTPException(
                        422, "同一基础事实存在相互冲突的已确认值，请合并或保留一项"
                    )
                confirmed[fact["field"]] = fact["value"]
    revision_id = uid()
    folder = data_dir() / "profile" / ("rev_" + revision_id)
    temporary = folder.with_name(".tmp_" + revision_id)
    temporary.mkdir(parents=True)
    (temporary / "knowledge.json").write_text(encode(value["knowledge"]))
    (temporary / "writing_style.md").write_text(value["writing_style_md"])
    os.replace(temporary, folder)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        latest = db.execute(
            "SELECT id,revision_no FROM profile_revisions ORDER BY revision_no DESC LIMIT 1"
        ).fetchone()
        current_id = latest["id"] if latest else None
        if current_id != request.base_revision_id:
            raise HTTPException(409, "资料已有新版本，请保留当前编辑并重新加载比较")
        number = latest["revision_no"] + 1 if latest else 1
        db.execute(
            "INSERT INTO profile_revisions VALUES (?,?,?,?,?,?,?)",
            (
                revision_id,
                number,
                encode(value["basic"]),
                str((folder / "knowledge.json").relative_to(data_dir())),
                str((folder / "writing_style.md").relative_to(data_dir())),
                digest(value),
                now(),
            ),
        )
    return profile(revision_id)


def fact_index(value):
    facts = []
    basic = value["basic"]
    facts.extend(basic["contact"])
    facts.extend(basic["application_facts"])
    groups = list(basic["education"])
    for key in ("experiences", "skills", "awards"):
        groups.extend(value["knowledge"][key])
    for group in groups:
        facts.extend(group["facts"])
    result = {}
    for fact in facts:
        if fact["state"] == "confirmed" and fact["value"] is not None:
            result[fact["id"]] = fact
    return result
