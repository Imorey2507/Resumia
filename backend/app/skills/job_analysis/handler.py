from app.skills.contracts import capability
from app.tools.llm import generate
from app.schemas.domain import Analysis


@capability("job_analysis")
async def run(raw_text):
    return await generate(
        "Extract employer, exact title, locations, employment_type with an exact employment_type_quote, and all JD requirements. Internships remain internship even when their weekly schedule is full-time. Preserve explicit start/end dates as requirement categories start_date/end_date with normalized_value.start_date; duration uses weeks. Do not invent dates for seasonal names. Populate company/title whenever present. Use exact verbatim source quotes. Every responsibility must also be copied verbatim, including whitespace and punctuation. Preserve required/preferred and alternative requirements. Explanations and missing-information questions should be in Chinese; preserve original quotes and names.",
        {"raw_text": raw_text},
        Analysis,
    )
