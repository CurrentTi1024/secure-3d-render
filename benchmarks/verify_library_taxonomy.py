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

SEARCH = "/api/library-admin/v1/search-taxonomy"
CREATE = "/api/library-admin/v1/create-taxonomy"
PUBLIC = "/api/library/v1/taxonomy"
AUTH = "X-Workshop-Library-Admin"
FIRST_REFERENCE = "https://www.fanuc.eu/eu-en/robot-finder"
SECOND_REFERENCE = "https://www.fanuctaiwan.com.tw/product-fa.php?t=2"


def result(response: httpx.Response, code: int = 0):
    assert response.status_code == (401 if code == 401 else 200), response.text
    value = response.json()
    assert value["code"] == code, value
    return value["data"]


def run() -> None:
    api_root = (ROOT.parent / "api").resolve()
    with (
        tempfile.TemporaryDirectory(prefix="workshop-acl-test-") as data_root,
        ExitStack() as stack,
    ):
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
            "/api/render/v1/health",
            lambda item: item.get("code") == 0 and item.get("data", {}).get("backend") == "llvmpipe",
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
            "/api/access/v1/get",
            lambda item: item.get("data", {}).get("role") == "editor",
            headers,
        )
        with httpx.Client(base_url=api, timeout=50, trust_env=False) as client:
            result(client.post(SEARCH, json={"kind": "vendor"}, headers={AUTH: "1"}), 401)
            assert not result(client.post("/api/access/v1/get", json={}, headers=headers)).get(
                "libraryAdmin"
            )
            assert result(client.post("/api/access/v1/get", json={}, headers=administrator))[
                "libraryAdmin"
            ]
            for unauthorized, status in ((headers, 403), (judge, 401)):
                result(
                    client.post(
                        CREATE,
                        json={"kind": "vendor", "name": "Reject me"},
                        headers=unauthorized,
                    ),
                    status,
                )
            vendor = result(
                client.post(
                    CREATE,
                    json={"kind": "vendor", "name": "Fab Tooling"},
                    headers=administrator,
                )
            )
            assert vendor["name"] == "Fab Tooling"
            assert (
                result(
                    client.post(
                        CREATE,
                        json={"kind": "vendor", "name": "ＦＡＢ tooling"},
                        headers=administrator,
                    )
                )["id"]
                == vendor["id"]
            )
            category = result(
                client.post(
                    CREATE, json={"kind": "category", "name": "量測治具"}, headers=administrator
                )
            )
            assert (
                vendor
                in result(
                    client.post(
                        SEARCH,
                        json={"kind": "vendor", "query": "ｔｏｏｌ"},
                        headers=administrator,
                    )
                )["items"]
            )
            assert (
                vendor
                not in result(
                    client.post(SEARCH, json={"kind": "vendor", "query": "tool"}, headers=other)
                )["items"]
            )
            assert (
                category in result(client.post(PUBLIC, json={}, headers=headers))["categories"]
            )
            assert (
                category
                not in result(client.post(PUBLIC, json={}, headers=other))["categories"]
            )
            query = {"scope": "library", "category": category["id"], "vendor": [vendor["id"]]}
            catalog = result(client.post("/api/assets/v1/list", json=query, headers=headers))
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
                "referenceUrl": FIRST_REFERENCE,
            }
            files = {"file": ("原始機械臂.zip", blob, "application/zip")}
            upload = "/api/library-admin/v1/upload"
            result(client.post(upload, data=form, files=files, headers=headers), 403)
            first = result(client.post(upload, data=form, files=files, headers=administrator))
            repeat = result(client.post(upload, data=form, files=files, headers=administrator))
            assert first == repeat and first["revision"] == catalog["revision"] + 1
            changed_form = {**form, "name": "不能覆蓋已有收據"}
            result(
                client.post(upload, data=changed_form, files=files, headers=administrator), 409
            )
            catalog = result(client.post("/api/assets/v1/list", json=query, headers=headers))
            assert catalog["total"] == 1
            actual = catalog["items"][0]
            assert actual["id"] == first["id"]
            assert actual["category"] == category["id"] and actual["vendor"] == vendor["id"]
            assert actual["referenceUrl"] == FIRST_REFERENCE
            assert catalog["vendorFacets"] == [vendor]
            other_category = result(
                client.post(
                    "/api/assets/v1/list",
                    json={"scope": "library", "category": "arm"},
                    headers=headers,
                )
            )
            assert other_category["vendorFacets"] == [] and vendor in other_category["vendors"]
            reference = "/api/library-admin/v1/set-reference"
            patch = {
                "id": actual["id"],
                "referenceUrl": SECOND_REFERENCE,
                "expectedRevision": catalog["revision"],
            }
            result(client.post(reference, json=patch, headers=headers), 403)
            result(client.post(reference, json=patch, headers=other), 404)
            updated = result(client.post(reference, json=patch, headers=administrator))
            assert updated["revision"] == catalog["revision"] + 1
            after = result(
                client.post("/api/assets/v1/get", json={"id": actual["id"]}, headers=headers)
            )
            assert (
                after["referenceUrl"] == SECOND_REFERENCE
                and after["version"] == actual["version"]
            )
            result(client.post(reference, json=patch, headers=administrator), 409)

            prefix = (
                f"robotic_workshop/robot_library/{vendor['id']}/{category['id']}/{first['id']}/"
            )
            assert prefix.isascii()
            bucket = env["MINIO_BUCKET"]
            minio = Minio(
                env["MINIO_ENDPOINT"],
                access_key=env["MINIO_ACCESS_KEY"],
                secret_key=env["MINIO_SECRET_KEY"],
                secure=True,
                http_client=PoolManager(
                    cert_reqs="CERT_REQUIRED", ca_certs=env["MINIO_CA_BUNDLE"]
                ),
            )
            saved = {
                obj.object_name
                for obj in minio.list_objects(bucket, prefix=prefix, recursive=True)
            }
            assert {prefix + "source.zip", prefix + "model.glb"}.issubset(saved), saved
            assert all(name.isascii() for name in saved), saved
            original = minio.get_object(bucket, prefix + "source.zip")
            try:
                assert original.read() == blob
            finally:
                original.close()
                original.release_conn()
            for view in ("front", "back", "left", "right", "top", "bottom"):
                frame = client.post(
                    "/api/assets/v1/preview",
                    json={"id": actual["id"], "view": view},
                    headers=headers,
                )
                assert frame.status_code == 200 and frame.content.startswith(
                    b"\x89PNG\r\n\x1a\n"
                )
            result(
                client.post("/api/assets/v1/get", json={"id": actual["id"]}, headers=other), 404
            )
            result(
                client.post(
                    reference,
                    headers=administrator,
                    json={
                        "id": actual["id"],
                        "referenceUrl": None,
                        "expectedRevision": updated["revision"],
                    },
                )
            )
            cleared = result(
                client.post("/api/assets/v1/get", json={"id": actual["id"]}, headers=headers)
            )
            assert "referenceUrl" not in cleared and cleared["version"] == actual["version"]

    print(
        "PASS: admin scope, vendor facets, reference lifecycle, actual ZIP upload, ASCII MinIO and six PNGs"
    )


if __name__ == "__main__":
    run()
