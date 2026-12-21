"""One bounded retry layer for transient read requests; SDK retries stay disabled."""

import asyncio
import httpx


async def read_step(call):
    for attempt in range(2):
        try:
            return await call()
        except (httpx.RequestError, httpx.HTTPStatusError) as error:
            status = (
                error.response.status_code
                if isinstance(error, httpx.HTTPStatusError)
                else None
            )
            if attempt == 1 or status is not None and status != 429 and status < 500:
                raise
            delay = 0.25
            if isinstance(error, httpx.HTTPStatusError):
                header = error.response.headers.get("Retry-After")
                if header:
                    try:
                        delay = float(header)
                    except ValueError:
                        raise error
                    if delay > 30:
                        raise error
            from app.harness.budget import ensure_running

            ensure_running()
            await asyncio.sleep(max(0, delay))
            ensure_running()
