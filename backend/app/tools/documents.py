import os
from pathlib import Path
import pymupdf as fitz
from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.async_api import async_playwright
from app.repositories.db import *

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape())


def render(document):
    return env.get_template("resume.html").render(document=document)


async def export_pdf(resume):
    document = json.loads(resume["content_json"])
    stored_review = json.loads(resume["review_json"])
    content_review = stored_review.get("content_review", {})
    if content_review.get("checked_content_hash") != digest(
        document
    ) or content_review.get("conclusion") not in ("passed", "advisory"):
        raise ValueError("CONTENT_BLOCKED：当前内容尚未完成检查")
    artifact = await render_pdf_file(document)
    artifact_id = artifact["id"]
    pages = artifact["checks"]["page_count"]
    with connect() as db:
        db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?)", artifact["row"])
        review = json.loads(resume["review_json"])
        review["content_review"]["scope"] = "content_and_file"
        review["file_review"] = {
            "status": "passed",
            "page_count": pages,
            "text_extractable": True,
            "artifact_id": artifact_id,
            "missing_text_ids": [],
            "clipped_text_ids": [],
            "errors": [],
        }
        db.execute(
            "UPDATE resume_versions SET pdf_artifact_id=?,review_json=?,review_status=? WHERE id=?",
            (
                artifact_id,
                encode(review),
                "advisory"
                if pages > 1 or review.get("content_review", {}).get("issues")
                else "passed",
                resume["id"],
            ),
        )
    return artifact_id


def parse_profile_file(artifact_id):
    artifact = one("SELECT * FROM artifacts WHERE id=?", (artifact_id,))
    if not artifact or artifact["kind"] != "import_source":
        raise ValueError("IMPORT_SOURCE_NOT_FOUND")
    path = data_dir() / artifact["relative_path"]
    text = ""
    warnings = []
    if artifact["file_name"].lower().endswith(".pdf"):
        with fitz.open(path) as document:
            if document.needs_pass:
                raise ValueError("PDF_PASSWORD_REQUIRED：请先移除 PDF 密码后再上传。")
            if len(document) > 30:
                raise ValueError(
                    "IMPORT_TOO_LARGE：履历最多支持 30 页，请上传精简版本。"
                )
            pages = []
            scans = []
            for index, page in enumerate(document):
                page_text = page.get_text(sort=True)
                pages.append(page_text)
                if len(page_text.strip()) < 30 and (
                    page.get_images() or page.get_drawings()
                ):
                    scans.append(index)
            if scans:
                from app.harness.budget import stage

                stage("识别扫描件文字（本地 OCR）")
                recognized = ocr_pdf_pages(document, scans)
                for index, page_text in zip(scans, recognized):
                    if page_text.strip():
                        pages[index] = page_text
                warnings.append(
                    "扫描页使用本地 OCR 识别，可能含识别误差，请逐项核对草稿。"
                )
            text = "\n".join(pages)
    elif artifact["file_name"].lower().endswith(".docx"):
        from docx import Document

        document = Document(path)
        for paragraph in document.paragraphs:
            text += paragraph.text + "\n"
        for table in document.tables:
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    cells.append(cell.text)
                text += " | ".join(cells) + "\n"
    else:
        raise ValueError("IMPORT_FORMAT_UNSUPPORTED")
    if not text.strip():
        raise ValueError("NO_TEXT：文件没有可提取文本，请粘贴履历。")
    if len(text) > 120000:
        raise ValueError("IMPORT_TOO_LARGE：提取文本超过 120000 字符，请精简。")
    return {"extracted_text": text, "warnings": warnings, "artifact_id": artifact_id}


def ocr_pdf_pages(document, indices):
    import subprocess
    import sys
    import tempfile

    if sys.platform != "darwin" or not Path("/usr/bin/swift").exists():
        raise ValueError(
            "OCR_UNAVAILABLE：扫描件需要本地 macOS OCR；请上传含文字的 PDF 或粘贴履历。"
        )
    with tempfile.TemporaryDirectory(prefix="resume-ocr-") as folder:
        images = []
        for index in indices:
            path = Path(folder) / (str(index) + ".png")
            document[index].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).save(path)
            images.append(str(path))
        script = ROOT / "scripts" / "ocr_resume.swift"
        try:
            result = subprocess.run(
                ["/usr/bin/swift", str(script), *images],
                capture_output=True,
                text=True,
                timeout=90,
                check=True,
            )
            return json.loads(result.stdout)
        except (subprocess.SubprocessError, ValueError):
            raise ValueError(
                "OCR_FAILED：本地扫描件识别未完成，请重试或粘贴履历文字。"
            ) from None


def document_texts(document):
    values = [document["header"]["full_name"]["text"]]
    for contact in document["header"]["contacts"]:
        values.append(contact["text"])
    for section in document["sections"]:
        values.append(section["title"])
        for entry in section["entries"]:
            for key in ("title", "subtitle", "date_text"):
                if entry.get(key):
                    values.append(entry[key]["text"])
            for bullet in entry["bullets"]:
                values.append(bullet["text"])
    return values


async def render_pdf_file(document):
    """Pure file stage shared by V2. No DB writes, models, remote assets or review."""
    import hashlib
    import unicodedata

    artifact_id = uid()
    folder = data_dir() / "artifacts" / artifact_id
    folder.mkdir(parents=True)
    temporary = folder / "resume.tmp.pdf"
    target = folder / "resume.pdf"
    expected = document_texts(document)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(
                service_workers="block", viewport={"width": 816, "height": 1056}
            )
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            await page.emulate_media(media="print")
            await page.set_content(render(document))
            # Try local spacing and >=10pt type before accepting a longer resume.
            for size in (11, 10.5, 10):
                await page.add_style_tag(
                    content="body{font-size:"
                    + str(size)
                    + "pt;line-height:1.25}h2{margin-top:9pt}li{margin:2pt 0}"
                )
                overflow = await page.evaluate("""() => {
                    const body = document.body.getBoundingClientRect();
                    for (const element of document.querySelectorAll('h1,h2,h3,li,.meta span')) {
                        const bounds = element.getBoundingClientRect();
                        if (bounds.right > body.right + 1 || bounds.left < body.left - 1) return true;
                    }
                    return document.documentElement.scrollWidth > document.documentElement.clientWidth;
                }""")
                await page.pdf(
                    path=str(temporary), format="Letter", print_background=True
                )
                with fitz.open(temporary) as pdf:
                    pages = len(pdf)
                if pages == 1:
                    break
        finally:
            await browser.close()
    extracted = ""
    clipped = False
    with fitz.open(temporary) as pdf:
        for page in pdf:
            extracted += page.get_text()
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        rectangle = fitz.Rect(span["bbox"])
                        if not page.rect.contains(rectangle):
                            clipped = True
        pages = len(pdf)
    normalized = "".join(unicodedata.normalize("NFKC", extracted).split())
    if not normalized or overflow or clipped:
        raise ValueError("PDF 文字或版面检查未通过，请恢复生成步骤")
    for text in expected:
        normalized_expected = "".join(unicodedata.normalize("NFKC", text).split())
        if normalized_expected and normalized_expected not in normalized:
            raise ValueError("PDF 缺少正文文字，请恢复生成步骤")
    from app.harness.budget import ensure_running

    ensure_running()
    os.replace(temporary, target)
    content = target.read_bytes()
    row = (
        artifact_id,
        "resume_pdf",
        str(target.relative_to(data_dir())),
        "resume.pdf",
        "application/pdf",
        len(content),
        hashlib.sha256(content).hexdigest(),
        now(),
    )
    return {
        "id": artifact_id,
        "row": row,
        "checks": {
            "page_count": pages,
            "text_extractable": True,
            "missing_text": False,
            "clipped_text": False,
            "minimum_body_pt": size,
        },
    }
