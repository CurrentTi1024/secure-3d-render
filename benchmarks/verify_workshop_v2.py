"""Exercise the public V2 workflow over real local HTTP and a real software VTK worker.

Uses disposable SQLite/file storage and a loopback-only deterministic AI service.
It never reads the operator's stored assets or talks to a company AI service.
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import io
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
from PIL import Image

from workshop_render.samples import fixture

from .browser_gateway import browser_gateway
from .preview_segmentation import annotated_reference, preview_mask
from .storage_docker import production_storage

ROOT = Path(__file__).resolve().parents[1]

VIEWS = ("front", "back", "left", "right", "top", "bottom")
PNG = b"\x89PNG\r\n\x1a\n"
RIG = b"""<robot name="acceptance_rig">
<link name="base"><visual><origin xyz="0 0 .075"/><geometry><box size=".25 .22 .15"/></geometry></visual></link>
<link name="tool"><visual><origin xyz=".17 0 .02"/><geometry><box size=".34 .08 .08"/></geometry></visual></link>
<joint name="axis" type="revolute"><parent link="base"/><child link="tool"/><origin xyz="0 0 .21"/>
<axis xyz="0 0 1"/><limit lower="-1.57" upper="1.57" effort="10" velocity="1"/></joint>
</robot>"""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def encode_image(fmt: str, val: int) -> str:
    with io.BytesIO() as buffer:
        Image.new("L", (96, 64), val).save(buffer, fmt)
        return base64.b64encode(buffer.getvalue()).decode("ascii")


@contextmanager
def fake_ai(token: str, sample_path: Path | None = None):
    glb = fixture("block")
    reference = annotated_reference(sample_path)
    jobs = {}
    attempts = Counter()
    guard = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body, media="application/json"):
            payload = json.dumps(body).encode() if media == "application/json" else body
            self.send_response(status)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def allowed(self):
            if self.headers.get("Authorization") != "Bearer " + token:
                self.reply(401, {})
                return False
            return True

        def do_POST(self):
            if not self.allowed():
                return
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length < 8_016_000:
                self.reply(400, {})
                return
            fields = json.loads(self.rfile.read(length))
            if self.path == "/segment":
                jpeg = base64.b64decode(fields["frame"], validate=True)
                points = fields["points"]
                with Image.open(io.BytesIO(jpeg), formats=["JPEG"]) as frame:
                    if max(frame.size) > 2048:
                        self.reply(400, {})
                        return
                    mask, kind = preview_mask(frame, points, reference)
                with io.BytesIO() as buffer:
                    mask.save(buffer, "PNG")
                    encoded = base64.b64encode(buffer.getvalue()).decode()
                key = hashlib.sha256(jpeg + json.dumps(points).encode()).hexdigest()[:24]
                self.reply(200, {"maskId": f"test-mask-{kind}-{key}", "maskPng": encoded})
                return
            if self.path not in {"/generate", "/reconstruct"}:
                self.reply(404, {})
                return
            request = str(fields["requestId"])
            with guard:
                if request not in jobs:
                    prompt = fields.get("prompt", "")
                    attempts[prompt] += 1
                    jobs[request] = (
                        "failed"
                        if prompt == "retry-fixture" and attempts[prompt] == 1
                        else "succeeded",
                        glb if self.path == "/reconstruct" else RIG,
                    )
            self.reply(200, {"jobId": request})

        def do_GET(self):
            if not self.allowed():
                return
            parts = self.path.strip("/").split("/")
            if len(parts) < 2 or parts[0] != "jobs":
                self.reply(404, {})
                return
            with guard:
                result = jobs.get(parts[1])
            if result is None:
                self.reply(404, {})
            elif len(parts) == 3 and parts[-1] == "model" and result[0] == "succeeded":
                self.reply(200, result[1], "application/octet-stream")
            elif len(parts) == 2:
                self.reply(200, {"status": result[0]})
            else:
                self.reply(404, {})

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", attempts
        finally:
            server.shutdown()
            thread.join(timeout=5)


def verify_headers(response):
    require("no-store" in response.headers.get("cache-control", ""), "cache boundary")
    require(response.headers.get("x-content-type-options") == "nosniff", "type barrier")


def png_content(data):
    require(data.startswith(PNG), "not a PNG")
    with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
        require(image.width > 0 and image.height > 0, "empty image")
        image.verify()


class Public:
    def __init__(self, client):
        self.client = client

    def json(self, method, route, *, code=0, **kwargs):
        require(method == "POST", "Only POST application routes are permitted")
        kwargs.setdefault("json", {})
        response = self.client.request(method, route, **kwargs)
        verify_headers(response)
        require(response.status_code == 200, f"{route}: HTTP {response.status_code}")
        body = response.json()
        require(set(body) == {"code", "message", "data"}, f"{route}: invalid envelope")
        require(
            body["code"] == code,
            f"{route}: wanted {code}, got {body['code']}: {body['message']}",
        )
        return body["data"]

    def image(self, route, **payload):
        response = self.client.post(route, json=payload)
        verify_headers(response)
        require(
            response.status_code == 200 and response.headers["content-type"] == "image/png",
            f"{route}: not an image response",
        )
        png_content(response.content)
        return hashlib.sha256(response.content).hexdigest()

    def rev(self):
        return self.json("POST", "/api/legacy/v1/state")["revision"]

    def generate(self, name, kind, **payload):
        initial = self.json("POST", "/api/generation/v1/submit", json=dict(name=name, kind=kind, **payload))
        return initial["id"]

    def wait_job(self, job, terminal):
        for _ in range(32):
            out = self.json("POST", "/api/tasks/v1/sync", json={"job": job})
            if out["status"] == terminal:
                return
            require(
                out["status"] in {"pending", "queued", "running", "processing", "submitting"},
                f"Unexpected terminal status: {out['status']}",
            )
            time.sleep(0.1)
        raise TimeoutError(f"Generation task did not reach {terminal}.")

    def accept(self, job, name):
        data = dict(
            action="save",
            requestId=secrets.token_hex(8),
            expectedRevision=self.rev(),
            name=name,
        )
        route = "/api/tasks/v1/decide"
        data["job"] = job
        got = self.json("POST", route, json=data)
        require(self.json("POST", route, json=data) == got, "decision replay changed outcome")
        self.json("POST", route, json=dict(data, action="discard"), code=409)
        return self.json("POST", "/api/assets/v1/get", json={"id": got["assetId"]})

    def frame(self, scene, seq, revision, **options):
        return self.json(
            "POST",
            "/api/drafts/v1/frame",
            json=dict(scene=scene, frameSeq=seq, revision=revision, **options),
        )


def make_node(asset, instance, **extra):
    return dict(id=instance, assetId=asset["id"], assetVersion=asset["version"], **extra)


def flow(api: Public, attempts: Counter):
    media = dict(frame=encode_image("JPEG", 80), points=[dict(x=0.5, y=0.5, positive=True)])
    mask = api.json("POST", "/api/generation/v1/segment", json=media)
    require("mask" in mask and "preview" in mask, "no mask returned")
    png_content(base64.b64decode(mask["preview"], validate=True))
    phase_revision = api.rev()
    image = api.generate("SINGLE-Raw machine", "image", mask=mask["mask"])
    api.wait_job(image, "ready")
    require(api.rev() == phase_revision, "generation status should not invalidate drafts")
    hashes = [api.image("/api/tasks/v1/preview", job=image, view=view) for view in VIEWS]
    require(len(set(hashes)) >= 3, "orthographic views look identical")
    api.json("POST", "/api/tasks/v1/preview", json=dict(job=image, view="assets"), code=422)
    machine = api.accept(image, "SINGLE-Machine")
    single = api.json("POST", "/api/drafts/v1/get", json={"id": machine["id"]})["scene"]
    single["instances"][0]["dimensionsMm"] = [1200, 600, 300]
    calibration = api.json(
        "POST",
        "/api/drafts/v1/save",
        json=dict(
            expectedRevision=api.rev(),
            requestId="calibrate-machine",
            kind="single",
            id=machine["id"],
            name="SINGLE-Machine",
            scene=single,
        ),
    )
    machine = api.json("POST", "/api/assets/v1/get", json={"id": machine["id"]})
    require(
        machine["version"] == calibration["version"] == 2 and machine["calibrated"],
        "calibration failed to create new source version",
    )
    require(
        all(abs(x - y) < 0.01 for x, y in zip(machine["dimensions"], [1200, 600, 300])),
        "unexpected calibrated dimensions",
    )
    current = api.rev()
    leaf = dict(schemaVersion=1, instances=[make_node(machine, "measure")])
    dim = api.frame(
        leaf,
        4,
        current,
        view="front",
        span=1200,
        center=[0, 300, 0],
        points=[[0.45, 0.5], [0.55, 0.5]],
    )
    require(
        dim.get("distance", 0) > 0 and dim.get("calibrated") is True,
        "calibrated two-point measurement",
    )

    retry = api.generate("SINGLE-Arm with tool joint", "text", prompt="retry-fixture")
    api.wait_job(retry, "failed")
    past = api.json("POST", "/api/tasks/v1/list")["total"]
    again = api.json("POST", "/api/tasks/v1/retry", json={"job": retry})
    require(again["id"] == retry, "retry replaced the task ID")
    api.wait_job(retry, "ready")
    require(api.json("POST", "/api/tasks/v1/list")["total"] == past, "retry duplicated the task")
    require(attempts["retry-fixture"] == 2, "unexpected provider attempts")
    arm = api.accept(retry, "SINGLE-Arm with tool joint")
    require(arm.get("controls") and "tool" in arm.get("links", []), "lost source joint data")
    discarded = api.generate("SINGLE-Variant not needed", "text", prompt="discard-fixture")
    api.wait_job(discarded, "ready")
    decision = dict(expectedRevision=api.rev(), requestId="discard-variant", action="discard")
    out = api.json("POST", "/api/tasks/v1/decide", json=dict(decision, job=discarded))
    require(out["status"] == "discarded", "discard failed")
    api.json("POST", "/api/tasks/v1/preview", json=dict(job=discarded, view="front"), code=404)

    instances = [
        make_node(machine, "machine", name="Machine"),
        make_node(
            arm, "arm-a", name="First arm", positionMm=[930, 0, 200], joints={"axis": 0.25}
        ),
        make_node(
            arm, "arm-b", name="Second arm", positionMm=[-930, 0, 100], joints={"axis": -0.3}
        ),
        make_node(
            machine,
            "mounted-tool",
            name="Mounted tool",
            parentId="arm-a",
            linkId="tool",
            positionMm=[120, 0, 0],
            dimensionsMm=[150, 120, 100],
        ),
    ]
    scene = dict(schemaVersion=1, instances=instances)
    rev = api.rev()
    frame = api.frame(scene, 11, rev, view="iso")
    require(frame.get("frameSeq") == 11, "frame sequence lost")
    png_content(base64.b64decode(frame["image"], validate=True))
    moved = copy.deepcopy(scene)
    moved["instances"][1]["joints"]["axis"] = 0.6
    shifted = api.frame(moved, 12, rev, view="iso")
    require(shifted["image"] != frame["image"], "joint pose did not affect rendering")
    duplicate = copy.deepcopy(scene)
    duplicate["instances"][1]["id"] = "machine"
    api.json(
        "POST",
        "/api/drafts/v1/frame",
        code=422,
        json=dict(revision=rev, scene=duplicate, frameSeq=13),
    )
    body = dict(
        expectedRevision=rev,
        requestId="default-save",
        kind="assembly",
        name="ASSEMBLY-V2 stockroom assembly",
        scene=scene,
    )
    # A retry from another request thread must replay the same committed response.
    with ThreadPoolExecutor(2) as pool:
        saved, replay = list(
            pool.map(lambda _: api.json("POST", "/api/drafts/v1/save", json=body), range(2))
        )
    require(saved == replay, "concurrent retry saved a second assembly")
    persisted = api.json("POST", "/api/drafts/v1/get", json={"id": saved["id"]})
    require(len(persisted["scene"]["instances"]) == 4, "draft did not preserve instances")
    persisted_tool = persisted["scene"]["instances"][3]
    require(
        persisted_tool["parentId"] == "arm-a" and persisted_tool["linkId"] == "tool",
        "workcell did not preserve attachment",
    )
    api.json("POST", "/api/drafts/v1/save", code=409, json=dict(body, requestId="stale-save"))
    response = api.client.post(f"/api/assets/{arm['id']}/model.glb", json={})
    require(
        response.status_code == 404 and not response.content.startswith(b"glTF"),
        "public source route unexpectedly exposed",
    )
    return (
        persisted["scene"],
        api.rev(),
        saved["id"],
        arm["id"],
        {
            "orthographic_distinct": len(set(hashes)),
            "assembly_instances": 4,
            "provider_attempts": attempts["retry-fixture"],
        },
    )


def pressure(client, scene, revision, rate, seconds):
    kinds = ("catalog", "frame", "tasks", "frame")
    # Immutable client and request body are shared; each thread submits independent messages.
    async_from = time.perf_counter() + 0.25

    def one(i):
        due = async_from + i / rate
        time.sleep(max(0, due - time.perf_counter()))
        op = kinds[i % len(kinds)]
        if op == "frame":
            r = client.post(
                "/api/drafts/v1/frame",
                json=dict(revision=revision, frameSeq=i, view="iso", scene=scene),
            )
        else:
            r = client.post(
                "/api/tasks/v1/list" if op == "tasks" else "/api/assets/v1/list",
                json={} if op == "tasks" else {"scope": "all"},
            )
        verify_headers(r)
        body = r.json()
        code = body["code"]
        if code == 0 and op == "frame":
            require(body["data"]["frameSeq"] == i, "mixed frame sequence under load")
            require(
                base64.b64decode(body["data"]["image"], validate=True).startswith(PNG),
                "load response is not a frame",
            )
        return op, code, (time.perf_counter() - due) * 1000

    count = rate * seconds
    with ThreadPoolExecutor(min(24, count)) as pool:
        completed = list(pool.map(one, range(count)))
    statuses = Counter(code for _, code, _ in completed)
    durations = sorted(ms for _, _, ms in completed)
    frame_durations = sorted(
        ms for kind, code, ms in completed if kind == "frame" and code == 0
    )

    def p(seq, q):
        return round(seq[max(0, math.ceil(len(seq) * q) - 1)], 1) if seq else None

    require(set(statuses) <= {0, 429, 503}, f"Unexpected load result: {dict(statuses)}")
    if rate <= 3:
        require(statuses[0] == count, f"Normal-rate requests were rejected: {dict(statuses)}")
    return dict(
        rps=rate,
        seconds=seconds,
        requests=count,
        results=dict(statuses),
        p50_ms=p(durations, 0.5),
        p95_ms=p(durations, 0.95),
        max_ms=p(durations, 1),
        successful_frame_p95_ms=p(frame_durations, 0.95),
        drained_seconds=round(max(0, time.perf_counter() - async_from - seconds), 2),
    )


def start_service(stack, env, directory, entry, route, ready, headers=None):
    for _ in range(3):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                entry,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=directory,
            env=env,
        )
        stack.callback(proc.wait, timeout=10)
        stack.callback(lambda p=proc: p.terminate() if p.poll() is None else None)
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False, timeout=1.0) as client:
            for _ in range(100):
                if proc.poll() is not None:
                    break
                try:
                    response = client.post(url + route, headers=headers, json={})
                    if response.is_success and ready(response.json()):
                        return url
                except (httpx.HTTPError, ValueError):
                    pass
                time.sleep(0.1)
        if proc.poll() is None:
            raise RuntimeError(f"{entry} did not report expected readiness")
    raise RuntimeError(f"{entry} failed to start")


def tenant_pressure(client, headers):
    """Independent production-trusted project IDs; catalog only, no simulated drag."""
    count, rate = 75, 30
    start = time.perf_counter() + 0.25

    def one(i):
        due = start + i / rate
        time.sleep(max(0, due - time.perf_counter()))
        response = client.post(
            "/api/assets/v1/list",
            json={"scope": "all"},
            headers=dict(headers, **{"X-Workshop-Project": f"2027/team{i}/acceptance"}),
        )
        body = response.json()
        require(
            response.status_code == 200 and body["code"] == 0 and body["data"]["total"] == 0,
            "cold isolated catalog wrong or other project leaked",
        )
        return (time.perf_counter() - due) * 1000

    with ThreadPoolExecutor(16) as pool:
        elapsed = sorted(pool.map(one, range(count)))
    return dict(
        teams=count,
        requests=count,
        target_rps=rate,
        p95_ms=round(elapsed[math.ceil(count * 0.95) - 1], 1),
        max_ms=round(elapsed[-1], 1),
    )


def check_access_and_revision(api, draft_id, arm_id, production_headers=None):
    rev = api.rev()
    saved = api.json("POST", "/api/drafts/v1/get", json={"id": draft_id})
    publication = api.json(
        "POST",
        "/api/drafts/v1/save",
        json=dict(
            expectedRevision=rev,
            requestId="published-once",
            kind="publish",
            id=draft_id,
            name="Published workcell",
            scene=saved["scene"],
        ),
    )
    frozen = api.image("/api/assets/v1/preview", id=publication["id"], view="iso")
    if production_headers:
        separate = dict(production_headers, **{"X-Workshop-Project": "2027/other/fixture"})
        judge = dict(production_headers, **{"X-Workshop-Role": "judge"})
        denied = api.client.post("/api/drafts/v1/get", headers=separate, json={"id": draft_id})
        require(denied.json()["code"] == 404, "cross-project draft exposed")
        view = api.client.post(
            "/api/assets/v1/preview", headers=judge, json=dict(id=publication["id"], view="iso")
        )
        require(
            view.status_code == 200 and hashlib.sha256(view.content).hexdigest() == frozen,
            "judge cannot view the published snapshot",
        )
        write = api.client.post("/api/drafts/v1/save", headers=judge, json={})
        require(write.status_code == 401, "judge was allowed to write")
        with httpx.Client(base_url=str(api.client.base_url), trust_env=False) as anonymous:
            require(
                anonymous.post("/api/access/v1/get", json={}).status_code == 401, "gateway token not enforced"
            )
    options = dict(expectedRevision=api.rev(), requestId="soft-delete-arm")
    deleted = api.json("POST", "/api/assets/v1/delete", json=dict(options, id=arm_id))
    require(
        api.json("POST", "/api/assets/v1/delete", json=dict(options, id=arm_id)) == deleted,
        "delete replay changed outcome",
    )
    api.json("POST", "/api/assets/v1/get", json={"id": arm_id}, code=404)
    reopened = api.json("POST", "/api/drafts/v1/get", json={"id": draft_id})
    require(len(reopened["scene"]["instances"]) == 4, "soft delete removed pinned instances")
    frame = api.frame(reopened["scene"], 31, api.rev(), draftId=draft_id)
    png_content(base64.b64decode(frame["image"], validate=True))
    require(
        api.image("/api/assets/v1/preview", id=publication["id"], view="iso") == frozen,
        "published snapshot changed after deleting a referenced source",
    )
    return {
        "published_png_unchanged": True,
        "soft_deleted_source_pins_retained": True,
        "gateway_and_two_projects": production_headers is not None,
    }


def seed_preview_library(directory, api_root, env, project_key):
    from .vendor_models import gripper

    fixtures = ROOT / "benchmarks/fixtures"
    entries = [
        ("KUKA LWR · 示例", "arm", "kuka", "KUKA", (fixtures / "kuka.zip").read_bytes()),
        (
            "Panda · 示例",
            "arm",
            "franka-robotics",
            "Franka Robotics",
            (fixtures / "panda.zip").read_bytes(),
        ),
        (
            "xArm 夹爪 · 示例",
            "gripper",
            "ufactory",
            "UFACTORY",
            gripper((fixtures / "xarm6_with_gripper.zip").read_bytes()),
        ),
    ]
    catalog = []
    for i, (name, category, vendor, vendor_name, data) in enumerate(entries):
        filename = f"public-demo-{i}.zip"
        (directory / filename).write_bytes(data)
        catalog.append(
            dict(
                name=name,
                category=category,
                vendor=vendor,
                vendorName=vendor_name,
                file=filename,
                sha256=hashlib.sha256(data).hexdigest(),
            )
        )
    manifest = directory / "public-preview-catalog.json"
    manifest.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    subprocess.run(
        [sys.executable, "-m", "workshop_api.library", project_key, str(manifest)],
        cwd=api_root,
        env=env,
        check=True,
        timeout=40,
    )


def run(args):
    with tempfile.TemporaryDirectory(prefix="workshop-v2-") as temp, ExitStack() as stack:
        token = secrets.token_hex(24)
        sample_path = (
            args.frontend_root / "public" / "demo" / "cleanroom-sample.png"
            if args.frontend_root else None
        )
        endpoint, attempts = stack.enter_context(fake_ai(token, sample_path))
        env = dict(
            os.environ,
            DATA_ROOT=temp,
            RENDER_DEVICE=args.render_device,
            WORKER_TOKEN=secrets.token_hex(32),
            AI_URL=endpoint,
            AI_TOKEN=token,
            PYTHONDONTWRITEBYTECODE="1",
        )
        for key in (
            "DATABASE_URL",
            "MINIO_ENDPOINT",
            "MINIO_ACCESS_KEY",
            "MINIO_SECRET_KEY",
            "MINIO_BUCKET",
            "MINIO_CA_BUNDLE",
            "GATEWAY_TOKEN",
            "LOCAL_DEMO",
        ):
            env.pop(key, None)
        env["PYTHONPATH"] = os.pathsep.join(
            [str(ROOT / "src"), str(args.api_root / "src"), env.get("PYTHONPATH", "")]
        )
        worker = start_service(
            stack,
            env,
            ROOT,
            args.scene_entry,
            "/api/render/v1/health",
            lambda data: data.get("code") == 0 and data.get("data", {}).get("backend") == "llvmpipe",
        )
        env["RENDER_URL"] = worker
        production_headers = None
        storage = {"mode": "disposable SQLite and files"}
        if args.docker:
            connections, images = stack.enter_context(production_storage(Path(temp)))
            gateway = secrets.token_hex(32)
            env.update(connections, GATEWAY_TOKEN=gateway)
            production_headers = {
                "X-Gateway-Token": gateway,
                "X-Workshop-Project": "2027/workshop/v2",
                "X-Workshop-Role": "editor",
            }
            storage = dict(mode="Docker PostgreSQL and private TLS MinIO", **images)
        else:
            env["LOCAL_DEMO"] = "1"
        headers = {"X-Workshop": "1", **(production_headers or {})}
        address = start_service(
            stack,
            env,
            args.api_root,
            args.api_entry,
            "/api/access/v1/get",
            lambda data: data.get("code") == 0 and data.get("data", {}).get("role") == "editor",
            headers,
        )
        with httpx.Client(
            base_url=address, timeout=60, trust_env=False, headers=headers
        ) as client:
            boundary = Public(client)
            rendered, _, item, arm, checks = flow(boundary, attempts)
            print("v2 flow", json.dumps(checks), flush=True)
            if args.frontend_root:
                with browser_gateway(
                    address,
                    args.frontend_dist or args.frontend_root / "dist",
                    production_headers or {},
                    port=args.preview_port,
                ) as web:
                    if args.preview_minutes:
                        key = (production_headers or {}).get(
                            "X-Workshop-Project", "2027/demo/local"
                        )
                        seed_preview_library(Path(temp), args.api_root, env, key)
                        print(f"Preview ready: {web}", flush=True)
                        time.sleep(args.preview_minutes * 60)
                        return {"preview": "closed", "minutes": args.preview_minutes}
                    subprocess.run(
                        ["node", str(ROOT / "benchmarks/verify_workshop_browser.cjs"), web],
                        cwd=args.frontend_root,
                        check=True,
                        timeout=100,
                    )
                channels = os.getenv("WORKSHOP_TEST_CHANNELS", "chrome,msedge").split(",")
                checks["built_browser_channels"] = channels
                checks["built_browser_chrome_edge"] = {"chrome", "msedge"}.issubset(channels)
            # Browser acceptance can persist assets and advance the shared project revision.
            revision = boundary.rev()
            load = []
            for rate in (3, 8):
                result = pressure(client, rendered, revision, rate, args.seconds)
                load.append(result)
                print("mixed load", json.dumps(result), flush=True)
            checks.update(check_access_and_revision(boundary, item, arm, production_headers))
            if production_headers:
                loaded = tenant_pressure(client, production_headers)
                print("isolated catalog load", json.dumps(loaded), flush=True)
                checks["isolated_catalog_load"] = loaded
                replica = start_service(
                    stack,
                    env,
                    args.api_root,
                    args.api_entry,
                    "/api/access/v1/get",
                    lambda data: data.get("code") == 0,
                    headers,
                )
                with httpx.Client(
                    base_url=replica, headers=headers, timeout=20, trust_env=False
                ) as rc:
                    restored = Public(rc).json("POST", "/api/drafts/v1/get", json={"id": item})
                    require(
                        restored["scene"] == rendered,
                        "second process did not restore saved state",
                    )
                    checks["fresh_api_process_reopened_pg_minio_draft"] = True
            return dict(
                runtime="VTK llvmpipe",
                render_device=args.render_device,
                storage=storage,
                ai="deterministic loopback fixture",
                flow=checks,
                mixed_load=load,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    folder = ROOT.with_name("secure-3d-render-api")
    if not folder.exists():
        folder = ROOT.with_name("api")
    parser.add_argument("--api-root", type=Path, default=folder)
    parser.add_argument("--api-entry", default="workshop_api.main:app")
    parser.add_argument("--scene-entry", default="workshop_render.main:app")
    parser.add_argument("--seconds", type=int, default=10)
    parser.add_argument(
        "--render-device", choices=("cpu", "auto"), default="cpu",
        help="CPU uses OSMesa; auto permits an installed EGL software context. Readiness still requires llvmpipe.",
    )
    parser.add_argument(
        "--docker", action="store_true", help="Use disposable real PG and TLS MinIO"
    )
    parser.add_argument(
        "--frontend-root", type=Path, help="Use this checkout's built dist and local Playwright"
    )
    parser.add_argument("--frontend-dist", type=Path, help="Use a separate built dist for browser verification")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--preview-minutes", type=int, default=0)
    parser.add_argument("--preview-port", type=int, default=0)

    args = parser.parse_args()
    if not 0 <= args.preview_minutes <= 480:
        parser.error("--preview-minutes must be 0–480")
    if args.preview_port and (
        not args.preview_minutes or not 1024 <= args.preview_port <= 65535
    ):
        parser.error("--preview-port requires preview mode and a port between 1024 and 65535")
    if args.preview_port:
        with socket.socket() as check:
            check.settimeout(0.25)
            if check.connect_ex(("127.0.0.1", args.preview_port)) == 0:
                parser.error("preview port unavailable; choose a different --preview-port")
    if args.frontend_dist and not args.frontend_root:
        parser.error("--frontend-dist requires --frontend-root for Playwright and demo fixtures")
    if args.frontend_dist and not (args.frontend_dist / "index.html").is_file():
        parser.error("--frontend-dist must contain index.html")
    if args.preview_minutes and not args.frontend_root:
        parser.error("--preview-minutes requires --frontend-root")
    if not 1 <= args.seconds <= 1800 or not args.api_root.is_dir():
        parser.error("--seconds must be 1–1800 and --api-root must exist")
    report = run(args)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)
