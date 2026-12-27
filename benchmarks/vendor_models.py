"""Exercise local, explicitly supplied public URDF fixtures in an isolated project."""

import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from defusedxml.ElementTree import fromstring

from benchmarks.check_editor import API, ROOT, start
from workshop_render.geometry.urdf import bundle, poses


def gripper(source):
    xml, _, files = bundle(source)
    robot = fromstring(xml, forbid_dtd=True)
    links = {"xarm_gripper_base_link"}
    joints = []
    for joint in robot.findall("joint"):
        if joint.find("parent").get("link") in links:
            links.add(joint.find("child").get("link"))
            joints.append(joint)
    tool = ET.Element("robot", name="test_gripper")
    tool.extend(robot.findall("material"))
    tool.extend(link for link in robot.findall("link") if link.get("name") in links)
    tool.extend(joints)
    assert len(joints) == 6
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as out:
        out.writestr("tool.urdf", ET.tostring(tool))
        for path, data in files.items():
            if "/xarm_gripper/" in path:
                out.writestr(path, data)
    return buf.getvalue()


def fixture_agent(tool):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, data):
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path != "/generate" or not body.get("prompt"):
                self.send_error(400)
                return
            self.reply(b'{"jobId":"fixture"}')

        def do_GET(self):
            if self.path == "/jobs/fixture":
                self.reply(b'{"status":"succeeded"}')
            elif self.path == "/jobs/fixture/model":
                self.reply(tool)
            else:
                self.send_error(404)

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def verify_limits(folder):
    checked = 0
    for file in sorted(folder.glob("*.zip")):
        xml, _, _ = bundle(file.read_bytes())
        robot = fromstring(xml, forbid_dtd=True)
        _, _, controls = poses(robot)
        independent = {
            j.attrib["name"]: j
            for j in robot.findall("joint")
            if j.get("type") != "fixed" and j.find("mimic") is None
        }
        assert set(independent) == {c["name"] for c in controls}
        for c in controls:
            name = c["name"]
            joint = independent[name]
            if joint.get("type") == "continuous":
                continue
            limit = joint.find("limit")
            assert c["lower"] == float(limit.get("lower")) and c["upper"] == float(
                limit.get("upper")
            )
            for bound, step in (("lower", -1e-5), ("upper", 1e-5)):
                poses(robot, {name: c[bound]})
                try:
                    poses(robot, {name: c[bound] + step})
                except ValueError:
                    continue
                raise AssertionError(f"{name} accepted value past {bound}")
            checked += 1
    print("Verified independent ranges and endpoints", checked, flush=True)


def main():
    folder = Path(sys.argv[1]).resolve(strict=True)
    verify_limits(folder)
    scratch = ROOT / ".local"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temp, ExitStack() as stack:
        server = fixture_agent(gripper((folder / "xarm6_with_gripper.zip").read_bytes()))
        stack.callback(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        env = dict(
            os.environ,
            LOCAL_DEMO="1",
            RENDER_DEVICE="cpu",
            DATA_ROOT=temp,
            WORKSHOP_INTERNAL_API_KEY=secrets.token_hex(32),
            AI_TOKEN=secrets.token_hex(32),
            AI_URL=f"http://127.0.0.1:{server.server_port}",
            MODEL_FIXTURES=str(folder),
        )
        for name in ("DATABASE_URL", "MINIO_ENDPOINT"):
            env.pop(name, None)
        port = start(stack, env, ROOT, "workshop_render.main:app", "/health")
        env["RENDER_URL"] = f"http://127.0.0.1:{port}"
        # Seed private library through the same verified storage and worker adapters.
        subprocess.run([sys.executable, "-c", SEED], env=env, cwd=API / "src", check=True)
        env["WORKSHOP_API_PORT"] = str(
            start(
                stack,
                env,
                API,
                "workshop_api.main:app",
                "/api/legacy/v1/state",
                expected_assets=2,
            )
        )
        for name in ("WORKSHOP_INTERNAL_API_KEY", "AI_TOKEN"):
            env.pop(name)
        subprocess.run(
            ["node", "tests/e2e/vendor.test.mjs"],
            cwd=ROOT.with_name("secure-3d-render-frontend"),
            env=env,
            check=True,
        )


SEED = """
import os
from pathlib import Path
from workshop_api import main as api
with api.project("2027/demo/local",0) as s:
    api.asset("2027/demo/local",s,"Station",api.worker("demo",name="chamber"),"sample",True)
    api.asset("2027/demo/local",s,"Library OMY", (Path(os.environ["MODEL_FIXTURES"])/"omy_3m.zip").read_bytes(),"library",True)
"""


if __name__ == "__main__":
    main()
