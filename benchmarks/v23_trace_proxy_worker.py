"""Disposable synthetic CPU replay worker. Never deploy this diagnostic entrypoint."""

import json
from uuid import UUID

import uvicorn

from workshop_render import main
from workshop_render.geometry import scene_budget, shared_proxy_cache

BASE_SCOPE = 0x11111111111141118111111111111111
events = []
ordinal = 0


def trace(event, **fields):
    events.append({"event": event, **fields})


def team_number(scope):
    if not isinstance(scope, bytes):
        return None
    diff = UUID(bytes=scope).int - BASE_SCOPE
    return diff + 1 if 0 <= diff < 75 else None


original_compute = main.compute
original_proxy = scene_budget.proxy_model
original_native = scene_budget.native_stats
original_static = scene_budget.static_stats
original_get = shared_proxy_cache.SharedProxyCache.get
original_put = shared_proxy_cache.SharedProxyCache.put


def traced_compute(action, opts, payloads):
    global ordinal
    ordinal += 1
    events.clear()
    try:
        return original_compute(action, opts, payloads)
    except Exception as exc:
        import traceback
        from pathlib import Path

        trace(
            "compute-failed",
            error=type(exc).__name__,
            locations=[
                [Path(frame.filename).name, frame.name, frame.lineno]
                for frame in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
        )
        raise
    finally:
        # Synthetic-only sequence and bounded numeric metadata. No credential,
        # cache key, source bytes, exception text or request body is printed.
        print(
            "DIAG " + json.dumps({"ordinal": ordinal, "action": action, "events": events}),
            flush=True,
        )


def traced_proxy(raw, key, stats, cap, scope=None):
    trace(
        "proxy",
        team=team_number(scope),
        source=key.hex(),
        cap=cap,
        faces=stats.triangles,
        local_hit=(scope, key, cap) in scene_budget._proxy_cache,
    )
    result = original_proxy(raw, key, stats, cap, scope)
    trace("restored", faces=scene_budget.count(result))
    return result


def traced_native(raw, scope=None):
    result = original_native(raw, scope)
    trace("native-stats", faces=result.triangles)
    return result


def traced_static(raw, key, scope=None):
    result = original_static(raw, key, scope)
    trace("static-stats", faces=result.triangles)
    return result


def traced_get(self, scope, source, cap):
    value = original_get(self, scope, source, cap)
    trace("shared-get", hit=value is not None, cap=cap)
    return value


def traced_put(self, scope, source, cap, raw):
    trace("shared-put-attempt", cap=cap, bytes=len(raw))
    return original_put(self, scope, source, cap, raw)


main.compute = traced_compute
scene_budget.proxy_model = traced_proxy
scene_budget.native_stats = traced_native
scene_budget.static_stats = traced_static
shared_proxy_cache.SharedProxyCache.get = traced_get
shared_proxy_cache.SharedProxyCache.put = traced_put

if __name__ == "__main__":
    uvicorn.run(main.app, host="0.0.0.0", port=8921)
