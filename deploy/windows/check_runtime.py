"""Installation smoke check. Does not initialize application databases or call models."""

import asyncio
import tempfile
from pathlib import Path

import fastapi
import openai
import pymupdf
from docx import Document
from playwright.async_api import async_playwright


async def main():
    # A real browser and PDF check catches missing Chromium/system dependencies.
    with tempfile.TemporaryDirectory(prefix="afi-install-") as directory:
        target = Path(directory) / "check.pdf"
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            try:
                page = await browser.new_page()
                await page.set_content("<html><body>Resumia PDF check</body></html>")
                await page.pdf(path=str(target))
            finally:
                await browser.close()
        with pymupdf.open(target) as document:
            if "Resumia PDF check" not in document[0].get_text():
                raise RuntimeError("The generated PDF has no extractable text.")
    print("Python imports, Chromium and PDF generation: OK")


if __name__ == "__main__":
    asyncio.run(main())
