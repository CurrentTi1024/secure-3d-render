# Render benchmarks and isolated demonstrations

Production source is workshop_render and only accepts the private V2.4 render contract. Benchmark scripts are tools, not deployable parallel implementations.

## Current verification

- Required tests and CI: see [verification](../docs/verification.md).
- Current dense/mixed 2GiB tests: see [latest measured capacity](../docs/verification/render-2g-capacity-20261224.md). The v23_* utility modules remain imported by current benchmark harnesses; versions refer to original measurement baselines, not obsolete product code. Run the documented current harnesses, not the historical tags as production deployments.
- Latest upstream point-count sensitivity: [25/50 萬 indexed vertex synthetic HTTP sweep](../docs/verification/vertex-budget-sweep-20261224.md), `vertex_budget_sweep.py` isolated 1 CPU/2GiB, actual GLB triangles and PNG. Do not assume point-cloud count equals mesh triangles.
- Fab instance count and precomputed LOD diagnostic: [isolated Linux benchmark and stage-two gate](../docs/verification/fab-capacity-probe.md). This evidence does not change deployed limits.
- Surface cut: [current gated implementation](../docs/surface-cut.md), dense HTTP harness, optional solid research not deployed.
- URDF fixtures/archive licenses and model inventory remain for reproducing measured cases.

## Historical replay / isolated preview

verify_workshop_v2.py, verify_workshop_browser.cjs, verify_library_taxonomy.py, bench_upload_size.py and start_workshop_preview.ps1 use the separately retained, unmounted legacy demo API entry point in Workshop API; they do **not** exercise the V2.4 production app. Their fixtures and test helpers are preserved for historical replay and offline isolated demonstrations only. Never configure those entry points in production or point them at a company persistent database. Use the API and Frontend repositories' V2.4 tests for the current production contract. The offline HTML teaching demo does not use the production API.

Windows: start_workshop_preview.ps1 -OfflineDemo is an independent tutorial; for the isolated legacy browser preview, follow the script arguments and see historical baseline evidence. It is not a production deployment.
