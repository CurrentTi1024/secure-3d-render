"""Disposable Docker PostgreSQL + MinIO Robot Library taxonomy acceptance."""

from __future__ import annotations

import io
import os
import secrets
import tempfile
import zipfile
from contextlib import ExitStack
from pathlib import Path

import httpx
from minio import Minio
from urllib3 import PoolManager

from .storage_docker import production_storage
from .verify_workshop_v2 import RIG, ROOT, start_service

ADMIN = "/api/library-admin/taxonomy"
PUBLIC = "/api/library/taxonomy"
AUTH = "X-Workshop-Library-Admin"


def result(response: httpx.Response, code: int = 0):
    assert response.status_code == (401 if code == 401 else 200), response.text
    value = response.json()
    assert value["code"] == code, value
    return value["data"]


def run() -> None:
    api_root = (ROOT.parent / "api").resolve()
    with tempfile.TemporaryDirectory(prefix="workshop-acl-test-") as data_root, ExitStack() as stack:
        directory = Path(data_root)
        storage, _ = stack.enter_context(production_storage(directory))
        token = secrets.token_hex(32)
        env = {
            **os.environ,
            **storage,
            "GATEWAY_TOKEN": token,
            "DATA_ROOT": data_root,
            "RENDER_DEVICE": "cpu",
            "WORKER_TOKEN": secrets.token_hex(32),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join(
                [str(ROOT / "src"), str(api_root / "src"), os.getenv("PYTHONPATH", "")]
            ),
        }
        env.pop("LOCAL_DEMO", None)
        env["RENDER_URL"] = start_service(
            stack,
            env,
            ROOT,
            "workshop_render.main:app",
            "/health",
            lambda item: item.get("backend") == "llvmpipe",
        )
        team = "2027/taxonomy/acceptance"
        headers = {
            "X-Gateway-Token": token,
            "X-Workshop-Project": team,
            "X-Workshop-Role": "editor",
            "X-Workshop": "1",
        }
        administrator = {**headers, AUTH: "1"}
        other = {**administrator, "X-Workshop-Project": "2027/other/acceptance"}
        judge = {**administrator, "X-Workshop-Role": "judge"}
        api = start_service(
            stack,
            env,
            api_root,
            "workshop_api.main:app",
            "/api/access",
            lambda item: item.get("data", {}).get("role") == "editor",
            headers,
        )
        with httpx.Client(base_url=api, timeout=50, trust_env=False) as client:
            result(client.get(ADMIN, params={"kind": "vendor"}, headers={AUTH: "1"}), 401)
            assert not result(client.get("/api/access", headers=headers)).get("libraryAdmin")
            assert result(client.get("/api/access", headers=administrator))["libraryAdmin"]
            for unauthorized, status in ((headers, 403), (judge, 401)):
                result(
                    client.post(ADMIN, json={"kind": "vendor", "name": "Reject me"}, headers=unauthorized),
                    status,
                )
            vendor = result(
                client.post(ADMIN, json={"kind": "vendor", "name": "Fab Tooling"}, headers=administrator)
            )
            assert vendor["name"] == "Fab Tooling"
            assert result(
                client.post(ADMIN, json={"kind": "vendor", "name": "ＦＡＢ tooling"}, headers=administrator)
            )["id"] == vendor["id"]
            category = result(
                client.post(ADMIN, json={"kind": "category", "name": "量測治具"}, headers=administrator)
            )
            assert vendor in result(
                client.get(ADMIN, params={"kind": "vendor", "query": "ｔｏｏｌ"}, headers=administrator)
            )["items"]
            assert vendor not in result(
                client.get(ADMIN, params={"kind": "vendor", "query": "tool"}, headers=other)
            )["items"]
            assert category in result(client.get(PUBLIC, headers=headers))["categories"]
            assert category not in result(client.get(PUBLIC, headers=other))["categories"]
            query = {"scope": "library", "category": category["id"], "vendor": vendor["id"]}
            catalog = result(client.get("/api/catalog", params=query, headers=headers))
            assert catalog["total"] == 0 and category in catalog["categories"]

            # An original ZIP is intentionally used to verify both private objects.
            # The client's Chinese filename and labels must never form a key component.
            model = io.BytesIO()
            with zipfile.ZipFile(model, "w", zipfile.ZIP_DEFLATED) as package:
                package.writestr("toy.urdf", RIG)
            blob = model.getvalue()
            form = {
                "name": "測試治具",
                "vendorId": vendor["id"],
                "category": category["id"],
                "revision": str(catalog["revision"]),
                "requestId": secrets.token_hex(16),
            }
            files = {"file": ("原始機械臂.zip", blob, "application/zip")}
            upload = "/api/library-admin/assets"
            result(client.post(upload, data=form, files=files, headers=headers), 403)
            first = result(client.post(upload, data=form, files=files, headers=administrator))
            repeat = result(client.post(upload, data=form, files=files, headers=administrator))
            assert first == repeat and first["revision"] == catalog["revision"] + 1
            changed_form = {**form, "name": "不能覆蓋已有收據"}
            result(client.post(upload, data=changed_form, files=files, headers=administrator), 409)
            catalog = result(client.get("/api/catalog", params=query, headers=headers))
            assert catalog["total"] == 1
            actual = catalog["items"][0]
            assert actual["id"] == first["id"]
            assert actual["category"] == category["id"] and actual["vendor"] == vendor["id"]

            prefix = f"robotic_workshop/robot_library/{vendor['id']}/{category['id']}/{first['id']}/"
            assert prefix.isascii()
            bucket = env["MINIO_BUCKET"]
            minio = Minio(
                env["MINIO_ENDPOINT"],
                access_key=env["MINIO_ACCESS_KEY"],
                secret_key=env["MINIO_SECRET_KEY"],
                secure=True,
                http_client=PoolManager(cert_reqs="CERT_REQUIRED", ca_certs=env["MINIO_CA_BUNDLE"]),
            )
            saved = {obj.object_name for obj in minio.list_objects(bucket, prefix=prefix, recursive=True)}
            assert {prefix + "source.zip", prefix + "model.glb"}.issubset(saved), saved
            assert all(name.isascii() for name in saved), saved
            original = minio.get_object(bucket, prefix + "source.zip")
            try:
                assert original.read() == blob
            finally:
                original.close()
                original.release_conn()
            frame = client.get(f"/api/preview/{actual['id']}/front", headers=headers)
            assert frame.status_code == 200 and frame.content.startswith(b"\x89PNG\r\n\x1a\n")
            result(client.get(f"/api/catalog/{actual['id']}", headers=other), 404)

    print("PASS: admin permission, duplicate, isolation, actual ZIP upload, ASCII MinIO and private PNG")


if __name__ == "__main__":
    run()
