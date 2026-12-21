"""Public static reads only. DNS is pinned to a validated public IP for each connection."""

import asyncio
import ipaddress
import socket
import json
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl
import httpx
from bs4 import BeautifulSoup


def job_detail_url(url):
    """A discovery source is not necessarily a vacancy (news/video/list pages)."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/")
    if host in ("youtube.com", "www.youtube.com", "youtu.be"):
        return False
    if path.lower().endswith(".pdf"):
        return True
    if host == "indeed.com" or host.endswith(".indeed.com"):
        return path == "/viewjob" and bool(dict(parse_qsl(parsed.query)).get("jk"))
    if host == "jobs.smartrecruiters.com":
        return bool(re.fullmatch(r"/[^/]+/[^/]+", path))
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        return bool(re.fullmatch(r"/[^/]+/[^/]+", path))
    if host == "jobs.ashbyhq.com":
        return bool(re.fullmatch(r"/[^/]+/[0-9a-fA-F-]{36}", path))
    if host == "jobs.apple.com":
        return bool(re.fullmatch(r"/[^/]+/details/\d+/[^/]+", path))
    if host.endswith("bmwgroup.jobs"):
        return bool(re.search(r"/jobfinder/job-description[^/]+\.html$", path))
    if re.search(r"/(?:jobs?|positions|job-postings|requisitions)/[^/]+", path, re.I):
        return True
    if re.search(r"/careers/[^/]+", path, re.I):
        return True
    # Localized employer detail routes (e.g. Disney's /zh-hant/工作/.../id).
    return "careers" in host and bool(re.search(r"/\d{4,}$", path))


def parse_job_page(body, url):
    soup = BeautifulSoup(body, "html.parser")
    postings = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            value = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue
        queue = value if isinstance(value, list) else [value]
        while queue:
            item = queue.pop(0)
            if not isinstance(item, dict):
                continue
            types = item.get("@type", [])
            if (
                types == "JobPosting"
                or isinstance(types, list)
                and "JobPosting" in types
            ):
                postings.append(item)
            graph = item.get("@graph", [])
            if isinstance(graph, list):
                queue.extend(graph)
    title = soup.title.get_text(" ", strip=True) if soup.title else None
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup
    text = main.get_text("\n", strip=True)
    complete = False
    opened = "unknown"
    open_kind = None
    company = None
    if len(postings) == 1:
        posting = postings[0]
        description = BeautifulSoup(
            posting.get("description") or "", "html.parser"
        ).get_text("\n", strip=True)
        if description and posting.get("title"):
            title = posting["title"]
            organization = posting.get("hiringOrganization") or {}
            if isinstance(organization, dict):
                company = organization.get("name")
            sections = [title]
            if company:
                sections.append(company)
            sections.append(description)
            for field in (
                "qualifications",
                "responsibilities",
                "skills",
                "experienceRequirements",
                "educationRequirements",
                "jobLocation",
                "employmentType",
                "datePosted",
                "validThrough",
            ):
                value = posting.get(field)
                if value:
                    sections.append(
                        field
                        + ": "
                        + (
                            value
                            if isinstance(value, str)
                            else json.dumps(value, ensure_ascii=False)
                        )
                    )
            text = "\n".join(sections)
            complete = len(description) >= 200
            from datetime import datetime, timezone

            expires = posting.get("validThrough")
            if expires:
                try:
                    deadline = datetime.fromisoformat(expires.replace("Z", "+00:00"))
                    if deadline.tzinfo is None:
                        deadline = deadline.replace(tzinfo=timezone.utc)
                    opened = (
                        "open" if deadline > datetime.now(timezone.utc) else "closed"
                    )
                    open_kind = "structured_data"
                except (ValueError, TypeError):
                    pass
    # Some employers publish complete server-rendered JDs without JSON-LD.
    # Recognize an individual description and a visible application link, while
    # leaving a shell, teaser, or list page unverified. No link is clicked.
    if not postings:
        description_node = soup.select_one(
            '[itemprop="description"], #job-description, .job-description, .jobdescription, [data-testid="job-description"]'
        )
        headings = main.find_all("h1")
        if description_node is not None and len(headings) == 1:
            description = description_node.get_text("\n", strip=True)
            has_requirements = re.search(
                r"qualifications|requirements|任职要求|岗位要求", description, re.I
            )
            has_duties = re.search(
                r"responsibilities|what you.ll do|职责", description, re.I
            )
            if len(description) >= 400 and has_requirements and has_duties:
                complete = True
                title = headings[0].get_text(" ", strip=True)
    if complete and opened == "unknown":
        for link in main.find_all("a", href=True):
            label = link.get_text(" ", strip=True)
            if re.fullmatch(
                r"apply(?: now| for (?:this )?(?:job|position))?|立即申请|申请职位",
                label,
                re.I,
            ):
                href = link["href"].strip()
                if (
                    href
                    and not href.lower().startswith(("#", "javascript:"))
                    and not link.has_attr("disabled")
                    and link.get("aria-disabled") != "true"
                ):
                    opened = "open"
                    open_kind = "page"
                    break
    closed = re.search(
        r"(?:job|position|posting) (?:is |has been )?(?:no longer available|closed|filled)|no longer accepting applications|applications are closed|job not found|不再接受申请|职位已关闭|岗位已下线",
        main.get_text(" ", strip=True),
        re.I,
    )
    if closed:
        opened = "closed"
        open_kind = "page"
    if not text.strip():
        raise ValueError("READ_EMPTY：来源未返回岗位正文")
    if len(text) > 120000:
        raise ValueError("READ_TOO_LARGE：页面不是单一岗位详情")
    limitations = []
    if not complete:
        limitations.append("来源未提供可验证的完整 JobPosting 正文")
    if opened == "unknown":
        limitations.append("来源未提供可验证的当前开放状态")
    return {
        "raw_text": text,
        "final_url": url,
        "title": title,
        "company": company,
        "completeness": "full" if complete else "partial",
        "open_status": opened,
        "open_evidence": {"kind": open_kind, "url": url}
        if opened != "unknown"
        else None,
        "limitations": limitations,
    }


async def fetch_public(url, as_json=False):
    from app.harness.retry import read_step

    try:
        return await read_step(lambda: _fetch_public_once(url, as_json))
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        if status in (401, 403):
            raise ValueError(
                "SOURCE_ACCESS_DENIED：招聘来源拒绝自动读取（HTTP " + str(status) + "）"
            ) from None
        if status in (404, 410):
            raise ValueError(
                "SOURCE_NOT_FOUND：招聘来源已移除或地址失效（HTTP " + str(status) + "）"
            ) from None
        raise ValueError(
            "SOURCE_HTTP_ERROR：招聘来源暂时不可用（HTTP " + str(status) + "）"
        ) from None
    except httpx.RequestError:
        raise ValueError("SOURCE_UNREACHABLE：招聘来源连接失败，已自动重试") from None


async def _fetch_public_once(url, as_json=False):
    from app.harness.budget import consume

    consume("detail_reads", 410)
    for hop in range(6):
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
        ):
            raise ValueError("READ_ONLY_BLOCKED：仅支持公网 HTTPS 标准端口")
        host = parsed.hostname
        if not host:
            raise ValueError("INVALID_URL")
        # Generic pages may contain action GETs. Fail closed on action-like paths.
        for part in parsed.path.lower().split("/"):
            if part in ("submit", "upload", "consent", "logout", "delete", "apply"):
                raise ValueError("READ_ONLY_BLOCKED：操作路径不允许读取，请粘贴正文")
        # Only recognized detail paths are read. Unadapted routes use paste fallback.
        known_api = host == "boards-api.greenhouse.io" and re.fullmatch(
            r"/v1/boards/[a-zA-Z0-9_-]+/jobs/[0-9]+", parsed.path
        )
        known_detail = re.search(
            r"/(?:jobs?|positions|job-postings|requisitions)/[^/]+",
            parsed.path,
            re.IGNORECASE,
        )
        career_detail = re.search(r"/careers/[^/]+", parsed.path, re.IGNORECASE)
        ats_api = host in (
            "api.smartrecruiters.com",
            "api.lever.co",
            "api.eu.lever.co",
        ) and bool(
            re.fullmatch(
                r"/(?:v1/companies/[^/]+/postings/[^/]+|v0/postings/[^/]+/[^/]+)",
                parsed.path,
            )
        )
        if host == "api.ashbyhq.com" and re.fullmatch(
            r"/posting-api/job-board/[a-zA-Z0-9_-]+", parsed.path
        ):
            ats_api = True
        if not (
            known_api or ats_api or known_detail or career_detail or job_detail_url(url)
        ):
            raise ValueError("NOT_JOB_DETAIL：来源不是可识别的单一岗位详情")
        for key, value in parse_qsl(parsed.query):
            if key.lower() in (
                "action",
                "do",
                "operation",
                "method",
                "submit",
                "upload",
                "consent",
            ):
                raise ValueError("READ_ONLY_BLOCKED：禁止操作参数")
        addresses = await asyncio.to_thread(
            socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM
        )
        for address in addresses:
            if not ipaddress.ip_address(address[4][0]).is_global:
                raise ValueError("READ_ONLY_BLOCKED：禁止内网地址")
        ip = addresses[0][4][0]
        if ":" in ip:
            ip = "[" + ip + "]"
        pinned = urlunsplit(("https", ip, parsed.path, parsed.query, ""))
        async with httpx.AsyncClient(
            timeout=20, trust_env=False, follow_redirects=False
        ) as client:
            async with client.stream(
                "GET",
                pinned,
                headers={"Host": host},
                extensions={"sni_hostname": host},
            ) as response:
                if response.is_redirect:
                    from urllib.parse import urljoin

                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 5 * 1024 * 1024:
                        raise ValueError("READ_TOO_LARGE")
        if as_json:
            import json

            return json.loads(body)
        if bytes(body).startswith(b"%PDF-"):
            import pymupdf

            with pymupdf.open(stream=bytes(body), filetype="pdf") as document:
                if document.page_count > 30:
                    raise ValueError("READ_TOO_LARGE：PDF 超过单一岗位范围")
                pages = []
                for page in document:
                    pages.append(page.get_text())
            text = "\n".join(pages)
            if not text.strip():
                raise ValueError("READ_EMPTY：PDF 没有可提取的岗位正文")
            if len(text) > 120000:
                raise ValueError("READ_TOO_LARGE：PDF 超过单一岗位正文范围")
            return {
                "raw_text": text,
                "final_url": url,
                "completeness": "partial",
                "open_status": "unknown",
                "limitations": ["PDF 本身不能证明当前仍开放申请"],
            }
        return parse_job_page(bytes(body), url)
    raise ValueError("TOO_MANY_REDIRECTS")


async def search(query):
    # Keep the existing gateway/workflow interface while replacing its provider.
    from app.tools.openai_search import search as openai_search

    return await openai_search(query)


def greenhouse_address(url):
    import re

    parsed = urlsplit(url)
    if parsed.hostname not in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        return None
    match = re.fullmatch(r"/([a-zA-Z0-9_-]+)/jobs/([0-9]+)/?", parsed.path)
    if not match:
        return None
    return f"https://boards-api.greenhouse.io/v1/boards/{match[1]}/jobs/{match[2]}"


async def read_public(url):
    endpoint = greenhouse_address(url)
    if endpoint:
        value = await fetch_public(endpoint, as_json=True)
        text = BeautifulSoup(value.get("content", ""), "html.parser").get_text(
            "\n", strip=True
        )
        if not text:
            raise ValueError("READ_EMPTY")
        return {
            "raw_text": text,
            "final_url": url,
            "completeness": "full",
            "open_status": "open",
            "open_evidence": {"kind": "api", "url": endpoint},
            "limitations": [],
            "title": value.get("title"),
        }
    parsed = urlsplit(url)
    parts = parsed.path.strip("/").split("/")
    if parsed.hostname == "jobs.ashbyhq.com" and len(parts) == 2:
        endpoint = f"https://api.ashbyhq.com/posting-api/job-board/{parts[0]}?includeCompensation=true"
        board = await fetch_public(endpoint, as_json=True)
        for posting in board.get("jobs") or []:
            posted_url = urlsplit(posting.get("jobUrl") or "")
            if posted_url.hostname != "jobs.ashbyhq.com" or posted_url.path.rstrip(
                "/"
            ) != parsed.path.rstrip("/"):
                continue
            description = posting.get("descriptionPlain") or BeautifulSoup(
                posting.get("descriptionHtml") or "", "html.parser"
            ).get_text("\n", strip=True)
            title = posting.get("title")
            if not title or len(description) < 100:
                raise ValueError("READ_EMPTY：公开岗位 API 缺少正文")
            metadata = {}
            for field in (
                "location",
                "secondaryLocations",
                "employmentType",
                "workplaceType",
                "publishedAt",
                "compensation",
            ):
                if posting.get(field) is not None:
                    metadata[field] = posting[field]
            return {
                "raw_text": title
                + "\n"
                + description
                + "\n"
                + json.dumps(metadata, ensure_ascii=False),
                "title": title,
                "final_url": url,
                "completeness": "full",
                "open_status": "open",
                "open_evidence": {"kind": "api", "url": endpoint},
                "limitations": [],
            }
        raise ValueError("SOURCE_NOT_FOUND：岗位不在该招聘方当前已发布岗位中")
    endpoint = None
    provider = None
    if parsed.hostname == "jobs.smartrecruiters.com" and len(parts) == 2:
        # Old numeric-slug URLs and new UUID URLs both identify a public posting.
        identifier = parts[1]
        numeric = re.match(r"^(\d+)-", identifier)
        if numeric:
            identifier = numeric[1]
        endpoint = f"https://api.smartrecruiters.com/v1/companies/{parts[0]}/postings/{identifier}"
        provider = "smartrecruiters"
    if parsed.hostname in ("jobs.lever.co", "jobs.eu.lever.co") and len(parts) == 2:
        host = (
            "api.eu.lever.co"
            if parsed.hostname == "jobs.eu.lever.co"
            else "api.lever.co"
        )
        endpoint = f"https://{host}/v0/postings/{parts[0]}/{parts[1]}"
        provider = "lever"
    if endpoint:
        value = await fetch_public(endpoint, as_json=True)
        sections = []
        if provider == "smartrecruiters":
            title = value.get("name")
            company = (value.get("company") or {}).get("name")
            content = (value.get("jobAd") or {}).get("sections") or {}
            for section in content.values():
                if isinstance(section, dict):
                    sections.append(section.get("title") or "")
                    sections.append(section.get("text") or "")
            sections.append(json.dumps(value.get("location") or {}, ensure_ascii=False))
        else:
            title = value.get("text")
            company = parts[0]
            sections.append(value.get("description") or "")
            for section in value.get("lists") or []:
                sections.append(section.get("text") or "")
                sections.append(section.get("content") or "")
            sections.append(value.get("additional") or "")
            sections.append(
                json.dumps(value.get("categories") or {}, ensure_ascii=False)
            )
        text = BeautifulSoup("\n".join(sections), "html.parser").get_text(
            "\n", strip=True
        )
        if not title or len(text) < 100:
            raise ValueError("READ_EMPTY：公开岗位 API 缺少正文")
        return {
            "raw_text": title + "\n" + text,
            "title": title,
            "company": company,
            "final_url": url,
            "completeness": "full",
            "open_status": "open",
            "open_evidence": {"kind": "api", "url": endpoint},
            "limitations": [],
        }
    return await fetch_public(url)


async def greenhouse_questions(url):
    endpoint = greenhouse_address(url)
    if not endpoint:
        return None
    payload = await fetch_public(endpoint + "?questions=true", as_json=True)
    from app.repositories.db import uid

    questions = []
    for raw in payload.get("questions", []):
        label = raw.get("label", "")
        lowered = label.lower()
        fields = []
        for field in raw.get("fields", []):
            if field.get("type") not in ("hidden", "input_hidden"):
                fields.append(field)
        if not fields:
            continue
        # Alternative file/text fields remain one question group and need user review.
        field = fields[0]
        kind = {
            "input_text": "open_text",
            "textarea": "open_text",
            "input_file": "upload",
            "multi_value_single_select": "single_choice",
            "multi_value_multi_select": "multi_choice",
        }.get(field.get("type"), "unknown")
        if (
            lowered in ("first name", "last name", "email", "phone", "location (city)")
            and kind == "open_text"
        ):
            kind = "personal_text"
        if any(
            word in lowered for word in ("consent", "agree", "signature", "certify")
        ):
            kind = "declaration"
        options = []
        free_form = False
        for option in field.get("values", []):
            options.append(
                {
                    "id": uid(),
                    "text": str(option["label"]),
                    "disabled": bool(option.get("disabled", False)),
                }
            )
            if option.get("free_form"):
                free_form = True
        help_text = None
        if len(fields) > 1:
            kind = "unknown"
            help_text = (
                "原题包含替代字段："
                + ", ".join(str(item.get("type")) for item in fields)
                + "。需本人核对，不要求所有字段同时完成。"
            )
        if free_form:
            help_text = "含自由输入选项，需要补充原始要求。"
        field_key = field.get("name")
        questions.append(
            {
                "id": uid(),
                "original_text": label,
                "kind": kind,
                "required": raw.get("required"),
                "options": options,
                "option_completeness": "partial"
                if free_form
                else "complete"
                if options
                else "not_applicable",
                "maximum_characters": None,
                "help_text": help_text,
                "source": {
                    "kind": "page",
                    "url": url,
                    "field_key": field_key,
                    "original_fragment": label,
                },
            }
        )
    return {"questions": questions}
