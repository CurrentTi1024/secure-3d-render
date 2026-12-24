# GLB geometry editing study — 2026-12-23

**歷史測量／研究證據，非現行規格與放行狀態。** 請參閱 [V2.4 現行設計](design.md)、[最終驗收索引](verification.md)。
**Experimental only / 獨立研究分支。** Based on Render candidate `89b937214137fcd3c3fc6f22529340bea14edb04`; no production API/UI, no URDF changes, no merge into main. The study exercises real geometry edits (not a transparent overlay or simulated hole) and renders resulting GLB via the existing server loader.

## Two distinct operations

| Operation | What actually changes | Guarantee |
|---|---|---|
| Surface window | Subtract a model-coordinate axis-aligned cutter box from each triangle, triangulate retained polygons, interpolate supported attributes | Open boundaries; no caps, no watertight / mass / volume / collision guarantee |
| Solid box subtraction | Partition a rectangular axis-aligned solid into occupied rectilinear cells, emit only boundary faces with outward orientation | Exact analytic rectangular source minus box; closed, signed volume checked. Supports through-hole, internal cavity, recess, half-cut; not arbitrary mesh Boolean or repeated non-box CSG |

A completely enclosed cavity is not visible from outside. An open surface with a window is not equivalent to hollowing a solid. Neither operation performs collision safety verification or estimates physical mass. General hollowing/Boolean for generated non-manifold assets remains a separate research task; do not treat VTK clipping as robust closed-solid Boolean.

```mermaid
flowchart LR
 A["Original GLB (immutable)"] --> V["Validate static geometry / budgets"]
 V --> T["World/model-local cutter → primitive-local planes"]
 T --> P["Triangle clipping + barycentric attributes"]
 P --> F["Triangulate retained surface"]
 V --> B["If rectangular closed solid: cell occupancy Boolean"]
 B --> C["Outward boundary + watertight / signed volume"]
 F --> G["Write new GLB buffers + preserve materials / images"]
 C --> G
 G --> R["Reload + bounds / anchors / existing VTK pose/render"]
 R --> I["Same-camera PNG preview"]
 I --> J["Draft apply / cancel; save integration future"]
```

### Attribute and scene fidelity

The static scene path preserves hierarchy, node transforms, per-primitive material assignment, image binary bytes, material/sampler/texture metadata, UV0–3, COLOR_0 (float or normalized unsigned byte/short), and NORMAL. New edge points use barycentric interpolation; new normals are normalized. Shared mesh instances are edited per occurrence; the original node coordinate transforms remain intact. Unsupported TANGENT/custom attributes, animation/skin and unsupported extensions are rejected rather than silently stripped. Mesh extras from source can be retained as provenance, not authoritative new bounds. Existing VTK material capabilities are unchanged. Transformation math and geometric area/face counts are checked after float32 export-reload. Uniform-material analytic box subtraction is deliberately narrower than static surface clipping.

The existing loader centers X/Z and offsets minimum Y; changing geometry can shift this anchor. Results expose derived minus original anchor; downstream pose compensation must apply the delta through the object's scale and rotation. Sample machine required approximately -5 mm Z compensation. An untransformed identity sample is not proof for every assembly pose. Future integration must retain exact input revision and camera state.

## Evidence (local actual execution)

- 32 pytest cases passed in 1.04 s with Windows Python 3.12 and candidate dependencies.
- Existing CPU Docker image `workshop-render:v23-mixed-opt-local`, 1 CPU / 1 GiB, offline, read-only source mount and network none. 4/4 existing local **demo** GLBs successfully clipped, exported, reopened, posed, and VTK rendered before/after as 1000×700 PNGs with identical camera and anchor compensation. These are not private fab CAD or vendor catalog assets.
- Original source SHA256 unchanged on every test. Materials/sampler/texture metadata unchanged; demo fixtures have no embedded texture. A synthetic textured fixture independently checks exact embedded PNG binary SHA256, UV mapping, normalized colors, and interpolated normals (not a real textured VTK visual test).
- Geometry-only elapsed in this run, not end-to-end latency or stress throughput.

| Demo | Triangles in → out | Surface area m² in → out | Edited / removed / unchanged primitives | Geometry ms | Changed PNG pixels |
|---|---:|---:|---:|---:|---:|
| Small A | 24 → 60 | 0.038400 → 0.029530 | 2/0/0 | 8.44 | 22,000 |
| Curved robot | 2,172 → 1,998 | 2.330811 → 1.846227 | 6/0/10 | 66.07 | 12,551 |
| Machine | 312 → 342 | 12.440708 → 9.098549 | 5/4/17 | 28.58 | 50,644 |
| Small B | 24 → 56 | 0.038400 → 0.028266 | 2/0/0 | 5.87 | 34,992 |

Triangle count may increase after clipping because a cut polygon needs triangulation. The rectangular analytic source is a 2×2×2 m box; exact checks cover internal cavity volume 7 m³, through-hole volume 6 m³, blind recess 7.5 m³ and half-cut 4 m³.

Reproduce: run `pytest -q tests/test_glb_edit_study.py tests/test_glb_surface_edit_study.py`. Run `python benchmarks/glb_window_study.py --help` for batch options. In the tested container, mount the study source and fixture directory read-only and an output directory writable; use `--render`. The benchmark writes JSON with source/result SHA, cutter bounds, anchor, per-image hashes and metrics, plus before/after PNGs. Evidence from this run remains in the worktree's ignored `.local/glb-window-evidence`; no source model data or fixture images committed.

## Proposed interaction (not implemented)

1. Select a GLB in 3D editor → **裁切**. URDF is not eligible.
2. Show model-local orthographic view. Draw a rectangular region, select **移除表面** versus **挖孔**. Set depth or **貫穿**; simple unit input. Disable solid operations when shape unsupported instead of pretending.
3. Preview the server-side result (protected PNG only), show original/edited switch and cutter; status clearly distinguishes open surface versus closed solid. Cancel never mutates the original.
4. Apply to draft, offer undo/reset, save only via the existing atomic asset revision fence after backend preflight. Preview/apply must be bound to exact asset revision, cutter and coordinate frame; competing edits must fail without mixed state. Do not give the browser model bytes.

## Release gates / next steps

- Static proof uses `MAX_STUDY_FACES = 10_000` and `MAX_RESULT_FACES = 100_000`, ±20 m coordinate range, 0.1 mm minimum feature. Arbitrary million-triangle generated GLBs are **not** validated or ready; see bounded synthetic experiment below. evaluate vectorized spatial classification / AABB index or BVH, copying fully outside triangles unchanged, dropping fully inside triangles directly and clipping only overlapping triangles; measure bounded memory/time and throughput under actual CPU constraints before raising the cap. The study does not use approximated display LOD for destructive edits.
- Obtain representative generated/fab GLBs via approved local use, test textured PBR visual fidelity, many primitives and authored node transforms; compare exact edit with render approximation while keeping original files.
- Reliable arbitrary closed-solid Boolean and hollowing require dedicated dependency and evaluation, mesh repair policies for self-intersections/non-manifold sources, cap winding/material/UV treatment, and repeatability. No such managed dependency has been added.
- Security/production review: input validation, pathological geometry, result size/time bounds, race handling, authorization, revision CAS, MinIO commit/rollback/retry, resource isolation, UI accessibility, preview and E2E tests. The feature remains off until separately reviewed and merged after baseline production gates.

## Follow-up: vectorized dense static-surface clipping

Implemented bounded NumPy AABB classification in 65,536-triangle chunks, preserving untouched source indices, accounting and dropping fully inside triangles, clipping only AABB-overlapping boundary candidates, then compacting indexed vertices. Shared source indices and authored seams are preserved; newly interpolated vertices are shared within each source triangle, not globally welded. We make no topology-manifold guarantee for surface windows. Geometry area and material/image bytes are rechecked after serialization; Trimesh reopen is part of edit time.

**Default remains MAX_STUDY_FACES = 10,000**. Explicit experiment-only opt-in accepts up to 1,000,000 source triangles. Hard aggregate boundary-candidate guard 25,000 (reject before costly per-triangle clipping in that primitive), result budget bounded by 1.5M, source/derived GLB each at most 32 MiB, original coordinate/data validation retained. Reject cases outside this envelope; do not blindly extend to arbitrary triangle distributions. A regression deliberately repeats 25,001 large intersecting triangles and proves the expensive clipping function is never entered. Four new classifier/cap tests: total 36 passed in 1.02s.

### Measured benchmark: 1 CPU / 2 GiB offline containers

Synthetic densely indexed textured plane pair (regular grid, POSITION+NORMAL+UV, embedded 8×8 PNG), a non-grid-aligned rectangular window, no geometric LOD. Fresh process per run, CPU llvmpipe existing Render image, no network, read-only input. Actual triangle count below nominal where the grid is not square-compatible.

| Source → derived triangles | Geometry+serialize+reload (s) | Cgroup peak through edit (MiB) |
|---|---:|---:|
| 10,000 → 8,464 | 0.067 | 111.7 |
| 49,284 → 41,212 | 0.155 | 44.6 |
| 99,856 → 83,088 | 0.238 | 60.2 |
| 250,000 → 206,356 | 0.502 | 99.8 |
| 498,436 → 410,232 | 0.773 | 170.2 |
| 1,000,000 → 822,156 | 1.589 | 309.6 |

Each planar stage verifies exact analytic removed area (expected 6.553520 m² retained; observed ~6.553519961), identical source SHA and embedded texture SHA, equal material metadata, stable anchor. No OOM. 10k / 250k / 1M actual before/after VTK 1000×700 same-camera PNGs each show 31,416 changed pixels.

Second dense experiment adds a curved pair of concentric open cylinders (also indexed, textured, not a closed solid). The 1M repeat includes candidate count and paired PNG render elapsed (includes both source and result load/pose/render; excludes edit). Original and derived GLB size <32 MiB; all retain material/image SHA and anchor.

| 1M source case | Derived faces | Boundary candidates | Geometry+reload (s) | Both PNGs (s) | Cgroup peak edit / total (MiB) | Changed pixels |
|---|---:|---:|---:|---:|---:|---:|
| Planes | 822,156 | 3,440 | 1.603 | 1.479 | 383.4 / 1,329.3 | 31,416 |
| Curved cylinders | 948,058 | 2,064 | 1.436 | 1.366 | 334.1 / 645.6 | 17,245 |

Cgroup peak reports all charged memory including page cache; repeat planar coupled peak ranged 609–1,329 MiB; startup/cache and allocator state differ by run. Do not infer a guaranteed 1GiB limit from favorable runs. 2GiB was sufficient for these serial trials, not concurrent API requests. Source planes ~26.76 MiB; derived ~22.17 MiB; cylinders source ~26.76 and derived ~25.47 MiB. A fully non-indexed or attribute-heavy 1M model can exceed the existing byte cap. Triangle distribution, not solely total triangles, controls exact clipping cost. Measured sample boundaries ~2–3.5k, not worst-case 25k; production timeout/admission and robust memory budget still required.

All four original existing local demo GLBs re-tested through VTK with exactly the same earlier PNG hashes/visual result. New edit times (single run): small A 6.27ms, curved robot 38.06ms, machine 24.76ms, small B 4.81ms. Source SHA and material metadata unchanged. These are not actual company machines; dense cases are synthetic open surfaces and do not validate arbitrary generated CAD or solid hollowing.

Reproduce with `benchmarks/glb_dense_window_study.py --faces 1000000 --shape planes --output /evidence --render` (or `--shape cylinders`) and `benchmarks/glb_window_study.py`. Raw JSON evidence tracked in `glb-edit-study-dense-results-20261223.json`; PNGs remain in ignored `.local/glb-dense-v2`, including `dense-contact-sheet.png`. Visually reviewed both exact same-camera windows; underlying inner surface appears in curved case, not necessarily an empty cavity.

Arbitrary solid Boolean: in checked Windows candidate dependencies VTK and Trimesh present, manifold3d / scipy / shapely absent. Do not introduce unchecked dependencies or claim VTK alone handles arbitrary non-manifold generated mesh. Separate future evaluation must choose an exact or robust Boolean backend for watertight solids, validate original and result manifoldness, cap/winding/volume/material assignment and repeated edits, non-manifold repair rules and explicit rejection. No product API/UI or main merge in this follow-up.
