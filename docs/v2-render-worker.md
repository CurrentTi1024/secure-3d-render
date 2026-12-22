# V2 render worker: contract and verification

The render worker is private. Public consumers call the authenticated API; they do not receive a renderer token, upload path, GLB/URDF, or raw previews with internal metadata. Private inspect/resize/export calls remain service-to-service; the opt-in inspect interaction proxy contains simplified geometry and does not belong on the restricted browser path.

- Worker business endpoints use `POST /api/v1/render/{action}`. JSON results are `{code,message,data}` over HTTP 200 (success code 0; errors have null data). GLB success (demo, resize, export, URDF convert) is raw `model/gltf-binary`. Transport auth/routing failures return HTTP 401/404/405 with the envelope; the total request body admission returns HTTP 413, and worker overload or unavailability returns HTTP 503 with Retry-After. Readiness uses `GET /health` with the standard envelope and `data: {"ready":true,"backend":"..."}`; the worker must stay private; this operational GET is the only exception to POST business routes. Demo requires LOCAL_DEMO=1. Deploy matching API and worker together; the old internal path is not an alias.
- `POST /api/v1/render/preview-six`: multipart `options` JSON and uploads named by asset alias. Each node has its own `id`, `asset` alias, XYZ `position` in mm and XYZ Euler `rotation` in degrees; optionally `scale`, `joints`, and a paired `parentId`/`linkId`. List articulated aliases under `rigs`. The successful envelope contains `data: {"views":{...}}`: front, back, left, right, top, bottom as base64-encoded 512×360 PNG with transparent background. The six orthographic views use the same scene framing. The editor frame remains 1000×700; camera, picking and measurement are separate from the preview contract.
- Distinct instances may reference one GLB without copying repeated geometry. An attached child follows the specified parent link as joints move. No physics, collision clearance or robot control is implied.
- Limit the internal request to 68 MiB, each upload to 32 MiB, 24 file parts and 24 scene instances, and combined renderable scene complexity to 1.5 million triangle instances. The request is admitted before parsing; `WORKER_MAX_INFLIGHT` defaults to 3 accepted requests per process (1–16). At most one six-view request is admitted at a time per process. Excess demand returns HTTP 503 with `code: 503` and `Retry-After: 1`; a canceled HTTP request cannot leave the native thread running without holding its reservation. Retry idempotent renders with capped exponential backoff and jitter. Scale out with independently provisioned processes/pods and use a short upstream timeout.
- Each worker pins native parse/render execution and OpenGL warmup/finalization to its own compute thread. This keeps the HTTP event loop available, although high request-arrival bursts and Python/native contention can still increase health latency. `RENDER_DEVICE=cpu` requires VTK OSMesa backed by llvmpipe.

## Verification

Run `python -m pytest -q` and `python benchmarks/v2_render_pressure.py --burst 75` with project dependencies, `src` on the Python import path and OSMesa installed. The pressure script starts its own loopback VTK worker and generates synthetic fixtures. It makes no external requests.

Windows CPU sample: 21/21 frames at 3 requests/s, p95 83.7 ms; in a 75-request burst 8 succeeded (successful p95 699.2 ms) and 67 received 503; all 10 concurrent health probes passed (p95 394.1 ms), all eight sequential six-image sets passed (p95 108.3 ms), and rendering recovered afterward. Latencies are observed client wall time, not sustained throughput or guarantees. This is **not** 75-team capacity, GPU validation, a mixed-provider staging test, or a soak test. Size the deployment using representative models, live API/persistence and actual team activity before opening access.

## Second-pass requirement trace

| Product behavior | Evidence | Boundary |
| --- | --- | --- |
| Import GLB and URDF/ZIP with local mesh dependencies | `test_render.py`, `test_urdf.py`, `test_v2_native_acceptance.py` verify textured GLB, static STL/OBJ/PLY/DAE, and zipped `package://` resolution. Native HTTP cases reject ambiguous or missing meshes, multiple URDF roots, truncated ZIP and malformed multipart. | Accepts expanded URDF and supported static triangle surfaces, not Xacro, arbitrary ROS packages, external dependencies, glTF animation/extension formats, or pure line/point assets. |
| Calibrate dimensions and rotate/move the selected model | `test_resize_under_rotation` proves target XYZ extents, repeated calibration and grounded Y pivot. Assembly tests verify instance transforms after scaling. | The API enforces which asset sources are editable; renderer receives approved transforms. Browser interaction is verified separately. |
| Select, inspect axial views and measure | `test_occlusion`, `test_camera_is_reproducible`, `test_preview_set_is_image_only` and native acceptance cover frontmost hit, deterministic camera replay, six distinct asymmetric rasters, 142.857 mm measurement, identical/reversed points and misses. | Identical views can be correct for symmetric geometry. A public preview has no editable geometry or camera metadata; editor, picker and measurement are separate calls. |
| Articulated robots and tools, multiple robots in one scene | Native eight-axis arm and second instance, attachment to axis-eight end link, changed native raster on joint adjustment and rejection outside limits. Existing tests cover prismatic mimic grippers and dependent joint limits. | No inverse kinematics, collision or motion-control claim; fixed, revolute, continuous and prismatic URDF joints are supported. |
| Asset reuse and overload | Existing scheduler tests, native pressure script and per-request model reuse tests. Equal asset/scale/joint poses share local geometry, while placements and the per-instance triangle budget remain independent. | No persistent scene, hardware capacity or 75-team claim. Browser/network, provider systems and deployment ramp/soak must be tested separately. |

### R01–R04 review verdicts

- **R01 PASS, tested scope:** parser/format and private multipart validation, including package URI dependencies and malformed packages. Some vendor content intentionally falls outside the static mesh/expanded URDF contract; this is not a census of vendor assets.
- **R02 PASS, tested scope:** native selection, known-distance picking, fixed and replayed cameras, validated viewport input, six distinct images for asymmetric objects, and a strict image-only preview payload.
- **R03 PASS, tested scope:** native mixed GLB/URDF scene includes two eight-axis arm instances, an attached independently articulated mimic gripper, and a static GLB pedestal. Changing the eighth angle and opening the jaws each changes the isometric raster. Parent cycles, missing links and out-of-range values fail.
- **R04 PASS, bounded synthetic probe; sustained capacity NOT VERIFIED:** 21/21 at 3 RPS (85.5 ms p95); 8 successes / 67 expected 503s in the 75-request burst (652.8 ms successful p95); all 10 health requests passed (316.9 ms p95), all eight six-image sets passed (93.5 ms p95), and the post-burst frame passed. The Windows worker showed 247.4 MiB RSS at ready and 270.8 MiB at completion (lifetime peak 278.4 MiB). This is one short localhost run against five simple instances, not a memory upper bound, long-duration leak check or a deployment sizing result.

Worker failure contract: invalid input or unsupported format returns 422; a well-formed ray that misses returns 422 `No surface`. Unexpected runtime/renderer exceptions return a sanitized 503 with `Retry-After: 1` and are logged internally. Controlled failure injection verifies retryability and recovery; it does not simulate a hard process crash or prove detection of every native driver fault.

### Kubernetes readiness

An internal GET readiness probe is supported; it succeeds only after VTK warm-up. This example retains an exec probe with explicit envelope validation. The following example assumes the container's worker listens on loopback port 8000 and the Python executable is on PATH:

```yaml
readinessProbe:
  exec:
    command:
      - python
      - -c
      - |
        import json
        from urllib.request import Request, urlopen
        request = Request("http://127.0.0.1:8000/health", method="GET")
        with urlopen(request, timeout=1.5) as response:
            envelope = json.load(response)
        raise SystemExit(0 if envelope["code"] == 0 and envelope["data"]["ready"] is True else 1)
  timeoutSeconds: 2
  periodSeconds: 5
```
