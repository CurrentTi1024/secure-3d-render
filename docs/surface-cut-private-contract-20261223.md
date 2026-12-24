# GLB surface cut private Render seam (historical 2026-12-23 study)

Current V2.5 implementation and measured limits supersede this historical study: [glb-surface-edit-v25.md](glb-surface-edit-v25.md).

**Disabled by default; not production-enabled.** The sole supported edit is static rectangular surface removal (open window, no solid cap); optional Manifold3D solid Boolean remains research-only, no route/dependency. The private service follows existing canonical `/api/v1/render/{action}` bearer contract. Browser-facing API remains pending and must not expose this service/worker token or return any model bytes.

## Contract

Enable only on Linux with `GLB_SURFACE_EDIT=1`, private authenticated network, 1 CPU / 2GiB baseline reviewed. When off or unsupported platform, authenticated requests get 404. Bearer auth checked before body, existing worker slot before parsing; only one file and one JSON options field. Request is multipart/form-data with exactly `file` GLB and `options`. Content-Length and streamed body checked; max size 32MiB + 32KiB overhead. Strict JSON/duplicate keys, no URL/path/file reference or arbitrary execution options.

### POST /api/v1/render/surface-cut-preview

Options:
```json
{"algorithm":"surface-window-v1","sourceSha256":"<64 lowercase hex>",
 "cutterMinM":[-0.3,0.3,-0.4],"cutterMaxM":[0.3,1.0,0.4],"view":"front"}
```

AABB in **authored GLB model coordinates, metres, Y up**, not world canvas or reanchored render axes. Caller must invert actual instance pose/scale plus Render anchor before converting UI drag into authored cutter coordinates. Each coordinate ±20m; dimensions ≥0.1mm. Six orthographic views plus review-only ISO; see follow-up. API must bind the view/camera and selected asset revision to the UI overlay; model-space preview uses original camera with derived anchor compensated. No arbitrary screen ray-to-AABB yet.

JSON `code/message/data`, HTTP 200 for business validation errors, 401 auth, 404 gate, 413 body, 408 body timeout, 503 admission/child resource error. Successful data has strictly limited fields: `algorithm, sourceSha256, derivedSha256, cutterMinM, cutterMaxM, sourceFaces, resultFaces, anchorCompensationM, view, previewPng, sourcePreviewPng` (mandatory paired base64 1000×700 PNG only). The digest and recipe constitute an internal **deterministic derivative reference**, not storage URI, capability or bearer token. The source is immutable.

### POST /api/v1/render/surface-cut-derive

Same source file. Same algorithm/sourceSha256/cutterMinM/cutterMaxM, replacing view with `expectedDerivedSha256` from server-side approved preview. Worker recomputes and confirms exact SHA; mismatched source or derived digest refused. Return private GLB binary (existing internal binary pattern) with X-GLB-SHA256 and X-GLB-Source-SHA256; no-store. **Never forward binary or an object download URL to browser.** API may use another Render replica; deterministic output version bound by algorithm/digest.

## API/FE integration contract (not yet implemented)

```mermaid
sequenceDiagram
 participant F as Browser
 participant A as API (team auth)
 participant R as Private Render
 participant S as MinIO / PG
 F->>A: preview intent + asset/revision + cutter
 A->>S: authorize workspace/member; read exact immutable revision
 A->>R: private preview (source bytes + SHA + cutter)
 R-->>A: PNG + deterministic derivative reference
 A-->>F: protected PNG + opaque preview ID (short TTL)
 F->>A: apply preview ID and expected revision
 A->>S: reauthorize; check source revision and content hash
 A->>R: private derive (same source + recipe + expected SHA)
 R-->>A: private derivative binary
 A->>S: validate hash, stage bounded object, atomic revision CAS / overwrite
 A-->>F: update metadata / preview (never GLB)
```

API owns authoritative workspace/team authorization on each preview/apply, can only use current owned editable GLB (not URDF, protected Robot Library or other team's content), never accepts arbitrary model bytes/URL/job token as authorization. On preview, persist server-owned opaque intent keyed by actor/workspace/asset/revision/source hash/recipe/derived digest (short TTL, e.g. five minutes, one active draft per asset) and expose paired PNGs through authenticated endpoint. On apply revalidate membership/rights, source revision and hash, use server-stored recipe, compare returned hash/length and internal response type. Stage privately, use existing revision fence/MinIO overwrite transaction and cleanup on conflict/failure; never partially overwrite source. Old preview expires; cancellation only drops intent. No version history requirement. Double-click/idempotency, concurrent edits and lost source rev must be explicitly handled. Undo before save discards draft; after save no implicit permanent revision history. FE draws selection in orthographic local view with clear `移除表面`, cancel/apply; open boundary warning, no `實體挖空` action. Maintain selection/pose from anchor compensation transformed by instance scale/rotation. No geometry downloads.

## Isolation and budgets

Child executes one-shot geometry and source/derived VTK preview (or derive-only) using existing worker admission, not from public browser. Feature is disabled on non-Linux because hard native resource limits required. No durable Render cache/reference; securely created private temporary directory deleted on success, reject, timeout and child failure, no path from request. Child environment allow-list (no bearer/service secrets or network proxy), cwd/home/tmp confined to directory; native library threads fixed to 1. Linux RLIMIT_AS 1.5GiB address space, CPU soft16/hard17 sec, per-file 40MiB, no core; parent wall hard timeout25s kills/waits child. Existing request body timeout30s; caller deadline must account for both; client cancellation never releases admission while child remains active (slot future done callback). Existing one-slot pinned executor serializes native jobs and preview semaphore. Container network confinement is deployment responsibility; tests use --network none, no arbitrary URL input. A process/cgroup hard OOM can still affect pod under adversarial patterns; not isolated production cluster validation.

Strict service source face cap 10k; output max100k and 32MiB; texture pixel cap4M (source preflight), no arbitrary approximation of destructive edits. Prior 1M synthetic research is not this service's verified envelope. Existing static clip preserves supported UV/color/normal images and rejects unsupported attributes or ambiguous geometry. Solid route absent. Source bytes remain unchanged; no persistence in Render.

## Actual verification

Full existing Windows repository suite with isolated optional study Manifold dependency: **187 passed in 7.17s**. Private seam targeted suite: 90 passed in 2.52s. The new tests include invalid metadata, source digest rejection before child start, mocked timeout and temp cleanup with no secret inheritance, derive mismatch cleanup, admission held after cancellation, HTTP auth/gate/duplicate file/unsupported solid route.

Real Uvicorn loopback HTTP in existing 1CPU/2GiB network-disabled read-only Docker, source local simulated machine (not actual fab). Disabled gate 404; wrong bearer 401. Enabled: malformed extra file, bad cutter/model hash, non-intersecting cut, expected derivative mismatch rejected (422); solid route 404. Successful 312→342 triangles; source SHA unchanged; preview PNG 14,315 bytes, exact derivative SHA and 29,444 bytes (not exported); preview 0.971s, derive 0.319s. Peak cgroup 297,828,352 bytes (~284MiB), no OOM. Actual source/result camera and visually inspected PNG shows rectangular removed surface; not solid volume. Captured JSON `surface-cut-private-http-results-20261223.json` and ignored `.local/glb-http-study/http-preview.png`; reproduce using `benchmarks/surface_cut_http_study.py` and the existing fixture in read-only mount.

Remaining: source revision/storage/API/FE integration, real corpus broader than 10k and stress/timeout/kill injection under deployed constraints, company SSO/team policy, feature enablement/security review. No main merge.

## Source capability (follow-up)

`POST /api/v1/render/surface-cut-capability` with same private authentication, resource/feature gates, exactly one multipart `file` and `options={"algorithm":"surface-window-v1","sourceSha256":"<64 lowercase hex>"}`. Success envelope data exactly `{algorithm,sourceSha256,sourceFaces,boundsMinM,boundsMaxM}`. No geometry, PNG, derivative, path, URL or internal token returned.

Capability checks source SHA, existing GLB size/face/texture caps, scene hierarchy and supported primitives/material/vertex attributes, referenced transformed vertex coordinates within ±20m, positive triangle area, minimum source extent and exact authored bounds agreement with actual source loader to absolute 1e-7 m (0.1µm), no relative tolerance. Same source preflight is run again for both preview and derive. This is an eligibility check on source, not guarantee that every cutter succeeds. Bounds are computed from actual referenced vertices transformed into authored GLB coordinates before Render reanchor. Sources with suspicious bounds disagreement, e.g. unused distant vertices, are conservatively rejected. Source shader capabilities remain those of existing Renderer.

FE/API must retain full-precision numeric metres, format mm only for displayed values. Through-cut depth must extend **outside** both authored extrema: e.g. pad max(0.001m, axis span×0.01), clamp within ±20m and do not claim through if unable to extend an end. Exact boundary equality is touching, not removal of coincident face. A regression verifies equality refuses a two-plane through cut and ±1mm padding correctly removes 2m²; ensure selected dimensions ≥0.0001m and reject invalid/no-op/full-removal. Never round cutter/digest recipe between private preview and derive.

Actual offline Linux Uvicorn, 1 CPU/2GiB with gate enabled and disabled: capability 0.268s, bad bearer 401, disabled 404, invalid source hash and invalid GLB 422; source 312 triangles, exact bounds min [-0.5550000071525574,0,-0.3700000047683716] max [0.5550000071525574,1.3799999952316284,0.3799999952316284]. Existing successful preview 0.972s / derive 0.320s, same SHA and PNG, cgroup peak 320,528,384 bytes (305.7MiB), no OOM; raw report updated. Full regression **194 passed in 7.19s** including capability exact shared/transformed authored bounds, unsupported tangent, zero-area and out-of-range faces, unused vertex bounds mismatch, metadata-only cleanup, padded through depth.

## Review-only ISO and mandatory same-camera original/result PNG pair

Preview accepts `iso` only as review camera, in addition to the six orthographic views. Cutter still authored AABB in metres and independent of view; no ISO selection mapping, no derive view field. Compute remains same 1.5GiB/CPU16s/25s wall limits.

Both `sourcePreviewPng` and `previewPng` are **mandatory** base64 PNGs of the exact same original camera. Source image already rendered to obtain camera, reuses it without extra VTK render. Each decoded limit 3MiB; combined decoded bytes 3.5MiB; HTTP JSON max5MiB. Parent validates PNG signature, format, exact dimensions 1000×700 and Pillow.verify. Missing/invalid pair refuses result; oversized pair explicit 422. No source mesh/binary/or URL returned. API/FE must use same mandatory fields, toggle the actual source/result without fake fallback.

Camera mapping (Y up, parallel projection):

| Orthographic camera | Screen right | Screen up | Depth axis |
|---|---|---|---|
| front +Z | +X | +Y | Z |
| back -Z | -X | +Y | Z |
| right +X | -Z | +Y | X |
| left -X | +Z | +Y | X |
| top +Y | +X | -Z | Y |
| bottom -Y | -X | -Z | Y |

ISO diagonal (1,0.7,1.4) is review only. Actual Docker HTTP test uses closed uniform box, cut rectangle [-0.18,-0.2,0.45]→[0.18,0.2,0.55] removing positive-Z front surface only, not through-hole or cap. Front before/after PNG exactly same SHA, **0 changed pixels** (back wall occludes difference). ISO same source camera **14,172 changed pixels**, making the shallow window visible; front/ISO identical derived SHA. Independent direct source render PNG SHA matched the returned originals exactly. Actual local demo machine pair also passed, source 14,434 / result 14,315 byte PNGs; preview1.173s, derive0.420s, CPU1/2GiB peak362,618,880 bytes no OOM. Raw JSON has both per-view before/after hashes, images ignored in .local/glb-http-study/shallow-{front,iso}-{before,after}.png. Full local regression **200 passed in 7.87s**, including mandatory pair, wrong signature/dimensions/missing and combined cap rejection, ISO derive exclusion.

**Production isolation boundary:** same-UID native subprocess + environment allowlist + resource limits do not establish a strong OS security boundary (same UID may inspect other process state, inherited namespace/filesystem/network capabilities). Keep feature gate off in production until dedicated isolated worker/container/user, no secrets mounted, read-only filesystem, least capabilities, network denial, seccomp/AppArmor or equivalent policy and target corpus/resource/E2E validation. No product main merge.
