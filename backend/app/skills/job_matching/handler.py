from app.skills.contracts import capability
from app.tools.llm import generate
from app.skills.facts import for_model
from app.schemas.domain import Matching


@capability("job_matching")
async def run(analysis, criteria, facts):
    from app.services.matching_feedback import availability_from_criteria

    return await generate(
        "Assess EVERY required requirement and EVERY hard criterion separately. candidate_availability contains confirmed self-reported availability from this search's criteria; do not ask for those dates again, and reference its criterion_ids for availability. minimum_desired_weeks is a job-duration preference, not missing personal capacity. If the JD says only Summer and omits exact dates/duration, the job schedule is unknown, not the candidate's supplied window. Keep onsite-days willingness separate: a location preference does not prove willingness to commute four days. Skill meets must cite confirmed facts; do not invent experience. Preferred requirements are optional improvements, not blocking eligibility. Give separate resume and preference reasons. Every reason references assessment_indices and/or criterion_ids. Write explanations in Chinese. Distinguish missing candidate facts from missing JD information.",
        {
            "analysis": analysis,
            "criteria": criteria,
            "candidate_availability": availability_from_criteria(criteria),
            "confirmed_facts": for_model(facts),
        },
        Matching,
    )
