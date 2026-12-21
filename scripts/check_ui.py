"""Run the V2 production bundle on isolated data and a counted simulated provider."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pymupdf
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs/screenshots/v2"
SCREENSHOTS.mkdir(parents=True, exist_ok=True)


def wait_http(url, process):
    for _ in range(150):
        if process.poll() is not None:
            raise RuntimeError("Acceptance server exited")
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except (urllib.error.URLError, OSError):
            time.sleep(0.1)
    raise RuntimeError("Acceptance server did not start")


async def check(base):
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1440, "height": 1050}, accept_downloads=True
        )
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(base)
        await expect(page.get_by_role("heading", name="Set up your workspace")).to_be_visible()
        await expect(page.get_by_label("Language", exact=True)).to_have_value("en")
        await page.get_by_label("Username", exact=True).fill("acceptance")
        await page.get_by_label("Language", exact=True).select_option("zh")
        await expect(page.get_by_label("用户名", exact=True)).to_have_value("acceptance")
        await page.reload()
        await expect(page.get_by_label("语言", exact=True)).to_have_value("zh")
        await page.get_by_label("用户名").fill("acceptance")
        await page.get_by_label("显示名称").fill("Acceptance User")
        await page.get_by_label("密码", exact=True).fill("fixture-password-12345")
        await page.get_by_role("button", name="创建管理员并进入", exact=True).click()
        await page.get_by_role("link", name="系统设置", exact=True).click()
        await page.get_by_label("模型名称", exact=True).fill("fixture-model")
        await page.get_by_label("OpenAI API Key", exact=True).fill(
            "fixture-secret-never-echo"
        )
        await page.get_by_role("button", name="保存设置", exact=True).click()
        await page.get_by_role("status").filter(has_text="系统设置已保存").wait_for()
        await page.get_by_role("link", name="用户资料", exact=True).click()
        with pymupdf.open() as resume:
            resume_page = resume.new_page()
            resume_page.insert_text(
                (72, 72),
                "Taylor Example\nExample University, Computer Science, 2025-09 to 2028\nAutomation project: Python sensor validation.\nSkills: Python",
            )
            resume_bytes = resume.tobytes()
        async with page.expect_response(
            lambda response: (
                response.url.endswith("/api/v2/profile/imports")
                and response.request.method == "POST"
            )
        ):
            await page.locator("input[type=file]").set_input_files(
                {
                    "name": "fictional-resume.pdf",
                    "mimeType": "application/pdf",
                    "buffer": resume_bytes,
                }
            )
        # User edits while the import is in flight; the late response must not overwrite.
        await page.get_by_label("邮箱", exact=True).fill("manual@example.org")
        await page.get_by_role("status").filter(has_text="已填入表单").wait_for()
        assert (
            await page.get_by_label("邮箱", exact=True).input_value()
            == "manual@example.org"
        )
        assert (
            await page.get_by_label("教育经历 1 开始时间", exact=True).input_value()
            == "09/2025"
        )
        assert (
            await page.get_by_label("教育经历 1 结束时间", exact=True).input_value()
            == "2028"
        )
        await page.get_by_role("button", name="保存个人资料", exact=False).click()
        await page.get_by_role("status").filter(has_text="个人资料已保存").wait_for()
        await page.screenshot(path=str(SCREENSHOTS / "profile.png"), full_page=True)
        await page.reload()
        assert (
            await page.get_by_label("邮箱", exact=True).input_value()
            == "manual@example.org"
        )
        await page.get_by_role("link", name="当前工作", exact=True).click()
        await (
            page.get_by_role("navigation", name="工作流程")
            .get_by_role("link")
            .first.wait_for()
        )
        assert (
            await page.get_by_role("navigation", name="工作流程")
            .get_by_role("link")
            .count()
            == 3
        )
        await page.get_by_label("要求找到的项目数量").fill("4")
        await page.get_by_role("button", name="添加条件", exact=True).click()
        await page.get_by_label("条件 1 维度", exact=True).select_option("location")
        await page.get_by_label("条件 1 描述", exact=True).fill("加州，靠近 Davis 更好")
        await page.get_by_label("补充说明", exact=True).fill(
            "也可以考虑小公司。\n六月以后能协商入职。"
        )
        await page.screenshot(path=str(SCREENSHOTS / "preferences.png"), full_page=True)
        await page.set_viewport_size({"width": 390, "height": 844})
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.screenshot(
            path=str(SCREENSHOTS / "mobile-preferences.png"), full_page=True
        )
        await page.set_viewport_size({"width": 1440, "height": 1050})
        await page.get_by_role("button", name="开始搜索", exact=True).click()
        await page.get_by_role("heading", name="已找到 4 / 4", exact=True).wait_for()
        assert await page.locator(".job-result").count() == 4
        assert await page.locator(".job-result a").count() == 4
        assert not await page.get_by_role(
            "button", name="确认提交", exact=True
        ).is_enabled()
        # Intentionally select third before first; server must queue first then third.
        boxes = page.locator(".job-result input[type=checkbox]")
        await boxes.nth(2).check()
        await expect(boxes.nth(0)).to_be_enabled()
        await boxes.nth(0).check()
        await expect(boxes.nth(0)).to_be_enabled()
        await page.screenshot(path=str(SCREENSHOTS / "search.png"), full_page=True)
        await page.reload()
        await page.get_by_role("heading", name="已找到 4 / 4", exact=True).wait_for()
        assert await boxes.nth(0).is_checked() and await boxes.nth(2).is_checked()
        await page.get_by_role("button", name="确认提交", exact=True).click()
        await page.locator(".answer-form textarea").wait_for()
        assert await page.locator(".resume-accordion").count() == 2
        assert (
            "Software Test Intern"
            in await page.locator(".resume-title").first.inner_text()
        )
        assert "IT Intern" in await page.locator(".resume-title").nth(1).inner_text()
        await page.screenshot(path=str(SCREENSHOTS / "questions.png"), full_page=True)
        await page.locator(".answer-form textarea").fill(
            "Implemented sensor validation with Python."
        )
        await page.get_by_text("回答已保存", exact=True).wait_for()
        await page.wait_for_event(
            "response",
            predicate=lambda response: (
                "/api/v2/work/" in response.url and response.url.endswith("/resumes")
            ),
        )
        await expect(page.locator(".answer-form textarea")).to_be_focused()
        await page.reload()
        await page.locator(".answer-form textarea").wait_for()
        assert (
            await page.locator(".answer-form textarea").input_value()
            == "Implemented sensor validation with Python."
        )
        await page.get_by_role("button", name="提交", exact=True).click()
        await page.get_by_text("简历生成中…", exact=True).wait_for()
        await page.screenshot(path=str(SCREENSHOTS / "generating.png"), full_page=True)
        await page.locator(".resume-row .download-link").first.wait_for()
        await page.locator(".answer-form textarea").first.wait_for()
        assert await page.locator(".answer-form textarea").count() == 3
        assert not await page.get_by_text("完成啦^-^", exact=True).count()
        await page.screenshot(
            path=str(SCREENSHOTS / "first-ready-next-open.png"), full_page=True
        )
        href = await page.locator(".resume-row .download-link").first.get_attribute(
            "href"
        )
        pdf_response = await page.request.get(base + href)
        assert pdf_response.status == 200
        pdf_one = await pdf_response.body()
        async with page.expect_download() as downloaded:
            await page.locator(".resume-row .download-link").first.click()
        await (await downloaded.value).save_as(SCREENSHOTS / "sample-software-test.pdf")
        with pymupdf.open(stream=pdf_one, filetype="pdf") as pdf:
            text = "".join(page.get_text() for page in pdf)
            assert "manual@example.org" in text and "Python" in text
            assert "Implemented sensor validation" in text and len(pdf) == 1
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.screenshot(
            path=str(SCREENSHOTS / "mobile-questions.png"), full_page=True
        )
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.locator(".answer-form textarea").nth(0).fill("无")
        await page.locator(".answer-form textarea").nth(1).fill("不清楚")
        await page.locator(".answer-form textarea").nth(2).fill("没有")
        await page.get_by_role("button", name="提交", exact=True).click()
        await page.get_by_text("完成啦^-^", exact=True).wait_for()
        assert await page.locator(".resume-row .download-link").count() == 2
        await page.screenshot(
            path=str(SCREENSHOTS / "mobile-complete.png"), full_page=True
        )
        href_two = (
            await page.locator(".resume-row .download-link")
            .nth(1)
            .get_attribute("href")
        )
        pdf_two = await (await page.request.get(base + href_two)).body()
        with pymupdf.open(stream=pdf_two, filetype="pdf") as pdf:
            text_two = "".join(page.get_text() for page in pdf)
            assert "Implemented sensor validation" not in text_two
            assert "Validated sensor data" in text_two
        assert pdf_one != pdf_two
        (SCREENSHOTS / "sample-it.pdf").write_bytes(pdf_two)
        await page.set_viewport_size({"width": 1440, "height": 1050})
        await page.screenshot(path=str(SCREENSHOTS / "complete.png"), full_page=True)
        # Re-opening and refreshing completed items must not call models.
        await page.locator(".resume-toggle").first.focus()
        await page.locator(".resume-toggle").first.press("Enter")
        await expect(page.locator(".resume-toggle").first).to_have_attribute(
            "aria-expanded", "true"
        )
        await page.locator(".resume-toggle").first.press("Enter")
        await expect(page.locator(".resume-toggle").first).to_have_attribute(
            "aria-expanded", "false"
        )
        await page.locator(".resume-toggle").first.click()
        await page.reload()
        await page.get_by_text("完成啦^-^", exact=True).wait_for()
        metrics = (
            await (await page.request.get(base + "/api/v2/testing/metrics")).json()
        )["data"]
        assert metrics["totals"]["model_calls"] == 8, metrics
        assert metrics["totals"]["web_tool_calls"] == 6, metrics
        phases = [call["phase"] for call in metrics["calls"]]
        assert phases == [
            "ProfilePayload",
            "search",
            "search",
            "search",
            "ResumeQuestions",
            "ResumeBody",
            "ResumeQuestions",
            "ResumeBody",
        ], phases
        await page.get_by_role("link", name="已完成工作", exact=True).click()
        await page.locator(".completed-file").first.wait_for()
        assert await page.locator(".completed-file").count() == 2
        await page.screenshot(path=str(SCREENSHOTS / "completed.png"), full_page=True)
        await page.get_by_role("link", name="当前工作", exact=True).click()
        await page.get_by_text("完成啦^-^", exact=True).wait_for()
        await page.get_by_role("button", name="新工作", exact=True).click()
        await page.get_by_role("button", name="开始搜索", exact=True).wait_for()
        for legacy in (
            "/work/matching",
            "/work/workspace",
            "/work/publish",
            "/work/resumes/old-job",
        ):
            await page.goto(base + legacy)
            await page.get_by_role("navigation", name="工作流程").wait_for()
            await expect(page).to_have_url(
                base
                + (
                    "/work/search"
                    if legacy.endswith("matching")
                    else "/work/preferences"
                )
            )
        assert (await page.request.get(base + href)).status == 200
        assert (await page.request.get(base + "/api/v1/searches/legacy")).status == 410
        await page.get_by_role("button", name="Logout", exact=True).click()
        await page.get_by_role("button", name="登录", exact=True).wait_for()
        assert (await page.request.get(base + href)).status == 401
        await page.get_by_label("语言", exact=True).select_option("en")
        await page.get_by_label("Username", exact=True).fill("acceptance")
        await page.get_by_label("Password", exact=True).fill("fixture-password-12345")
        await page.get_by_role("button", name="Sign in", exact=True).click()
        await expect(page.get_by_role("link", name="Current work", exact=True)).to_be_visible()
        await page.get_by_role("link", name="Profile", exact=True).click()
        await expect(page.get_by_label("Email", exact=True)).to_have_value("manual@example.org")
        await page.get_by_role("link", name="Current work", exact=True).click()
        await expect(page.get_by_role("button", name="Start search", exact=True)).to_be_visible()
        await expect(page.get_by_text("Job search & evaluation", exact=True)).to_be_visible()
        await page.reload()
        await expect(page.get_by_role("link", name="Settings", exact=True)).to_be_visible()
        await page.get_by_role("link", name="Settings", exact=True).click()
        await expect(page.get_by_role("heading", name="Model configuration")).to_be_visible()
        await page.get_by_role("link", name="User management", exact=True).click()
        await expect(page.get_by_role("button", name="Add user", exact=True)).to_be_visible()
        await page.get_by_role("link", name="Completed work", exact=True).click()
        await expect(page.get_by_role("link", name="Download PDF").first).to_be_visible()
        assert not errors, errors
        (SCREENSHOTS / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n"
        )
        await browser.close()
        print(
            "V2 UI acceptance passed: import edit race, free-text preferences, 3 batches, page-order queue, drafts and refresh, 2 calls/job, real local PDF checks/download, independent archive, mobile, logout. Simulated provider: 8 model requests, 6 web tool actions."
        )


with tempfile.TemporaryDirectory(prefix="resumia-v2-ui-") as folder:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base = "http://127.0.0.1:" + str(port)
    environment = dict(
        os.environ,
        DATA_DIR=folder,
        APP_ALLOWED_ORIGINS=base,
        PYTHONPATH=str(ROOT) + os.pathsep + str(ROOT / "backend"),
    )
    with open(Path(folder) / "server.log", "w") as log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "scripts.acceptance_server:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_http(base + "/api/v1/auth/status", server)
            asyncio.run(check(base))
        except Exception:
            print((Path(folder) / "server.log").read_text()[-5000:])
            raise
        finally:
            server.terminate()
            server.wait(timeout=10)
