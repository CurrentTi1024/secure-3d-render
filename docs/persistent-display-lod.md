# Static GLB private display LOD

This feature is a display acceleration, **not** an editable or exportable model
replacement. The original GLB and original URI/resource validation rules remain
authoritative. Native URDF/link geometry is not reduced. Existing request,
per-source, scene, texture, and worker safety budgets remain unchanged.

## Private interface

`POST /api/render/v1/lod-build` uses the existing internal API key and integrity
headers. The multipart request requires exactly one file, named `asset` (original
GLB), and `options` JSON:

```json
{"sourceSha256":"<sha256 of original GLB>"}
```

The response uses the existing `{code,message,data}` envelope. Successful data
contains:

| Field | Meaning |
|---|---|
| sourceSha256 | Original byte identity, not normalized working-byte identity |
| algorithmVersion | `workbench-static-lod-v1` |
| sourceFaces | Original referenced visible triangle count |
| sourceBoundsM | Original local canonical bounds, two xyz vectors in metres |
| sourceAnchorM | Original authored floor-centre origin in metres |
| sourceDimensionsMm | Original extent in millimetres, three values |
| sourceCornersM | Original transformed per-visual bounding-box corners in canonical local metres; preserves camera bounds after rotation and scale |
| status | `not_needed`, `unavailable`, or `ready` |
| lod | null except for ready; then `{faces,sha256,bytes,base64}` describing the private GLB |

A source of at most 100k triangles is not modified. Otherwise the worker tries
a 100k soft target, then 250k if the source itself is larger. Every candidate
is reduced independently from the same source, checked for topology, sampled
surface drift, bounds, texture/resource budgets, strict face reduction, and
round-trip decode. If no safe candidate exists, the worker returns
`unavailable` rather than imposing a new file rejection or substituting a
damaged model. Source structural/integrity errors still fail the request.
The source itself never changes. The candidate is bounded to 24 MiB within the
private JSON response budget. A timeout or transport error is not a successful
LOD; the Workbench can continue using the original.

## Scene inputs

For an interaction-only frame or preview, Workbench may send an already
verified LOD as the multipart file for an asset alias. It supplies the
`interactionProxy:true` option and a `displayLods` map keyed by file alias.
Each descriptor includes all source fields from the response plus
`proxyFaces` and `proxySha256`. It does not include `status`,
`lod` or base64 again. Workbench must verify the stored original-revision
binding and object digest before using the derivative. Preserve full corner
precision. Existing 256 KiB options and file aggregate bounds still apply;
fall back to L0 instead of rejecting a valid user model if metadata cannot fit
the private transport.

Render verifies descriptor shape, matching embedded reserved marker, object
SHA, decoded triangle/resource counts and original bounds. Aggregate scene
admission uses actual LOD resource counts and authoritative original triangle
counts. Original per-visual corners drive the camera/world bounds; the
canonical geometry is restored without recentering. A persisted LOD itself
is never passed into the dynamic decimator. When its fixed count and other
protected model floors cannot fit, code 422 with message
`Display LOD rebuild required` allows a bounded caller fallback to originals
and the existing dynamic reduction path. It is not an unlimited retry signal.
This preserves the existing original scene ceiling (3M), displayed triangle
ceiling (1M), and 24 scene-node limit.

Ordinary exact frame/pick/measure, resize, inspect, export, surface cutting, or
native URDF mesh decoding do not accept the reserved display-only model marker
even when a caller accidentally omits the associated descriptor. They must use
the authorized original asset. The internal authenticated Workbench caller
remains responsible for source-object authorization and revision integrity;
the embedded marker is a consistency/provenance check, not an independent
access credential.

## Verification

`tests/test_display_lod.py` exercises real private HTTP/ASGI requests,
unchanged source digest, candidate fallback from original, scene rotation and
nonuniform scale bounds, descriptor tampering, refusal to cascade a stored
proxy, capacity fallback, exact route denial, and colocated public Go2 URDF
with real VTK raster output. The tests use software rendering and public or
synthetic fixtures, not production Fab files.
