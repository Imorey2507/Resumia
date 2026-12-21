import time
from pydantic import BaseModel
from typing import Generic, TypeVar

T = TypeVar("T")


class ToolError(BaseModel):
    code: str
    message: str
    retryable: bool


class ToolResult(BaseModel, Generic[T]):
    ok: bool
    data: T | None
    error: ToolError | None
    warnings: list[str]
    duration_ms: int


class ToolGateway:
    async def _call(self, function, *args):
        start = time.monotonic()
        try:
            data = await function(*args)
            return ToolResult(
                ok=True,
                data=data,
                error=None,
                warnings=[],
                duration_ms=int((time.monotonic() - start) * 1000),
            ).model_dump()
        except Exception as error:
            return ToolResult(
                ok=False,
                data=None,
                error=ToolError(
                    code="TOOL_FAILED", message=str(error), retryable=False
                ),
                warnings=[],
                duration_ms=int((time.monotonic() - start) * 1000),
            ).model_dump()

    async def search_web(self, query):
        from app.tools.web_read import search

        return await self._call(search, query)

    async def read_job(self, url):
        from app.tools.web_read import read_public

        return await self._call(read_public, url)

    async def read_application_questions(self, url):
        from app.tools.web_read import greenhouse_questions

        return await self._call(greenhouse_questions, url)

    async def render_resume_pdf(self, resume):
        from app.tools.documents import export_pdf

        return await self._call(export_pdf, resume)

    async def generate_structured(self, purpose, payload, schema_id):
        from app.schemas import domain

        whitelist = {
            "Analysis": domain.Analysis,
            "Matching": domain.Matching,
            "ResumeDocument": domain.ResumeDocument,
            "Review": domain.Review,
            "Questions": domain.Questions,
            "Answers": domain.Answers,
            "ProfileExtraction": domain.ProfileExtraction,
            "ParsedCriteria": domain.ParsedCriteria,
        }
        if schema_id not in whitelist:
            raise ValueError("MODEL_SCHEMA_NOT_ALLOWED")
        from app.tools.llm import generate

        return await self._call(generate, purpose, payload, whitelist[schema_id])

    async def parse_profile_file(self, artifact_id):
        import asyncio
        from app.tools.documents import parse_profile_file

        async def read():
            return await asyncio.to_thread(parse_profile_file, artifact_id)

        return await self._call(read)


gateway = ToolGateway()


def tool_data(result):
    if not result["ok"]:
        raise ValueError(result["error"]["message"])
    return result["data"]
