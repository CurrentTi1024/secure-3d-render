# Articulated native URDF display LOD: isolated feasibility, not RC feature

Baseline Render RC 9c0e53f. Separate branch feat/workshop-urdf-display-lod-study. Existing production display floor treats native rigs exact; B1 + G1 original 1,217,466 faces rejects when target 1,000,000. This study changes no runtime API, URDF parser, exact geometry, collision path, pick/measurement, export, object storage or renderer deployment. No production branch merge.

## Measured public fixture evidence

Existing official batch assets in the local scene fixture tree: Unitree b1-84c2e0.zip (11,225,274 bytes), g1_pl-11a8b6.zip (9,134,034 bytes), a1-829598.zip. Benchmark uses checkout source via read-only bind mount, locally built previous dependency image (workshop-render:v23-lod-final-20261223), OSMesa llvmpipe CPU, one CPU / 1 GiB / no extra swap, no network, no public ports. Model ZIPs never modified; per-model SHA-256 verified before/after. All containers removed by verified ID/name. Concurrent development tests may have run on the host; no latency SLA or absolute timing claimed.

| Model | Original / cap / actual faces | Protected minimum | Links / controls / visible parts | Max sampled local surface displacement (fraction bbox diagonal) |
|---|---:|---:|---:|---:|
| B1 | 787,407 / 600,000 / 599,987 | 202,442 | 36 / 12 / 31 | 0.1960% |
| G1 | 430,059 / 400,000 / 399,979 | 158,606 | 41 / 31 / 37 | 0.1957% |
| B1 (more aggressive) | 787,407 / 500,000 / 499,987 | 202,442 | 36 / 12 / 31 | 0.2681% |
| A1 | 221,260 / 165,945 / 165,932 | 67,148 | 23 / 12 / 19 | 0.2808% |
| Generated textured URDF, 2 links | 99,470 / 75,000 / 75,000 | 24,877 | 2 / 1 / 2 | 0.07153% |

All retained vertex attribute tuples exactly present in source. Public B1/G1/A1 are vertex-color meshes after current importer; no actual UV textures present in these decoded models. Generated UV-textured GLB rig verifies both vertex+UV tuples, known PBR material scalar fields, original texture pixel hashes unchanged. Primitive 12 faces exact, moving link 99,458 to 74,988. First object-identity comparison conservatively rejected duplicated material; value-and-pixel comparison resolves this without weakening source attributes. Unknown material types/protected face colors must stay exact or reject.

All cases preserved visual names, every tested visual matrix matched original exactly (0.0 max difference), original link set/control definitions unchanged, pose-local geometry digests identical across two articulated joint poses. Joint motion changed real rendered PNG; B1 FR_hip_joint 0.75 rad, G1 left_hip_pitch_joint 2.8798 rad, synthetic hinge 1 rad. This validates native forward kinematics and separate local display derivatives, not yet endpoint integration.

**Actual B1+G1 combined display:** 1,217,466 -> 999,966 faces in one VTK framebuffer; PNG SHA256 0efe61b22b74d4f8ab6b561c86bc02b9102e6215bf3eb97d4ef1bcb7c5f8233d. cgroup memory.peak 631.875 MiB, process VmHWM 851,276 KiB (~831 MiB), exit0/no OOM. Two B1 at 500k each would sum 999,974; not combined-rendered. No simultaneous multi-user pressure run. Exact source data remains unmodified.

Counterexample: public Elephant Robotics mycobot_with_vision-72c3ee.zip rejected by existing exact DAE importer: export static mesh without skinning or unresolved transforms. This is pre-existing unsupported input, not evidence of UV LOD failure. Do not weaken parser or silently replace with fake geometry. No broad vendor UV/DAE compatibility or surface Hausdorff guarantee.

## Phase-2 implementation proposal and acceptance

1. Use native rig manifest plus independent visual part derivative, never flatten articulated mesh to a single static GLB. Resolve actual pose via current URDF joint/tree controls, then attach reduced local visual geometry with exactly same link/visual transform. Keep original authoritative scene-facing bounds and original file bytes; no collision simplification. Explicit approximate metadata; exact path cannot select/use proxies.
2. Budget visible occurrence count, not unique source count. Keep primitives and small <=4096 faces exact, face-color and unknown materials exact; 25% floor per large reducible visual plus minimum 4096 faces; allocate residual proportionally and per-link projected area if needed. Native 3M original visible cap and 1M actual target still apply. If protected floor or verified actual result exceeds budget, reject or isolate subset, not silently drop link/model. Can adjust per-link target independently on repetitive instances but cache keyed by source hash, visual identity, decimator version and target cap.
3. Per-link simplification must retain UV/color/material values as measured; geometry local bounding-box deviation and sampled-surface deviation <=0.5% of original local AABB diagonal, topology preservation, boundary retention. Sampled drift is not Hausdorff maximum. Promotion needs thin features, contact edges, alpha, textured GLB, DAE with supported materials, negative/magnitude transforms, mimic joints, nonuniform sizing, repeat/attachment/axes tests and pose-space pixel comparison.
4. Cache only immutable serialized derivatives with byte bound, scoped verified source identity, no user-download URI and no unbounded native mesh/VTK cache. Never recenter per-link derivative: original mesh-local pivot and graph transform are authoritative. Do not duplicate original rig geometries across all poses in memory. Precompute link source metadata/cache from approved import stage, or build cold sequentially in bounded display worker. Avoid repeated reduction upon joint changes. This study retains an exact articulated scene while deriving its parts for comparison; production must stream/reuse per-link originals, bound preflight before loading all rigs, then assemble derivatives. Separate texture budget must still apply.
5. Keep current RC unchanged until implementation, exact picking/measurement regression, multiple pose and assembly tests, 1CPU/1GiB real request pressure (cold and warmed mixed models), cache eviction/ownership tests, and target Kubernetes soak are complete. One in-flight remains mandatory. 1 GiB was enough for this B1/G1 sample; cgroup peak631.9MiB and RSS831.3MiB leave finite headroom, not proof for arbitrary 3M native scene or multiple high-res textures. Do not promise 60fps or expand cap from this experiment.

Run offline via benchmark script:
python benchmarks/urdf_display_lod_study.py <public-archive-path> 600000
python benchmarks/urdf_display_lod_study.py combined <B1.zip> 600000 <G1.zip> 400000
python benchmarks/urdf_display_lod_study.py synthetic-uv

The script requires Render runtime imports and VTK, as in the existing Docker image. No model/archive is committed or uploaded. Report is feasibility only; no default/prod feature behavior changes.

This report and offline benchmark are included in the V2.3 candidate for reproducibility only. Native per-link LOD is not enabled or integrated in the live scene endpoint; exact original-source caps still apply.
