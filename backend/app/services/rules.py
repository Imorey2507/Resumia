"""Deterministic gates. Unknown evidence never becomes a lower priority match."""

from datetime import date, timedelta
import re

FIELDS = {
    "start_date": "start_date",
    "end_date": "end_date",
    "duration_weeks": "duration",
    "graduation_date": "graduation",
    "work_authorization": "work_authorization",
    "sponsorship": "sponsorship",
    "pay": "pay",
    "published_date": "published_date",
}


def employment_kind(analysis):
    title = analysis.get("title") or ""
    if re.search(r"\bintern(?:ship)?\b|实习", title, re.I):
        return "internship"
    kind = analysis.get("employment_type", "unknown")
    if kind != "unknown":
        return kind
    if re.search(r"part[ -]?time|兼职", title, re.I):
        return "part_time"
    if re.search(r"full[ -]?time|全职", title, re.I):
        return "full_time"
    return "unknown"


def start_bounds(requirement):
    from app.services.evidence import quoted_date_matches

    first = normalized_requirement(requirement)
    last = (requirement.get("normalized_value") or {}).get("end_date")
    if not last or not quoted_date_matches(last, requirement.get("quote", "")):
        last = first
    if first and last and last < first:
        return None, None
    return first, last


def scalar(value):
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def compare(actual, operator, expected):
    if actual is None:
        return "unknown"
    try:
        if operator == "equals":
            return "meets" if actual == expected else "conflict"
        if operator in ("any_of", "none_of"):
            values = actual if isinstance(actual, list) else [actual]
            expected_values = expected if isinstance(expected, list) else [expected]
            found = False
            for left in values:
                for right in expected_values:
                    if str(left).strip().casefold() == str(right).strip().casefold():
                        found = True
            if operator == "none_of":
                found = not found
            return "meets" if found else "conflict"
        if operator in ("on_or_after", "on_or_before"):
            # Do not silently turn month/year precision into a precise date.
            if not isinstance(actual, str) or len(actual) != 10:
                return "unknown"
            actual = date.fromisoformat(actual)
            expected = date.fromisoformat(expected)
        if operator in ("on_or_after", "at_least"):
            return "meets" if actual >= expected else "conflict"
        if operator == "on_or_before":
            return "meets" if actual <= expected else "conflict"
        if operator == "range":
            lower, upper = expected
            return "meets" if lower <= actual <= upper else "conflict"
    except (TypeError, ValueError):
        return "unknown"
    return "unknown"


def normalized_requirement(requirement):
    value = requirement.get("normalized_value")
    if not value:
        return None
    category = requirement["category"]
    quote = requirement.get("quote", "")
    if category in ("start_date", "end_date", "graduation", "published_date"):
        candidate = value.get("start_date")
        from app.services.evidence import quoted_date_matches

        if candidate and quoted_date_matches(candidate, quote):
            return candidate
    if category == "duration":
        amount = value.get("amount")
        if (
            amount is not None
            and str(amount).removesuffix(".0") in quote
            and value.get("unit") in ("week", "weeks")
        ):
            return amount
    if category == "pay":
        amount = value.get("amount")
        if amount is not None and str(amount).removesuffix(".0") in quote:
            return {
                "amount": amount,
                "currency": value.get("currency"),
                "unit": value.get("unit"),
            }
    if category in ("work_authorization", "sponsorship"):
        text = value.get("text", "").casefold()
        if text in ("true", "false"):
            return text == "true"
    return None


def deterministic_assessments(analysis, criteria, facts):
    results = []
    by_field = {}
    for fact_id, fact in facts.items():
        by_field[fact["field"]] = (scalar(fact["value"]), fact_id)
    for criterion in criteria["rules"]:
        field = criterion["field"]
        expected = criterion["value"]
        actual = None
        if field == "company_exclusion":
            actual = analysis.get("company")
        elif field == "location":
            actual = analysis.get("locations") or None
        elif field == "work_mode":
            actual = analysis.get("work_mode")
            if actual == "unknown":
                actual = None
        elif field in FIELDS:
            for requirement in analysis["requirements"]:
                if requirement["category"] == FIELDS[field]:
                    actual = normalized_requirement(requirement)
                    if field == "start_date":
                        _, actual = start_bounds(requirement)
                    if actual is not None:
                        break
            if field == "end_date" and actual is None:
                start = None
                weeks = None
                for requirement in analysis["requirements"]:
                    if requirement["category"] == "start_date":
                        first, _ = start_bounds(requirement)
                        start = first or start
                    if requirement["category"] == "duration":
                        weeks = normalized_requirement(requirement) or weeks
                if start and isinstance(weeks, (int, float)):
                    for earliest in criteria["rules"]:
                        if (
                            earliest["field"] == "start_date"
                            and earliest["mode"] == "hard"
                        ):
                            start = max(start, earliest["value"])
                    actual = (
                        date.fromisoformat(start)
                        + timedelta(weeks=weeks)
                        - timedelta(days=1)
                    ).isoformat()
                elif start and start > expected:
                    actual = start
        else:
            continue
        if field == "pay":
            status = "unknown"
            if isinstance(actual, dict) and isinstance(expected, dict):
                if actual["currency"] == expected.get("currency") and actual[
                    "unit"
                ] == expected.get("unit"):
                    status = compare(
                        actual["amount"], criterion["operator"], expected["amount"]
                    )
        else:
            operator = (
                "on_or_after"
                if field == "start_date"
                else "on_or_before"
                if field == "end_date"
                else criterion["operator"]
            )
            status = compare(actual, operator, expected)
        results.append(
            {
                "requirement_index": None,
                "criterion_id": criterion["id"],
                "status": status,
                "fact_ids": [],
                "explanation": "程序按岗位原文与本次条件比较；缺失或精度不足保持未知。",
            }
        )
    # Qualification facts never reuse now/future sponsorship fields.
    fact_fields = {
        "work_authorization": "work_authorized_us",
        "start_date": "earliest_start_date",
        "end_date": "latest_end_date",
        "duration": "available_weeks",
        "graduation": "graduation_date",
    }
    for index, requirement in enumerate(analysis["requirements"]):
        category = requirement["category"]
        if requirement["strength"] != "required":
            continue
        fact_field = fact_fields.get(category)
        if category == "sponsorship":
            text = requirement["text"].casefold()
            if "future" in text:
                fact_field = "sponsorship_future_required"
            elif "now" in text or "currently" in text:
                fact_field = "sponsorship_now_required"
            else:
                results.append(
                    {
                        "requirement_index": index,
                        "criterion_id": None,
                        "status": "unknown",
                        "fact_ids": [],
                        "explanation": "未明确当前或未来担保要求，需本人确认。",
                    }
                )
                continue
        if not fact_field:
            continue
        value, fact_id = by_field.get(fact_field, (None, None))
        intent_id = None
        if category in ("start_date", "end_date"):
            for criterion in criteria["rules"]:
                if criterion["field"] == category and criterion["mode"] == "hard":
                    value = criterion["value"]
                    fact_id = None
                    intent_id = criterion["id"]
        target = normalized_requirement(requirement)
        if category == "start_date":
            _, target = start_bounds(requirement)
        status = "unknown"
        window_verified = False
        if category == "duration" and isinstance(target, (int, float)):
            earliest = None
            latest = None
            latest_id = None
            job_first = None
            job_last = None
            for criterion in criteria["rules"]:
                if criterion["mode"] != "hard":
                    continue
                if criterion["field"] == "start_date":
                    earliest = max(earliest or criterion["value"], criterion["value"])
                if criterion["field"] == "end_date":
                    latest = min(latest or criterion["value"], criterion["value"])
                    latest_id = criterion["id"]
            for item in analysis["requirements"]:
                if item["category"] == "start_date":
                    job_first, job_last = start_bounds(item)
                    if job_first:
                        break
            if earliest and latest and job_first and job_last:
                feasible = max(earliest, job_first)
                finish = (
                    date.fromisoformat(feasible)
                    + timedelta(weeks=target)
                    - timedelta(days=1)
                ).isoformat()
                status = (
                    "meets" if feasible <= job_last and finish <= latest else "conflict"
                )
                intent_id = latest_id
                fact_id = None
                window_verified = True
        if value is not None and target is not None:
            operator = "equals"
            if category == "start_date":
                operator = "on_or_before"
            if category == "end_date":
                operator = "on_or_after"
            if category == "duration":
                operator = "at_least"
            if not window_verified:
                status = compare(value, operator, target)
        results.append(
            {
                "requirement_index": index,
                "criterion_id": intent_id,
                "status": status,
                "fact_ids": [fact_id] if fact_id else [],
                "explanation": "程序使用已确认申请事实，未从学校或姓名推断。",
                "availability_verified": window_verified,
            }
        )
    return results
