"""Strict JSON boundary for model-generated editing instructions."""
import json


def strict_json_object(content: str) -> dict:
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate response field")
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("Non-finite response value")

    result = json.loads(content, object_pairs_hook=pairs, parse_constant=invalid_constant)
    if not isinstance(result, dict):
        raise ValueError("Expected a response object")
    return result
