"""V2 browser acceptance ONLY. Fictional data, counted simulated models, local PDFs.
Never import this module in the production server. check_ui.py supplies a temp DATA_DIR.
"""

import asyncio
import json

from app.harness.budget import active_task, consume
from app.main import app
from app.repositories.db import connect
from app.services import flow_v2
from app.tools import llm, search_v2

calls = []


def record(phase, payload):
    calls.append(
        {
            "phase": phase,
            "title": payload.get("job", {}).get("title"),
            "remaining": payload.get("remaining"),
            "answer_count": len(payload.get("answers", {})),
        }
    )


async def model(purpose, payload, schema):
    if active_task.get():
        flow_v2.mark_remote(active_task.get())
    consume("model_calls", 1000000)
    record(schema.__name__, payload)
    await asyncio.sleep(1.5)
    if schema.__name__ == "ProfilePayload":
        result = {
            "contact": {
                "full_name": "Taylor Example",
                "email": "imported@example.org",
                "city": "Davis",
            },
            "education": [
                {
                    "name": "Example University · B.S. Computer Science",
                    "period": {"start": "2025-09", "end": "2028", "ongoing": False},
                    "description": "Coursework: software engineering and data structures.",
                }
            ],
            "experiences": [
                {
                    "name": "Automation project",
                    "period": {"start": "2026-06", "end": "", "ongoing": True},
                    "description": "Built Python tools to validate sensor data and inspect failed test cases.",
                }
            ],
            "skills": [
                {"name": "Python", "description": "Automation, sensor data validation"}
            ],
        }
    elif schema.__name__ == "ResumeQuestions":
        if payload["job"]["title"] == "Software Test Intern":
            result = {
                "questions": ["你在已有项目中亲自完成了哪一步测试？怎样检查结果？"]
            }
        else:
            result = {
                "questions": [
                    "有没有能用于这个岗位的项目经历？",
                    "你如何定位遇到的问题？",
                    "还有哪些想补充的方法或成果？没有也可以。",
                ]
            }
    elif schema.__name__ == "ResumeBody":
        profile = payload["profile"]
        sections = []
        for key, title in (
            ("education", "Education"),
            ("experiences", "Experience"),
            ("skills", "Skills"),
        ):
            entries = []
            for entry in profile[key]:
                date = None
                if entry.get("period"):
                    period = entry["period"]
                    date = {
                        "text": period["start"]
                        + " - "
                        + ("Present" if period["ongoing"] else period["end"]),
                        "source_ids": [entry["id"]],
                    }
                description = entry["description"]
                if payload["job"]["title"] == "IT Intern" and key == "experiences":
                    description = "Validated sensor data using Python tools and investigated failed test cases."
                bullets = [{"text": description, "source_ids": [entry["id"]]}]
                if key == "experiences":
                    for question in payload["questions"]:
                        answer = payload["answers"][question["id"]]
                        if answer not in ("无", "没有", "不清楚"):
                            bullets.append(
                                {"text": answer, "source_ids": [question["id"]]}
                            )
                            break
                entries.append(
                    {
                        "title": {"text": entry["name"], "source_ids": [entry["id"]]},
                        "subtitle": None,
                        "date_text": date,
                        "bullets": bullets[:5],
                    }
                )
            if entries:
                sections.append({"title": title, "entries": entries})
        result = {"sections": sections}
    elif schema.__name__ == "Probe":
        result = {"connected": True}
    else:
        raise ValueError("Unexpected fixture schema")
    return schema.model_validate(result).model_dump()


class Response:
    def __init__(self, payload):
        self.payload = payload

    def model_dump(self):
        return self.payload


class Responses:
    async def create(self, **kwargs):
        assert "max_tool_calls" not in kwargs
        assert kwargs["tool_choice"] == "required"
        payload = json.loads(kwargs["input"])
        assert (
            "Taylor Example" not in kwargs["input"]
            and "manual@example.org" not in kwargs["input"]
        )
        record("search", payload)
        await asyncio.sleep(0.6)
        count = len(payload["searched_scope"])
        numbers = [[1, 2], [1, 3], [4, 5]][min(count, 2)]
        titles = {
            1: "Software Test Intern",
            2: "Developer Intern",
            3: "IT Intern",
            4: "Research Intern",
            5: "Tools Intern",
        }
        content = (
            "<BATCH>"
            + json.dumps(
                {
                    "exhausted": False,
                    "searched_scope": "fictional scope " + str(count + 1),
                    "next_scope": "fictional next scope " + str(count + 2),
                }
            )
            + "</BATCH>"
        )
        sources = [
            {
                "url": "https://example.org/careers",
                "title": "Fixture careers listing, not a job result",
            }
        ]
        for number in numbers:
            url = (
                "https://job-boards.greenhouse.io/acceptance-fixture/jobs/"
                + str(number)
                + "?gh_src="
                + str(count)
            )
            sources.append({"url": url, "title": titles[number]})
            card = {
                "grade": "A" if number == 1 else "B",
                "title": titles[number],
                "organization": "Example Instruments"
                if number == 1
                else "Example Systems",
                "description": "在 Davis 使用 Python 验证传感器数据，编写自动化测试并定位失败用例。基本编程能力为 required，Git 为 preferred。可协商暑期入职时间。",
                "reason": "岗位工作与软件测试方向相近，地点也符合靠近 Davis 的偏好。",
            }
            content += (
                "<JOB>"
                + json.dumps(
                    {
                        "card": card,
                        "urls": [url],
                        "job_id": str(number),
                        "location": "Davis",
                    },
                    ensure_ascii=False,
                )
                + "</JOB>"
            )
        return Response(
            {
                "status": "completed",
                "output": [
                    {
                        "type": "web_search_call",
                        "status": "completed",
                        "action": {"type": "search", "sources": sources},
                    },
                    {
                        "type": "web_search_call",
                        "status": "completed",
                        "action": {"type": "open_page", "url": sources[1]["url"]},
                    },
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": content, "annotations": []}
                        ],
                    },
                ],
            }
        )


class Client:
    def __init__(self, **kwargs):
        assert kwargs["max_retries"] == 0
        self.responses = Responses()

    async def close(self):
        pass


flow_v2.generate_once = model
llm.generate_once = model
llm.generate = model
search_v2.AsyncOpenAI = Client

# A visible fixture badge prevents confusing simulated acceptance with real searches.
for route in app.routes:
    if getattr(route, "path", None) == "/api/v1/health":
        original = route.dependant.call

        def health(original=original):
            result = original()
            result["demo_mode"] = True
            return result

        route.dependant.call = health


@app.get("/api/v2/testing/metrics")
def metrics():
    totals = {"model_calls": 0, "web_tool_calls": 0}
    with connect() as db:
        for row in db.execute(
            "SELECT checkpoint_json FROM task_runs WHERE json_extract(input_json,'$.flow_version')=2"
        ):
            budget = json.loads(row[0]).get("budget", {})
            for key in totals:
                totals[key] += budget.get(key, 0)
    return {"calls": calls, "totals": totals}


# This fixture-only route must precede the SPA catch-all imported from main.
metrics_route = app.router.routes.pop()
for index, route in enumerate(app.router.routes):
    if getattr(route, "path", None) == "/{path:path}":
        app.router.routes.insert(index, metrics_route)
        break
