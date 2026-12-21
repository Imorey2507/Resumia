"""Convert temporary model indices into stable, evidence-bearing domain objects."""

from uuid import UUID, uuid5, NAMESPACE_URL
from app.repositories.db import uid


def source_quote(quote, text):
    """Locate identical words despite PDF line wraps, then retain original bytes."""
    import re

    if not quote or not quote.strip():
        return None
    if quote in text:
        return quote
    words = quote.split()
    escaped = []
    for word in words:
        escaped.append(re.escape(word))
    match = re.search(r"\s+".join(escaped), text)
    return match.group() if match else None


def quoted_date_matches(value, quote):
    """Verify normalized dates against their literal source, including month names."""
    import re
    from datetime import datetime

    normalized = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", quote, flags=re.I)
    patterns = [
        r"\d{4}-\d{2}-\d{2}",
        r"\d{1,2}/\d{1,2}/\d{4}",
        r"\d{4}/\d{1,2}/\d{1,2}",
        r"[A-Za-z]+\s+\d{1,2},?\s+\d{4}",
        r"\d{1,2}\s+[A-Za-z]+\s+\d{4}",
        r"\d{4}年\d{1,2}月\d{1,2}日",
    ]
    formats = [
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%Y/%m/%d",
        "%B %d, %Y",
        "%b %d, %Y",
        "%B %d %Y",
        "%b %d %Y",
        "%d %B %Y",
        "%d %b %Y",
        "%Y年%m月%d日",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, normalized):
            for date_format in formats:
                try:
                    parsed = datetime.strptime(match.group(), date_format).date()
                except ValueError:
                    continue
                if parsed.isoformat() == value:
                    return True
    return False


def evidence(quote, text, source_id):
    start = text.find(quote)
    if start < 0:
        return []
    return [
        {
            "source_id": source_id,
            "start": start,
            "end": start + len(quote),
            "quote": quote,
        }
    ]


def canonical_analysis(analysis, text, source_id, strict=True):
    result = dict(analysis)
    requirements = []
    for index, original in enumerate(analysis["requirements"]):
        requirement = dict(original)
        requirement.setdefault(
            "id", str(uuid5(NAMESPACE_URL, source_id + "/requirement/" + str(index)))
        )
        quote = requirement.get("quote", requirement["text"])
        refs = evidence(quote, text, source_id)
        if strict and not refs:
            raise ValueError("EVIDENCE_INVALID：岗位要求未定位原文")
        requirement["source_refs"] = refs
        if not requirement.get("normalized_value"):
            requirement["normalized_value"] = {
                "kind": requirement["category"],
                "text": requirement["text"],
                "start_date": None,
                "end_date": None,
                "amount": None,
                "unit": None,
                "currency": None,
            }
        requirements.append(requirement)
    result["requirements"] = requirements
    responsibilities = []
    for index, original in enumerate(analysis["responsibilities"]):
        if isinstance(original, dict):
            responsibilities.append(original)
            continue
        refs = evidence(original, text, source_id)
        if strict and not refs:
            raise ValueError("EVIDENCE_INVALID：职责必须保留原文依据")
        responsibilities.append(
            {
                "id": str(
                    uuid5(NAMESPACE_URL, source_id + "/responsibility/" + str(index))
                ),
                "text": original,
                "keywords": [],
                "source_refs": refs,
            }
        )
    result["responsibilities"] = responsibilities
    keywords = []
    for original in analysis["keywords"]:
        if isinstance(original, dict):
            keywords.append(original)
            continue
        start = text.lower().find(original.lower())
        if start < 0:
            continue
        quote = text[start : start + len(original)]
        requirement_ids = []
        for requirement in requirements:
            if original.lower() in requirement["text"].lower():
                requirement_ids.append(requirement["id"])
        keywords.append(
            {
                "term": original,
                "importance": "core" if requirement_ids else "secondary",
                "requirement_ids": requirement_ids,
                "source_refs": evidence(quote, text, source_id),
            }
        )
    result["keywords"] = keywords
    result.setdefault("work_mode", "unknown")
    result.setdefault("application_channel", "unknown")
    result.setdefault("application_url", None)
    result.setdefault("unknowns", [])
    return result


def canonical_matching(
    matching, analysis, profile_id, criteria, eligibility=None, priority=None, job_id=""
):
    result = dict(matching)
    result["assessments"] = list(matching["assessments"])
    covered_requirements = set()
    covered_criteria = set()
    for assessment in result["assessments"]:
        covered_requirements.add(assessment.get("requirement_index"))
        covered_criteria.add(assessment.get("criterion_id"))
    for index, requirement in enumerate(analysis["requirements"]):
        if requirement["strength"] == "required" and index not in covered_requirements:
            result["assessments"].append(
                {
                    "id": uid(),
                    "requirement_index": index,
                    "criterion_id": None,
                    "status": "unknown",
                    "fact_ids": [],
                    "explanation": "该岗位要求尚未取得足够评估依据。",
                }
            )
    for rule in criteria["rules"]:
        if rule["id"] not in covered_criteria:
            result["assessments"].append(
                {
                    "id": uid(),
                    "requirement_index": None,
                    "criterion_id": rule["id"],
                    "status": "unknown",
                    "fact_ids": [],
                    "explanation": "岗位是否符合该条件尚未核实。",
                }
            )
    for assessment in result["assessments"]:
        assessment.setdefault("id", uid())
        index = assessment.get("requirement_index")
        assessment["requirement_id"] = (
            analysis["requirements"][index]["id"] if index is not None else None
        )
        assessment["source_refs"] = (
            analysis["requirements"][index]["source_refs"] if index is not None else []
        )
        assessment["fact_refs"] = []
        for fact_id in assessment["fact_ids"]:
            assessment["fact_refs"].append(
                {"profile_revision_id": profile_id, "fact_id": fact_id}
            )
        assessment.setdefault(
            "relation", "direct" if assessment["status"] == "meets" else "none"
        )
    for field in ("resume_reasons", "preference_reasons"):
        reasons = []
        for original in result[field]:
            if isinstance(original, dict) and "assessment_ids" in original:
                reasons.append(original)
                continue
            reason = {
                "text": original if isinstance(original, str) else original["text"],
                "assessment_ids": [],
                "criterion_ids": [],
            }
            if isinstance(original, dict):
                for index in original.get("assessment_indices", []):
                    if index < 0 or index >= len(result["assessments"]):
                        raise ValueError("EVIDENCE_INVALID：理由引用未知评估项")
                    reason["assessment_ids"].append(result["assessments"][index]["id"])
                for criterion_id in original.get("criterion_ids", []):
                    if not any(
                        rule["id"] == criterion_id for rule in criteria["rules"]
                    ):
                        raise ValueError("EVIDENCE_INVALID：理由引用未知条件")
                    reason["criterion_ids"].append(criterion_id)
            else:
                # Compatibility for existing saved V0 records; new model outputs provide indices.
                for assessment in result["assessments"]:
                    if field == "resume_reasons" and assessment["fact_ids"]:
                        reason["assessment_ids"].append(assessment["id"])
                    if field == "preference_reasons" and assessment.get("criterion_id"):
                        reason["criterion_ids"].append(assessment["criterion_id"])
            reasons.append(reason)
        result[field] = reasons
    result["eligibility"] = eligibility or result.get("eligibility", "pending")
    result["priority"] = priority if eligibility else result.get("priority")
    from app.services.matching_feedback import feedback

    result.update(feedback(result, analysis, criteria))
    profile_rank = {"direct": 0, "transferable": 1, "limited": 2}[result["profile_fit"]]
    preference_rank = {"strong": 0, "moderate": 1, "weak": 2}[result["preference_fit"]]
    direct = sum(
        assessment.get("relation") == "direct" for assessment in result["assessments"]
    )
    result["sort_tuple"] = [profile_rank, preference_rank, -direct, job_id]
    return result
