# Fab display quality and capacity 2027-01-01

Isolated Linux single CPU, Mesa llvmpipe / VTK 9.7.3; original reference commit ed6f9b0. No production traffic. Original four GLB models from Fab sample package; recreated identical source-type 24/48 assembly (same type/count ratio, comparable layout; not the old exact placement). No model simplification for light scenes.

| Case | 24 | 48 |
| --- | ---: | ---: |
| Dense mixed-distinct original triangles | 493,788 | 993,912 |
| Warm selected three-PNG p50 | 0.512s | 1.059s |
| Peak RSS | 536MiB | 678MiB |
| Light original triangles | 9,480 | 18,960 |
| Projected fit at 1000×700 (horizontal occupied pixels) | 564→894 | 614→894 |
| Light fitted 1.5× selected three-PNG median | 0.443s | 0.478s |
| Explicit 1600×1120 detail single-PNG median | 0.378s | 0.399s |

The dense scene uses two real public KUKA URDF and distinct synthetic GLBs. The reported median is not a company SLA; geometry, image coverage, PBR and CPU contention affect cost. MSAA4 was also measured on the medium scene, but ~1.07s for three layers compared to native ~0.48s and bounded supersampling; not selected. Quality decision: keep 24 instances; use camera fit before increasing raster cost, adaptive AA, only explicitly requested full-screen detail. Original model/physical scale unchanged, no GPU requirement. Full data in [JSON](fab-quality-20270101.json).

Real 24-instance private HTTP with four original 3.6m through-hole floor GLBs, six each carts/racks/cabinets and two public KUKA URDFs: 403,996 original/rendered triangles, no LOD reduction. Normal 1000×700 cold 2.037s (includes assembly/source parsing), explicit detail 1600×1120 1.526s warm, reference identical center/span, one PNG 333,057 bytes, 25th instance rejected. These are different cold/warm cases and not a direct time ratio. The normal editing raster contract and picking do not change.
