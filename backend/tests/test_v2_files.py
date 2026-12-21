import io

import pymupdf
import pytest
from app.services import flow_v2
from docx import Document
from test_v2 import client as client
from test_v2 import tick, write


@pytest.mark.parametrize("kind", ["pdf", "docx", "scan", "empty"])
def test_file_import_one_model_call_and_empty_file_zero(client, monkeypatch, kind):
    calls = []

    async def model(purpose, payload, schema):
        calls.append(payload["text"])
        assert "Python" in payload["text"]
        return {
            "contact": {},
            "education": [],
            "experiences": [
                {
                    "name": "Python project",
                    "period": {"start": "2026-06", "end": "", "ongoing": True},
                    "description": "Built Python tools.",
                }
            ],
            "skills": [],
        }

    monkeypatch.setattr(flow_v2, "generate_once", model)
    suffix = ".pdf"
    mime = "application/pdf"
    if kind == "docx":
        document = Document()
        document.add_paragraph("Fictional applicant built Python tools.")
        buffer = io.BytesIO()
        document.save(buffer)
        content = buffer.getvalue()
        suffix = ".docx"
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        with pymupdf.open() as document:
            page = document.new_page()
            if kind != "empty":
                page.insert_text(
                    (72, 100), "Fictional applicant built Python tools.", fontsize=18
                )
            if kind == "scan":
                image = page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
                with pymupdf.open() as scanned:
                    scan = scanned.new_page()
                    scan.insert_image(scan.rect, stream=image)
                    content = scanned.tobytes()
            else:
                content = document.tobytes()
    response = client.post(
        "/api/v1/artifacts/import",
        files={"file": ("fictional" + suffix, content, mime)},
    )
    assert response.status_code == 201, response.text
    artifact = response.json()["data"]["artifact_id"]
    accepted = write(client, "/profile/imports", {"artifact_id": artifact})
    assert accepted.status_code == 202
    tick(client)
    task = client.get("/api/v2/tasks/" + accepted.json()["data"]["task_id"]).json()[
        "data"
    ]
    if kind == "empty":
        assert task["status"] == "failed" and not calls
        assert not task["unknown_response"]
    else:
        assert task["status"] == "succeeded", task
        assert len(calls) == 1
        assert task["profile"]["experiences"][0]["period"]["start"] == "2026-06"
        assert "extracted_text" not in task and "source" not in task
