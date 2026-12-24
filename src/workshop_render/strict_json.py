"""Strict JSON parsing for bounded render request metadata."""

import json
import math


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

    def finite_float(token):
        result = float(token)
        if not math.isfinite(result):
            invalid_constant(token)
        return result

    def bounded_int(token):
        # Values in the private protocol never need arbitrary precision. Avoid
        # CPython's plain ValueError for oversized numeric literals being
        # mistaken for an infrastructure 503.
        if len(token.removeprefix("-")) > 256:
            invalid_constant(token)
        return int(token)

    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="strict")
    parsed = json.loads(value, object_pairs_hook=unique_pairs,
                        parse_constant=invalid_constant, parse_float=finite_float, parse_int=bounded_int)
    # CPython accepts escaped lone surrogates; validate keys and values after
    # decoding. Proper escaped pairs are combined by the standard decoder.
    pending = [parsed]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if any(0xD800 <= ord(c) <= 0xDFFF for c in item):
                raise json.JSONDecodeError("Invalid Unicode scalar", "", 0)
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return parsed
