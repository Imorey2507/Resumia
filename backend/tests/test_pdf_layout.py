import asyncio
import json
import pytest
from app.repositories.db import *
from app.tools.documents import export_pdf, render
from test_acceptance import domain


@pytest.mark.parametrize(
    "text",
    [
        "https://example.invalid/" + ("long-path-segment" * 25),
        "A" * 450,
        "Measured voltage in μV; β-band analysis; C++17 and Python 3.",
        '<script>alert("fixture")</script> & literal HTML characters',
    ],
)
def test_A07_pdf_layout_boundaries(domain, text):
    row = one("SELECT * FROM resume_versions WHERE id=?", (domain["resume"],))
    document = json.loads(row["content_json"])
    document["header"]["full_name"]["text"] = text
    review = json.loads(row["review_json"])
    review["content_review"].update(
        checked_content_hash=digest(document), conclusion="passed"
    )
    row["content_json"] = encode(document)
    row["review_json"] = encode(review)
    artifact = asyncio.run(export_pdf(row))
    assert one("SELECT * FROM artifacts WHERE id=?", (artifact,))
    if "<script>" in text:
        assert "<script>alert" not in render(document)
        assert "&lt;script&gt;" in render(document)


def test_unreviewed_document_cannot_export(domain):
    row = one("SELECT * FROM resume_versions WHERE id=?", (domain["resume"],))
    review = json.loads(row["review_json"])
    review["content_review"] = {"issues": []}
    row["review_json"] = encode(review)
    with pytest.raises(ValueError):
        asyncio.run(export_pdf(row))
