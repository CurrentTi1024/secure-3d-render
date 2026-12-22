"""Run one 75-team edit cycle against local stateless CPU workers only."""

import asyncio
import base64
import copy
import json
import math
import time
from collections import Counter

import httpx

from .bench_capacity import options, sample


async def exercise_teams(client, urls, case, teams, seconds):
    """Each team picks one part and releases another halfway through its cycle."""
    assets, template = sample(case)
    files = {k: ("part.glb", v) for k, v in assets.items()}
    errors = Counter()
    completed = Counter()
    responses = []
    start = time.perf_counter()
    count = teams * 2

    async def request(i):
        team = i % teams
        due = start + seconds * i / count
        await asyncio.sleep(max(0, due - time.perf_counter()))
        nodes = copy.deepcopy(template)
        for node in nodes:
            node["id"] = f"team{team}-{node['id']}"
        phase = int(i >= teams)
        opts = options(nodes, "release" if phase else "pick", team)
        expected = nodes[phase]["id"]
        if phase:
            opts["selected"] = expected
        try:
            result = await client.post(
                urls[i % len(urls)] + "/api/v1/render/frame",
                files=files,
                data={"options": json.dumps({"nodes": nodes, **opts})},
            )
            code = result.json()["code"] if result.status_code == 200 else result.status_code
            if code:
                errors[str(code)] += 1
                return
            frame = result.json()["data"]
            if frame["selected"] != expected:
                errors["wrong-instance"] += 1
                return
            for key in ("image", "layer", "background"):
                if not base64.b64decode(frame[key], validate=True).startswith(
                    b"\x89PNG\r\n\x1a\n"
                ):
                    raise ValueError("Unexpected raster")
            completed[team] += 1
            responses.append(time.perf_counter() - due)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            errors[type(exc).__name__] += 1

    await asyncio.gather(*(request(i) for i in range(count)))
    elapsed = time.perf_counter() - start
    responses.sort()
    print(
        json.dumps(
            {
                "case": case,
                "teams": teams,
                "cycle_s": seconds,
                "scheduled_rps": count / seconds,
                "requests": count,
                "ok": len(responses),
                "teams_ok": sum(x == 2 for x in completed.values()),
                "errors": errors,
                "drain_s": round(max(0, elapsed - seconds), 2),
                "ms": {
                    label: round(responses[math.ceil(q * len(responses)) - 1] * 1000)
                    for label, q in [("p50", 0.5), ("p95", 0.95), ("max", 1)]
                    if responses
                },
            }
        ),
        flush=True,
    )
    if errors:
        raise RuntimeError("Team scenario failed")
