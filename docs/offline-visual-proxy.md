
# Offline visual proxy planning

`python -m workshop_render.plan_mesh_proxy source.zip --triangles 120000 --minimum-per-visual 64 --keep-percent 25` reports proposed visual caps for guarded GLB, expanded URDF, ZIP or 7z up to 32 MiB. It counts each reused placement, reports individual link totals, keeps analytic primitives unchanged, excludes collision and does not modify any source. Absolute and relative per-visual floors precede deterministic proportional largest-remainder allocation. Targets below the aggregate floor are refused. This is planning, not geometry generation or a claim of achievable fidelity.

The independent V1 `python -m workshop_render.simplify_mesh` preserves transforms and original vertex, UV, normal and material data by changing only the dedicated index buffer of one supported static GLB primitive. DecimatePro protects topology, boundaries and feature edges. It refuses unreachable budgets and excessive sampled bidirectional/AABB drift. File bytes might not shrink.

Stage two would produce per-link **visual-only** derivatives for supported source types, without rewriting URDF, collision, geometry origins, authored units, mimic joints, or references. Preserve DAE material/units and GLB seams and attributes, or fail closed; STL has no inferred materials. Cache derivatives by immutable project/asset version, digest and visual identity. If several placements reuse a derivative, choose a common conservative cap and recount.

Require finite geometry and attribute validity, feature/boundary inspection, world-space bounds and sampled drift thresholds, multi-view and joint-motion comparisons, demonstrated latency benefit on distinct and reused meshes, and fallback to original on failure. Density is an experiment input, not a fixed production trigger. Enable, if evidence justifies it, only for transient orbit/manipulation. Precise picks, measurements, final frames, saved assemblies and export keep original sources. A 40 MiB upload remains rejected.
