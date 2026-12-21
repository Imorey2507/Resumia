"""Upgrade, restart and rollback a disposable V1 database AND its referenced files."""

import hashlib
from pathlib import Path

import pymupdf
from app.main import download
from app.repositories.db import ROOT, connect, data_dir, encode, init, now, one, uid
from app.schemas.domain import ProfileSave
from app.services.flow_v2 import completed
from app.services.profile_v2 import preferences_view, profile_view
from app.services.profiles import save_profile


def test_v1_upgrade_backup_restart_rollback_preserves_profile_and_pdf(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with connect() as db:
        db.executescript((ROOT / "backend/migrations/001_initial.sql").read_text())
        db.executescript((ROOT / "backend/migrations/002_work.sql").read_text())
        db.execute("PRAGMA user_version=2")
    source = {"kind": "user_input"}
    education_id = uid()
    profile = save_profile(
        ProfileSave.model_validate(
            {
                "base_revision_id": None,
                "basic": {
                    "contact": [
                        {
                            "id": uid(),
                            "field": "full_name",
                            "value": "Taylor",
                            "state": "confirmed",
                            "source": source,
                        }
                    ],
                    "education": [
                        {
                            "id": education_id,
                            "facts": [
                                {
                                    "id": uid(),
                                    "field": "school",
                                    "value": "Example University",
                                    "state": "confirmed",
                                    "source": source,
                                },
                                {
                                    "id": uid(),
                                    "field": "degree",
                                    "value": "B.S.",
                                    "state": "confirmed",
                                    "source": source,
                                },
                                {
                                    "id": uid(),
                                    "field": "start_date",
                                    "value": {"value": "2026-06", "precision": "month"},
                                    "state": "confirmed",
                                    "source": source,
                                },
                                {
                                    "id": uid(),
                                    "field": "GPA",
                                    "value": "4.0",
                                    "state": "pending",
                                    "source": source,
                                },
                            ],
                        }
                    ],
                },
                "knowledge": {},
            }
        )
    )
    work_id, job_id, snapshot_id, resume_id, artifact_id = (
        uid(),
        uid(),
        uid(),
        uid(),
        uid(),
    )
    pdf_path = data_dir() / "artifacts" / "legacy.pdf"
    pdf_path.parent.mkdir(parents=True)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Legacy published resume")
        pdf.save(pdf_path)
    content = pdf_path.read_bytes()
    with connect() as db:
        db.execute(
            "INSERT INTO work_runs VALUES (?,?,?,?,?)",
            (work_id, "Old work", "active", now(), now()),
        )
        db.execute(
            "INSERT INTO jobs (id,identity_key,aliases_json,company,title,first_seen_at,last_seen_at) VALUES (?,?,?,?,?,?,?)",
            (job_id, "legacy", "[]", "Legacy Co", "Intern", now(), now()),
        )
        db.execute(
            "INSERT INTO job_snapshots VALUES (?,?,?,?,?)",
            (snapshot_id, job_id, "legacy-hash", "{}", now()),
        )
        db.execute(
            "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?)",
            (
                artifact_id,
                "resume_pdf",
                "artifacts/legacy.pdf",
                "legacy.pdf",
                "application/pdf",
                len(content),
                hashlib.sha256(content).hexdigest(),
                now(),
            ),
        )
        db.execute(
            "INSERT INTO resume_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                resume_id,
                job_id,
                snapshot_id,
                profile["revision_id"],
                1,
                None,
                "legacy-resume",
                "generated",
                "{}",
                "{}",
                "passed",
                artifact_id,
                now(),
            ),
        )
        db.execute(
            "INSERT INTO publications VALUES (?,?,?,?,?,?)",
            (
                uid(),
                work_id,
                resume_id,
                encode(
                    {
                        "resume": {
                            "pdf_artifact_id": artifact_id,
                            "export_allowed": True,
                        },
                        "job": {"title": "Intern", "company": "Legacy Co"},
                    }
                ),
                "legacy-publication",
                now(),
            ),
        )
        db.execute(
            "INSERT INTO preferences VALUES (1,?,?,?)",
            (
                3,
                encode(
                    {
                        "target_qualified": 250,
                        "max_items": 300,
                        "max_rounds": 5,
                        "employment_type": None,
                        "rules": [
                            {
                                "field": "company_exclusion",
                                "mode": "hard",
                                "operator": "none_of",
                                "value": ["Example"],
                            },
                            {
                                "field": "pay",
                                "mode": "preference",
                                "operator": "at_least",
                                "value": {
                                    "amount": 25,
                                    "currency": "USD",
                                    "unit": "hour",
                                },
                            },
                        ],
                    }
                ),
                now(),
            ),
        )
    init()
    with connect() as db:
        view = profile_view(db)
        preferences = preferences_view(db)
        files = completed(db)
    assert view["contact"]["full_name"] == "Taylor"
    assert view["education"][0]["period"]["start"] == "2026-06"
    assert (
        "Example University" in view["education"][0]["name"]
        and "B.S." in view["education"][0]["name"]
    )
    assert "4.0" not in encode(view)  # old pending facts never become official V2 facts
    assert preferences["target_count"] == 250 and preferences["employment_type"] is None
    assert (
        "排除" in preferences["rules"][0]["text"]
        and "25 USD / hour" in preferences["rules"][1]["text"]
    )
    assert files[0]["items"][0]["organization"] == "Legacy Co"
    assert Path(download(artifact_id).path).read_bytes() == content
    init()
    assert one("SELECT COUNT(*) AS count FROM v2_profiles")["count"] == 1
    assert one("SELECT COUNT(*) AS count FROM profile_revisions")["count"] == 1
    backups = list((tmp_path / "backups").iterdir())
    assert len(backups) == 1
    backup = backups[0]
    assert (backup / "artifacts/legacy.pdf").read_bytes() == content
    # Exercise the shipped restoration command, including repairing referenced files.
    import subprocess
    import sys

    pdf_path.write_bytes(b"corrupted current file")
    restored = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/restore_backup.py"),
            "--backup",
            str(backup),
            "--restore",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Restored database and referenced files" in restored.stdout
    assert one("PRAGMA user_version")["user_version"] == 2
    assert Path(download(artifact_id).path).read_bytes() == content
    init()
    assert one("PRAGMA user_version")["user_version"] == 3
    assert one("SELECT COUNT(*) AS count FROM v2_profiles")["count"] == 1
