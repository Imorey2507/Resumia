"""Fixed model-facing fact representation; original values stay in domain storage."""

import json


def for_model(facts):
    result = []
    for fact in facts:
        if "value_text" in fact:
            result.append(fact)
            continue
        value = fact["value"]
        value_type = "null"
        if isinstance(value, bool):
            value_type = "boolean"
        elif isinstance(value, str):
            value_type = "string"
        elif isinstance(value, (int, float)):
            value_type = "number"
        elif isinstance(value, list):
            value_type = "array"
        elif isinstance(value, dict):
            value_type = "object"
        value_text = (
            value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        )
        result.append(
            {
                "id": fact["id"],
                "field": fact["field"],
                "value_text": value_text,
                "value_type": value_type,
                "state": fact["state"],
                "container_id": fact.get("container_id"),
            }
        )
    return result
