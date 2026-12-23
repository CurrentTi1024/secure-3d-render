"""Opt-in synthetic warm ingress probe; never used in production or capacity acceptance."""

import json
import os
import secrets
from uuid import UUID

import uvicorn

from workshop_render import main
from workshop_render.geometry import scene_budget, shared_proxy_cache

BASE_SCOPE = 0x11111111111141118111111111111111
EXPECTED = bytes.fromhex(os.environ["BENCHMARK_SYNTHETIC_MACHINE_SHA256"])
sequence = None
original_parse = main.parse_payload
original_compute = main.compute
original_proxy = scene_budget.proxy_model
original_put = shared_proxy_cache.SharedProxyCache.put


def team_number(scope):
    if not isinstance(scope, bytes) or len(scope) != 16:
        return None
    offset = UUID(bytes=scope).int - BASE_SCOPE
    return offset + 1 if 0 <= offset < 75 else None


def emit(kind, scope, source, cap, **extra):
    # No raw source hash, cache key, credentials, model content, or workspace ID.
    try:
        print(
            "BENCH_PROXY "
            + json.dumps(
                {
                    "kind": kind,
                    "diagnostic_sequence": sequence,
                    "team": team_number(scope),
                    "cap": cap,
                    "source_match": isinstance(source, bytes)
                    and secrets.compare_digest(source, EXPECTED),
                    **extra,
                },
                separators=(",", ":"),
            ),
            flush=True,
        )
    except Exception:
        # Instrumentation must not alter the production result; missing trace fails the harness gate.
        pass


async def traced_parse(request, action):
    global sequence
    sequence = None
    value = await original_parse(request, action)
    header = request.headers.get("x-render-diagnostic-sequence", "")
    if header.isascii() and header.isdecimal() and 1 <= len(header) <= 9:
        sequence = int(header)
    return value


def traced_compute(action, opts, payloads):
    global sequence
    try:
        return original_compute(action, opts, payloads)
    finally:
        sequence = None


def traced_proxy(raw, key, stats, cap, scope=None):
    emit("proxy", scope, key, cap, source_faces=stats.triangles)
    return original_proxy(raw, key, stats, cap, scope)


def traced_put(self, scope, source, cap, raw):
    emit("put", scope, source, cap, derivative_bytes=len(raw))
    return original_put(self, scope, source, cap, raw)


main.parse_payload = traced_parse
main.compute = traced_compute
scene_budget.proxy_model = traced_proxy
shared_proxy_cache.SharedProxyCache.put = traced_put

if __name__ == "__main__":
    uvicorn.run(main.app, host="0.0.0.0", port=8921, log_config="/benchmark-log-config.json")
