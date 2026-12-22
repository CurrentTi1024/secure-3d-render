"""Strict JSON parsing for bounded render request metadata."""

import json


def strict_loads(value):
    def unique_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise json.JSONDecodeError("Duplicate JSON key", "", 0)
            result[key] = item
        return result

    def invalid_constant(value):
        raise json.JSONDecodeError("Invalid JSON constant", value, 0)

    return json.loads(value, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
