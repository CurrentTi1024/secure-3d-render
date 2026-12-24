# Optional Manifold3D closed-solid subtraction study (2026-12-23)

**歷史測量／研究證據，非現行規格與放行狀態。** 請參閱 [V2.4 現行設計](design.md)、[最終驗收索引](verification.md)。
Experimental independent branch only. No production dependency, API/UI, release or main merge. This differs from open surface clipping: the input is a genuinely closed, orientable solid boundary, and AABB difference creates actual closed cut walls/caps. A wholly internal cavity will not be visible until opened. No arbitrary Fab CAD, physics/collision, mass or repair guarantee.

## Dependency evidence

Official [PyPI 3.5.4 release](https://pypi.org/project/manifold3d/3.5.4/) and [upstream Manifold GitHub](https://github.com/elalish/manifold) identify Apache-2.0; verified bundled LICENSE. Exact Python 3.12 x86_64 wheels were fetched from official files.pythonhosted.org and matched PyPI JSON SHA256 before isolated extraction, no global install.
- Windows cp312: `5be1025860df8a83ed3c4fd585d87376b075e23ea45e833578fe77eacc49bee1`.
- manylinux 2.27/2.28 cp312: `4a985892699268bbf07192b78b5e5569034c41ce74bf8183495123e8095af4fe`.
Windows explicit DLL search directory points to bundled wheel .data/platlib; Linux optional wheel mounted read-only in existing Render container, no network. NumPy is existing dependency. No new requirements or production image changes. Optional tests skip if dependency is absent.

## Algorithm and conservative guards

```mermaid
flowchart LR
 A["Static GLB source immutable"] --> B["Single primitive + byte / face / coordinate limits"]
 B --> C["Exact positional index weld / edge orientation / vertex link"]
 C --> D["Shell AABB + signed volume"]
 D --> E["Manifold Mesh64 input/status"]
 F["AABB cutter"] --> G["Intersection volume + Boolean difference"]
 E --> G
 G --> H["Validate output topology / signed volume / area / bounds"]
 H --> I["Float32 GLB export / reopen / native status"]
 I --> J["Protected PNG preview"]
```

Source max 10,000 triangular faces; derived max 100,000; 64 connected shells max; ±20m, 0.1mm cutter min dimension, 32MiB GLB cap. Exact-position duplicates are welded only when resulting topology is valid. Oriented edge valence, duplicate triangles, single-cycle vertex links, positive signed volume and conservative AABB shell policy checked; disjoint positive shells allowed, negative cavities must be strictly inside exactly one positive shell; overlapping or ambiguous disconnected shells rejected. Mesh64 native status/triangle count/volume checked; Boolean result must equal source minus intersection volume, float32 round-trip topology, volume and bounds independently revalidated. No geometry repair or fallback to open-window clipping.

Single static primitive only. Uniform opaque material preserved exactly; optional constant COLOR_0 retained with original float/normalized integer component type and encoded values, including newly cut faces. Cap uses same uniform source material/color; no new artificial texture. Authored UV, texture, NORMAL, varying color, tangent, morph, skin, complex material, reflected transform and arbitrary multi-primitive solid are explicitly unsupported instead of silently losing properties. Authored coordinates are baked into model-space vertices, with anchor compensation reported. General self-intersection detection within one connected shell is **not implemented**; Manifold status and volume checks do not prove every geometric input valid. Cannot enable product on arbitrary generated assets until validation/rejection policy and actual mesh corpus pass.

## Actual test and visual evidence

Windows Python 3.12: 49 study tests passed in 1.27 s (36 previous surface/analytic + 13 optional solid). Existing CPU Render Docker Linux: 13 optional solid tests passed in 0.236 s, 1 CPU / 2GiB, no network. Includes exact interior sphere cavity 0.064 m³ removed, subsequent recess; cylinder through-hole 0.32m³ and blind recess 0.08m³; concave L-solid 3→2.75m³; uniform vertex color, open/duplicate/pinched/reversed shell, overlapping disconnected positives, no-op/touch/full-cut and authored attributes rejection.

Three actual before/after PNGs using same VTK camera 1000×700; source SHA unchanged, derived hashes and material equality checked. Selected local demo cabinet component is one pre-existing closed primitive from a 26-component simulated machine GLB (not a full machine edit, not company production CAD). All layers not included; component extracted in memory from original authored transform/material/constant normalized uint8 COLOR_0 [213,226,238,255], original file read-only unchanged.

| Case | Faces before → after | Volume m³ before → after | Edit+validation ms | PNG changed pixels |
|---|---:|---:|---:|---:|
| Synthetic sphere | 1280→1360 | 4.152741→3.267413 | 67.8 | 26,504 |
| Synthetic cylinder | 512→528 | 6.280662→5.355862 | 20.2 | 14,884 |
| Selected simulated cabinet component | 12→32 | .347760→.307559 | 3.62 | 12,096 |

Cgroup peak for all 3 serial pairs: 830,853,120 bytes (792.4MiB); previous run 313,503,744 bytes, variation includes page cache/driver cold start. No OOM/events. Not load test or million-face Boolean benchmark (dense earlier tests were open-surface, not solid). Evidence JSON adjacent; PNGs ignored .local/glb-solid-v3. Reproduce via `benchmarks/glb_manifold_study.py --machine <approved local demo model> --output /evidence` with optional dependency, `python -m unittest discover -s /tests -p test_glb_manifold_study.py`. Linux sparse normal calculation fallback warning in deliberately unsupported authored-normal fixture, no failure.

## Next production gates

Complete geometric intersection detection and generated/fab data validation, richer material/UV/normal interpolation and cap policy or explicit product rejection, multi-primitive editing without corrupting unrelated geometry, repeated cut edge cases, larger performance tests under candidate caps, native dependency supply chain/security review, API/UI protected preview, optimistic revision authorization and atomic MinIO overwrite. Keep isolated until separately approved/tested.
