from app.skills.contracts import capability
from app.tools.llm import generate
from app.skills.facts import for_model
from app.schemas.domain import Review


@capability("resume_review")
async def run(document, facts, raw_text):
    return await generate(
        "Audit every assertion for factual support, numbers, identity, dates, tools and overstated roles. Block unsupported claims. Advice for writing quality.",
        {"document": document, "facts": for_model(facts), "jd": raw_text},
        Review,
    )
