"""Build user-facing gaps from final assessments, not stale model prose."""

from datetime import date
import re

LABELS = {
    "role": "岗位方向",
    "industry": "行业 / 主题",
    "location": "地区",
    "work_mode": "工作方式",
    "start_date": "入职时间",
    "end_date": "结束时间",
    "duration_weeks": "实习周数",
    "graduation_date": "毕业日期",
    "work_authorization": "工作资格",
    "sponsorship": "担保要求",
    "pay": "薪酬",
    "company_exclusion": "排除公司",
    "published_date": "发布日期",
}
TIME_CATEGORIES = {
    "start_date",
    "end_date",
    "duration",
    "availability",
    "schedule",
    "internship_dates",
    "internship_duration",
    "availability_window",
}


def availability_from_criteria(criteria):
    result = {
        "earliest_start_date": None,
        "latest_end_date": None,
        "criterion_ids": [],
        "minimum_desired_weeks": None,
        "duration_preference_mode": None,
    }
    for rule in criteria["rules"]:
        if rule["field"] == "start_date" and rule["mode"] == "hard":
            result["earliest_start_date"] = max(
                result["earliest_start_date"] or rule["value"], rule["value"]
            )
            result["criterion_ids"].append(rule["id"])
        if rule["field"] == "end_date" and rule["mode"] == "hard":
            result["latest_end_date"] = min(
                result["latest_end_date"] or rule["value"], rule["value"]
            )
            result["criterion_ids"].append(rule["id"])
        if rule["field"] == "duration_weeks" and rule["operator"] == "at_least":
            result["minimum_desired_weeks"] = rule["value"]
            result["duration_preference_mode"] = rule["mode"]
    first = result["earliest_start_date"]
    last = result["latest_end_date"]
    if first and last:
        result["calendar_window_days"] = (
            date.fromisoformat(last) - date.fromisoformat(first)
        ).days + 1
    return result


def feedback(matching, analysis, criteria):
    availability = availability_from_criteria(criteria)
    first = availability["earliest_start_date"]
    last = availability["latest_end_date"]
    known = []
    if first and last:
        known.append(
            "已记录个人可用时间窗：" + first + " 至 " + last + "，无需重复填写。"
        )
    elif first:
        known.append("已记录最早可入职日期：" + first + "。")
    elif last:
        known.append("已记录最晚实习结束日期：" + last + "。")
    if availability["minimum_desired_weeks"] is not None:
        known.append(
            "已记录实习时长"
            + (
                "偏好"
                if availability["duration_preference_mode"] == "preference"
                else "筛选条件"
            )
            + "：至少 "
            + str(availability["minimum_desired_weeks"])
            + " 周；这不是个人可持续周数。"
        )
    rules = {}
    for rule in criteria["rules"]:
        rules[rule["id"]] = rule
    missing = []
    optional = []
    gaps = []
    seen = set()
    preference_reasons = []
    for assessment in matching["assessments"]:
        index = assessment.get("requirement_index")
        requirement = analysis["requirements"][index] if index is not None else None
        criterion = rules.get(assessment.get("criterion_id"))
        status = assessment["status"]
        field = (
            requirement.get("category", "unknown")
            if requirement
            else criterion["field"]
            if criterion
            else "unknown"
        )
        label = LABELS.get(field, field)
        is_hard = bool(requirement and requirement["strength"] == "required") or bool(
            criterion and criterion["mode"] == "hard"
        )
        if criterion and criterion["mode"] == "preference":
            label = LABELS.get(criterion["field"], criterion["field"])
            value = criterion["value"]
            text = "、".join(value) if isinstance(value, list) else str(value)
            state = {
                "meets": "符合",
                "unknown": "尚未核实",
                "limited": "部分符合",
                "conflict": "不符合",
            }[status]
            preference_reasons.append(
                {
                    "text": label + "偏好：" + text + "（" + state + "）。",
                    "assessment_ids": [assessment["id"]],
                    "criterion_ids": [criterion["id"]],
                }
            )
        if status == "meets":
            continue
        if status == "conflict":
            if is_hard:
                gaps.append(
                    "与"
                    + (
                        "岗位要求“" + requirement["text"] + "”"
                        if requirement
                        else "已设置的" + label + "条件"
                    )
                    + "存在冲突。"
                )
            continue
        if status not in ("unknown", "limited"):
            continue
        origin = "profile"
        key = ""
        if criterion and field in ("start_date", "end_date"):
            origin = "source"
            key = "job_schedule"
            question = "岗位时间待核实：需要岗位的起止日期或持续周期，才能判断是否适配已填写的个人可用时间窗。"
        elif requirement and field in TIME_CATEGORIES and (first or last):
            origin = "source"
            key = "job_schedule"
            question = "岗位时间待核实：需要岗位的起止日期或持续周期，才能判断是否适配已填写的个人可用时间窗。"
            # An office requirement is separate from the already known date window.
            if re.search(
                r"onsite|on-site|office|办公室|到岗", requirement["text"], re.I
            ):
                origin = "profile"
                key = "onsite:" + requirement["text"]
                question = (
                    "需本人确认能否满足到岗安排：“"
                    + requirement["text"]
                    + "”。已填写的时间窗无需重复提供。"
                )
        elif requirement:
            question = (
                "需本人确认"
                + ("或补充相关经历：" if is_hard else "（可选加分项）：")
                + "“"
                + requirement["text"]
                + "”。"
            )
        elif criterion:
            origin = "source"
            question = (
                "岗位信息待核实：是否符合"
                + label
                + "条件（"
                + str(criterion["value"])
                + "）。"
            )
        else:
            question = "需核实此项岗位要求，尚无足够依据。"
        if not key:
            key = origin + ":" + question
        if key in seen:
            continue
        seen.add(key)
        item = {
            "field": key,
            "origin": origin,
            "reason": question,
            "question": question,
        }
        if is_hard:
            missing.append(item)
            gaps.append(question)
        else:
            optional.append(item)
    if known:
        preference_reasons.insert(
            0,
            {
                "text": known[0],
                "assessment_ids": [],
                "criterion_ids": availability["criterion_ids"],
            },
        )
    return {
        "known_information": known,
        "missing_items": missing,
        "optional_items": optional,
        "gaps": gaps,
        "preference_reasons": preference_reasons,
    }
