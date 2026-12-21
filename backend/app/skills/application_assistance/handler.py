from app.skills.contracts import capability
from app.tools.llm import generate
from app.skills.facts import for_model
from app.schemas.domain import Questions, Answers


@capability("application_assistance")
async def extract(text):
    return await generate(
        "Extract original questions and all actual options verbatim. Never invent options. Contact text fields are personal_text; sponsorship choices remain. Declarations and signatures are declaration. Unknown choices remain unknown.",
        {"text": text},
        Questions,
    )


@capability("application_assistance")
async def answer(questions, facts, resume, criteria=None, instruction=None):
    return await generate(
        "Use confirmed facts only. Missing facts require needs_confirmation with no selection. Never answer declarations or sensitive self-identification. Use original option IDs. Distinguish current and future sponsorship.",
        {
            "questions": questions,
            "facts": for_model(facts),
            "resume": resume,
            "criteria": criteria or {},
            "instruction": instruction,
        },
        Answers,
    )
