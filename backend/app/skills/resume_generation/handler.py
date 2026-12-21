from app.skills.contracts import capability
from app.tools.llm import generate
from app.skills.facts import for_model
from app.schemas.domain import ResumeDocument


@capability("resume_generation")
async def run(payload):
    payload = dict(payload)
    payload["facts"] = for_model(payload["facts"])
    return await generate(
        "Generate an English one-page target resume. Each factual text must cite confirmed fact_refs. Use exact contact values. Do not insert unsupported keywords. Use temporary IDs for new text.",
        payload,
        ResumeDocument,
    )
