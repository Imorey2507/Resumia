import json
from uuid import uuid4
from starlette.responses import JSONResponse
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError


class EnvelopeResponse(JSONResponse):
    def render(self, content):
        if isinstance(content, dict) and "request_id" in content:
            return super().render(content)
        return super().render({"data": content, "request_id": str(uuid4())})


async def http_error(request: Request, error: HTTPException):
    code = {
        401: "UNAUTHENTICATED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
    }.get(error.status_code, "REQUEST_FAILED")
    return JSONResponse(
        {
            "error": {
                "code": code,
                "message": str(error.detail),
                "retryable": error.status_code in (429, 503),
            },
            "request_id": str(uuid4()),
        },
        error.status_code,
    )


async def validation_error(request: Request, error: RequestValidationError):
    errors = []
    for item in error.errors():
        errors.append(
            {
                "field": ".".join(str(value) for value in item["loc"]),
                "message": item["msg"],
            }
        )
    return JSONResponse(
        {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "请求字段校验失败",
                "retryable": False,
                "fields": errors,
            },
            "request_id": str(uuid4()),
        },
        422,
    )
