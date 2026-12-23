# Independent GLB dense 100k candidate (not production)

Base: Render study 441677b. Default feature remains disabled; standard enabled
profile remains 10,000 source triangles and 100,000 output triangles. Explicit
server-only `GLB_SURFACE_EDIT_PROFILE=dense-100k` (with `GLB_SURFACE_EDIT=1`) is
a candidate for static surface removal, with 100,000 source, 150,000 output and
4,000 crossing triangles. Unknown profile disables routes; requests cannot
select or raise the limits. The existing API/FE integration is 10k only and
must remain unchanged until synchronized cross-repo acceptance. All replicas
must share the same profile. No solid Boolean or browser GLB access.

Defense-in-depth: strict semantic integer glTF references and declared buffer
ranges, parent verifies output files with pinned directory descriptor and no
symlink/hardlink/FIFO, bounded minimal RGB/RGBA PNG framing/CRC/scanlines with
no ancillary metadata, extra compressed streams or trailing bytes. Same-UID
native child can still potentially access parent resources; these checks are
not a sandbox. Before PROD, require separate isolated UID/container with
no mounted service credentials, read-only root, bounded scratch, network
deny, seccomp and deployment-specific load/failure testing. Keep disabled.

Cloud preparation used synthetic fixtures only. Exact prior cloud working
tree was lost on environment reset before commit. The prior run of similar
source reported 55 targeted tests passing; that is not evidence of this
reconstruction. Reconstructed locally in a dedicated Windows worktree; exact
commit and tests will be recorded separately when they complete. No claim
of 100k capacity or production readiness at this stage.

## Actual local acceptance (2026-12-23)

The recovered independent source f15bc0b and benchmark e6da1ec were tested
after the Windows desktop returned. Pinned Python 3.12 / Trimesh 5.2.6 /
VTK 9.7.3 targeted tests: 54 passed, 1 Linux-only symlink/hardlink/FIFO
test skipped on Windows (initial exact run; further final run below).

Actual Uvicorn Linux HTTP, single local Docker 1 CPU + 2 GiB, no external
network, software VTK OSMesa llvmpipe. Both 99,856-face indexed textured
synthetic models passed capability, paired same-camera ISO preview and
deterministic private derive. Source SHA, exact derivative SHA, authored
texture bytes and material bindings verified; both valid PNGs passed the
strict parent reader. Standard 10k profile rejected both inputs,
unknown profile disabled endpoint, bad bearer and expected digest rejected.
No derived bytes released to browsers; this was a private service-only test.

| Synthetic model | Source faces | Result faces | Capability | Paired preview | Derive | Changed pixels |
|---|---:|---:|---:|---:|---:|---:|
| Parallel textured surfaces | 99,856 | 83,088 | 0.489s | 1.698s | 0.737s | 29,251 |
| Textured concentric cylinders | 99,856 | 95,186 | 0.490s | 1.900s | 0.691s | 13,580 |

Single-cgroup peak 517,419,008 bytes (~493.45 MiB), limit 2 GiB; no OOM
or OOM-kill. CPU usage delta 11,305,218 microseconds over test (includes
warm-up, synthetic fixtures and independent six-view block preview);
throttle delta 246,577 microseconds / ten periods. Container exited 0 and was
autoremoved; run-label listing was empty. This is not concurrent capacity,
75-team capacity, company deployment, arbitrary mesh, or a million-face
product guarantee. PNGs and server logs are ignored local artifacts;
numeric evidence is [recorded separately](glb-dense-profile-http-results-20261223.json).

Reproduce: existing validated local CPU Render image in a single 1CPU/2GiB
container, no network, bind exact repository read-only at /candidate,
output at /evidence, PYTHONPATH=/candidate/src:/candidate, one software
renderer thread, run benchmarks/glb_dense_profile_http.py --output /evidence.
The benchmark uses isolated loopback only. Do not enable the profile in the
integrated API, FE, or main; those contracts remain 10k pending review.

Final targeted Windows rerun after adding the 4,001 crossing-triangle fail-before-clip regression: 55 passed, 1 Linux-specific skip, 1.73s. Ruff src/tests/new benchmark passed. The Linux actual HTTP runs used e6da1ec with identical functional code; final changes to that code are import ordering only. The symlink/hardlink/FIFO adversarial unit still requires exact final Linux execution; valid pinned-directory reads exercised by actual Linux HTTP.

## Main cache-hardening alignment

Independent merge `5470c2fac8dfb2e103f78c24e6337da4da2f3463` joins the
GLB dense candidate `ef792072057604b7f0d7788a291e022ad7b2ca1f` with exact
main `de8d96acda2edf8762b44023c324a9d8def6db94`. The GLB geometry,
resource-limited child, private contract and tests are unchanged
(byte-equality verified); main's cache budget/format-only recovery and
associated tests are byte-identical. The merged endpoint adds only
sanitized validation-stage logs. Default `GLB_SURFACE_EDIT` remains
off (Linux explicit opt-in); standard 10,000 source triangles and
private dense-100k opt-in remain unchanged.

Focused pinned Windows regression during separate warm soak:
47 passed, 1 expected Linux-only skip in 2.12s
(`tests/test_shared_proxy_cache.py tests/test_surface_cut_private.py`);
Ruff passed. No new Linux Docker or full integration claim yet.
Independent feature branch only, not main or PROD.

## Private ingress-integrity alignment

Independent GLB/cache candidate `5d694d013d8b493e9180a56916b79dfd740dcdd1`
merged exact ordinary ingress candidate
`7f58c5f5fe25591dd8b3ab0427d0496530b7119d` (verified Linux source
`ea9ca2c46d046bf6c747ddc552a049f1fdea0d2b`). The special
surface-cut routes used a separate file read path; mocked private
compute regressions proved all three could bypass required manifest on
the unadapted merge. They now use the same bounded `read_asset`
guard before child compute as normal routes, preserving the
existing independent sourceSha256/expectedDerivedSha256 contract,
resource limits, private PNG/binary security, and feature gate.

Tests exercise capability/preview/derive: missing required assertion
and malformed assertion HTTP200/422, same-length wrong digest
HTTP503/503 with retry hint, valid asserted bytes reach only the
mocked authorized private compute path, default-off remains HTTP404
regardless of integrity requirement. Ordinary and private paths
share exact integrity helper: logging only numeric diagnostics,
no raw user/asset information. No changes to GLB standard 10k or
private dense100k limits, no default activation.

Focused pinned Windows regression: 74 passed, 1 expected Linux-only
skip in 2.32s (private GLB + ingress + cache suites), Ruff passed.
Actual Linux and integrated browser gates for this exact merge
remain pending; independent feature branch only, not main/PROD.

## Private retry-marker alignment

Independent merge joins GLB ingress candidate `6be6848658b34d926f6dbb42d433edc09beb7bd5`
with verified ordinary marker candidate
`61b3c8138c406ccc43d2a22f4d183ca74886f071`. All three private
capability/preview/derive handlers share exact precompute
integrity check; only genuine transport mismatch emits private
`X-Render-Reject-Reason: asset-integrity` + HTTP/business503 +
Retry-After 1. Missing/malformed assertion, valid operation, disabled
route, child unavailable or independent source/derived digest failure
do not emit the marker. No private automatic GLB retry or API apply
retry is authorized; API behavior remains independently gated.
Focused pinned Windows regression 75 passed, 1 Linux-only skip
(2.51s), Ruff passed. Standard and dense limits/feature default
unchanged. Candidate requires actual full Linux and private HTTP
gate followed by API/FE joint browser validation before any promotion.

### Actual required-mode Linux gate after marker alignment

Exact tested commit `e8c873eafab6d8408b434f79c6d523ab03415e57`.
Original pinned Linux runtime, 1CPU/2GiB offline Docker, exact source
mounted read-only; all GLB private geometry and safety tests plus
ordinary ingress/cache tests: **236 passed, 13 skipped** in 9.09s.
The only skips are optional isolated Manifold3D solid study (dependency
not installed in production runtime); no surfaced product tests
skipped, Linux native-output file guards included. Solid cavity
function remains a study, not a private production endpoint.

Actual localhost required-mode private HTTP, standard profile
accepted 7,744 → 6,640 faces through capability/paired PNG/derive,
rejected dense inputs. Opt-in private dense-100k profile accepted:

| Model | Source / result faces | Capability | Paired preview | Derive |
|---|---:|---:|---:|---:|
| Textured planes | 99,856 / 83,088 | 0.447s | 1.554s | 0.645s |
| Textured cylinders | 99,856 / 95,186 | 0.441s | 1.551s | 0.592s |

Strict PNG framing/pixel difference, source/derived digest consistency,
authored materials and embedded texture bytes verified. Genuine
multipart digest mismatch in each private capability, preview and
derive gives HTTP503 with exact private precompute marker; missing
required assertion gives business422 without marker. Bad bearer,
wrong expected derived digest and unknown feature profile reject.
Peak 413,970,432 bytes (394.8 MiB), no OOM or memory-limit events.
All owned label queries empty; isolated test dependency mount removed.

[Sanitized numeric evidence](verification/glb-marker-20261223/required-profile-http.json).
The user-facing cross-stack remains standard10k only, independent
API/FE actual gate pending. This test does not enable GLB on main
or PROD and is not a concurrency or solid editing acceptance.
