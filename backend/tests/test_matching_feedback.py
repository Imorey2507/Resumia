"""Confirmed search intent must not turn back into missing candidate facts."""

from test_acceptance import domain

import asyncio
from copy import deepcopy

from app.services.matching_feedback import availability_from_criteria, feedback
from app.services.evidence import canonical_analysis, canonical_matching
from app.services.jobs import decide
from app.skills.contracts import unwrap


def intent():
    return {
        "rules": [
            {
                "id": "start",
                "field": "start_date",
                "mode": "hard",
                "operator": "on_or_after",
                "value": "2027-06-10",
                "weight": None,
            },
            {
                "id": "end",
                "field": "end_date",
                "mode": "hard",
                "operator": "on_or_before",
                "value": "2027-09-20",
                "weight": None,
            },
            {
                "id": "duration",
                "field": "duration_weeks",
                "mode": "preference",
                "operator": "at_least",
                "value": 3,
                "weight": "normal",
            },
            {
                "id": "role",
                "field": "role",
                "mode": "preference",
                "operator": "any_of",
                "value": ["Applied AI"],
                "weight": "important",
            },
        ]
    }


def assessment(index=None, criterion=None, status="unknown"):
    return {
        "id": "assessment-" + str(index) + "-" + str(criterion),
        "requirement_index": index,
        "criterion_id": criterion,
        "status": status,
        "fact_ids": [],
        "explanation": "旧模型误称个人时间未知",
    }


def analysis():
    requirements = []
    for category, strength, text in [
        ("availability", "required", "Available for Summer 2027."),
        (
            "work_mode",
            "required",
            "Work in the Palo Alto office at least 4 days each week.",
        ),
        ("skill", "required", "Experience with ML/LLM or AI model evaluation."),
        ("experience", "preferred", "Open source contributions are a plus."),
    ]:
        requirements.append(
            {"category": category, "strength": strength, "text": text, "quote": text}
        )
    raw = (
        "\n".join([item["text"] for item in requirements])
        + "\nBuild useful AI systems."
    )
    return canonical_analysis(
        {
            "company": "Fixture",
            "title": "Applied AI Intern",
            "locations": ["Palo Alto"],
            "requirements": requirements,
            "responsibilities": ["Build useful AI systems."],
            "keywords": [],
        },
        raw,
        "fixture-source",
    )


def matching():
    rows = []
    for index in range(4):
        rows.append(assessment(index))
    for criterion in ["start", "end", "duration", "role"]:
        rows.append(assessment(criterion=criterion))
    return {
        "assessments": rows,
        "profile_fit": "transferable",
        "preference_fit": "moderate",
        "resume_reasons": [],
        "preference_reasons": ["个人实习起止日期、周数都未提供"],
        "gaps": ["请重复提供个人时间窗", "请补充该项的原始依据。"],
    }


def test_frozen_intent_exposes_confirmed_dates_without_fabricating_capacity():
    value = availability_from_criteria(intent())
    assert value["earliest_start_date"] == "2027-06-10"
    assert value["latest_end_date"] == "2027-09-20"
    assert value["calendar_window_days"] == 103
    assert (
        value["minimum_desired_weeks"] == 3
        and value["duration_preference_mode"] == "preference"
    )
    assert "available_weeks" not in value
    assert value["criterion_ids"] == ["start", "end"]


def test_date_window_is_given_to_matching_model_as_confirmed_intent(monkeypatch):
    from app.skills.job_matching.handler import run

    captured = []

    async def model(purpose, payload, schema):
        captured.append(payload)
        return matching()

    monkeypatch.setattr("app.skills.job_matching.handler.generate", model)
    unwrap(asyncio.run(run(analysis(), intent(), [])))
    assert captured[0]["candidate_availability"]["earliest_start_date"] == "2027-06-10"
    assert captured[0]["candidate_availability"]["latest_end_date"] == "2027-09-20"
    assert captured[0]["confirmed_facts"] == []


def test_goaly_shape_has_unique_actionable_gaps_and_no_false_missing_dates():
    result = canonical_matching(matching(), analysis(), "profile", intent(), "pending")
    questions = [item["question"] for item in result["missing_items"]]
    assert len(questions) == 3 and len(set(questions)) == 3
    assert sum("岗位时间待核实" in question for question in questions) == 1
    assert any("Palo Alto" in question for question in questions)
    assert any("ML/LLM" in question for question in questions)
    assert not any("原始依据" in question for question in questions)
    assert not any(
        "周数都未提供" in reason["text"] for reason in result["preference_reasons"]
    )
    assert not any("请重复" in text for text in result["gaps"])
    assert any(
        "2027-06-10" in text and "2027-09-20" in text
        for text in result["known_information"]
    )
    assert len(result["optional_items"]) == 3


def test_office_willingness_is_not_inferred_from_known_time_window():
    result = feedback(matching(), analysis(), intent())
    office = next(
        item for item in result["missing_items"] if "4 days" in item["question"]
    )
    assert office["origin"] == "profile"
    schedule = next(
        item for item in result["missing_items"] if item["field"] == "job_schedule"
    )
    assert schedule["origin"] == "source"


def test_optional_requirements_do_not_become_blocking_missing_items():
    data = analysis()
    model = matching()
    for row in model["assessments"]:
        if row["requirement_index"] in [0, 1, 2] or row["criterion_id"] in [
            "start",
            "end",
        ]:
            row["status"] = "meets"
    result = feedback(model, data, intent())
    assert result["missing_items"] == []
    assert any("Open source" in item["question"] for item in result["optional_items"])
    assert any("周数" in item["question"] for item in result["optional_items"])


def test_feedback_uses_this_search_snapshot_not_mutated_default_preferences():
    frozen = intent()
    changed = deepcopy(frozen)
    changed["rules"][0]["value"] = "2028-06-01"
    value = availability_from_criteria(frozen)
    assert value["earliest_start_date"] == "2027-06-10"


def test_missing_assessment_still_has_an_actionable_question():
    model = matching()
    model["assessments"] = []
    result = canonical_matching(model, analysis(), "profile", intent(), "pending")
    assert result["missing_items"]
    assert any("ML/LLM" in item["question"] for item in result["missing_items"])
    assert not any("原始依据" in item["question"] for item in result["missing_items"])


def test_unfounded_meets_is_retained_as_unknown_for_feedback():
    data = analysis()
    row = assessment(2, status="meets")
    model = {"assessments": [row], "profile_fit": "direct", "preference_fit": "strong"}
    outcome, _ = decide(data, model, {"rules": []}, True, True, {})
    assert outcome == "pending" and row["status"] == "unknown"


def test_feedback_rule_change_does_not_reuse_old_evaluation(domain, monkeypatch):
    from test_search_sources import install_models, request_for
    from app.main import enqueue
    from app.harness.worker import execute
    from app.repositories.db import one, many

    calls, facts = install_models(monkeypatch)
    facts.append(domain["fact"])

    async def reader(url):
        return {
            "raw_text": "Python required. Build tools.",
            "final_url": url,
            "completeness": "full",
            "open_status": "open",
            "limitations": [],
        }

    monkeypatch.setattr("app.tools.web_read.read_public", reader)
    body = request_for(domain)
    body["url"] = "https://fixture.invalid/jobs/feedback-version"
    for version in ["1.0", "1.1"]:
        monkeypatch.setattr("app.services.jobs.RULES_VERSION", version)
        task = enqueue("job_import", body, "feedback-" + version)
        asyncio.run(
            execute(one("SELECT * FROM task_runs WHERE id=?", (task["task_id"],)))
        )
    rows = many(
        "SELECT e.* FROM job_evaluations e JOIN jobs j ON j.id=e.job_id WHERE j.source_url=?",
        (body["url"],),
    )
    assert len(rows) == 2
    assert rows[0]["evaluation_key"] != rows[1]["evaluation_key"]
