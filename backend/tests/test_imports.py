import io
import pytest
import pymupdf
from docx import Document
from app.repositories.db import *
from app.tools.documents import parse_profile_file


@pytest.fixture
def imports(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    init()

    def register(content, suffix):
        identifier = uid()
        path = data_dir() / ("source-" + identifier + suffix)
        path.write_bytes(content)
        mime = (
            "application/pdf"
            if suffix == ".pdf"
            else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        with connect() as db:
            db.execute(
                "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?)",
                (
                    identifier,
                    "import_source",
                    path.name,
                    "source" + suffix,
                    mime,
                    len(content),
                    "fixture-hash",
                    now(),
                ),
            )
        return identifier

    return register


def test_A01_real_pdf_text_import(imports):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Fictional applicant built Python tools.")
        source = imports(pdf.tobytes(), ".pdf")
    result = parse_profile_file(source)
    assert "Fictional applicant built Python tools." in result["extracted_text"]
    assert result["artifact_id"] == source


def test_A01_docx_paragraphs_and_tables(imports):
    document = Document()
    document.add_paragraph("Fictional project experience.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Python"
    table.cell(0, 1).text = "Tools"
    stream = io.BytesIO()
    document.save(stream)
    result = parse_profile_file(imports(stream.getvalue(), ".docx"))
    assert "Fictional project experience." in result["extracted_text"]
    assert "Python | Tools" in result["extracted_text"]


def test_A01_no_text_does_not_invent_ocr(imports):
    with pymupdf.open() as pdf:
        pdf.new_page()
        source = imports(pdf.tobytes(), ".pdf")
    with pytest.raises(ValueError, match="NO_TEXT"):
        parse_profile_file(source)
