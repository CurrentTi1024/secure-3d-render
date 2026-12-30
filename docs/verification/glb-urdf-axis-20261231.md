# URDF visual GLB axis convention: reproduction and correction

## Actual evidence (not a claim about unseen company archives)

Public original vendor geometry at pinned revisions:

- [Universal Robots ROS2 Description](https://github.com/UniversalRobots/Universal_Robots_ROS2_Description/tree/d2d53bb3dd80ff343852c01464474fd2aee18453): UR5e, UR7e, UR8 Long, UR18g-950.
- [Techman Robot TM Cobots ROS2 Description](https://github.com/TechmanRobotInc/TM_Cobots_ROS2_Description/tree/d425edc2fc39efe4a816e649d88408879dcf8930): TM30SFT, TM30S, TM25SXFT, TM25SFT (alternate possible handwritten model), TM16. Expanded official Xacro and rewrote local file:// references into relative package entries only; mesh bytes, URDF origins, scale, links and joints unchanged.
- [FANUC Description](https://github.com/FANUC-CORPORATION/fanuc_description/tree/fb40c9803a826ba68c7c8e28ba904a25efa7fcd2): R-2000iD/210FH, R-2000iC/210WE (candidate handwritten name; 210WG not present in official source inventory).

Actual original native private multipart seven-view output: **77/77 nonempty PNGs, 78/78 authored visual links**. Independent Euler/axis-angle FK and PyCollada/Trimesh source visual bounds matched Render (max FK matrix delta 1.4e-16, max transformed per-link world AABB difference <0.000055 mm, no independent decoder errors). Original vendor DAE are Z_UP, TM16 OBJ; no adjacent visual AABB lower-bound separation >2 mm. No fallback meshes. Official original packages do not reproduce the severe disconnected-link report in this runtime.

Generated separate diagnostic packages by converting the **same official visual geometry** to both standard glTF Y-up and legacy raw ROS Z-up GLB, retaining source URDF FK, mesh origins/scales, and collision STL. These are not claimed to be the customer's original uploaded files. Prior Render treated both conventions identically; conventional Y-up data reproduced severe segmented links although all triangles existed:

| Model | Severe current gap after standard Y-up conversion (mm, AABB lower bound) | Original gap | Diagnostic inverse corrected |
|---|---:|---:|---:|
| UR5e, forearm→wrist1 | 296.3933 | 0 | 0 |
| FANUC R-2000iD/210FH, J2→J3 | 761.7771 | 0 | 0 |
| TM30SFT, link3→link4 | 487.3001 | 0 | 0 |
| TM25SXFT, link3→link4 | 627.3001 | 0 | 0 |
| TM16, link3→link4 | 39.3020 | 0 | 0 |

A proper Rx(+90°) at the local GLB visual boundary restored original geometry to <0.000053 mm AABB discrepancy, all source triangle counts unchanged. This is the inverse of glTF's standard ROS-Z-up→Y-up conversion, before URDF mesh scale/origin/world transforms. A generic GLB-only asset remains Y-up. Do not apply this correction to every GLB: legacy converter output using raw ROS axes, and files compensated by their own URDF visual origin, can already be correct.

## Conservative implementation and decision criteria (not admission limits)

1. Only consider a source URDF with GLB visual links. Every such link must have one authored GLB visual and usable, authored binary STL collision references for geometry corroboration. This is inference eligibility, **not an upload/geometry restriction**.
2. Compare exact AABB of the already-admitted visual geometry under existing and candidate local Rx(+90°) transforms with the true collision AABB in link-local coordinates. Both use their own source visual/collision origin and scale. Read collision positions through a bounded NumPy binary STL view, not an extra native decoder; malformed, missing, ASCII STL, or unsupported optional evidence is ignored without rejecting valid visual geometry.
3. Normalized error = L2 difference of two AABB corner pairs / larger box diagonal. For an informative link, inverse residual ≤0.10, advantage ≥0.05 and original error ≥2× inverse. Require ≥2 independently informative GLB links and complete paired evidence; every inverse candidate must fit collision residual ≤0.10 and cannot worsen the existing candidate beyond 1e-5 numerical tolerance. These dimensionless criteria are **nonblocking confidence guards**, not business size/count caps. A symmetric link alone is not proof; a package-wide consistent convention is supported by multiple distinct links and no contradictory evidence.
4. If evidence is incomplete, conflicting, legacy-compatible, or insufficient, preserve existing orientation; log correction flag, GLB-link count, paired-link count, vote count, reason. Do not guess orientation from extension, edit source bytes, remove geometry, or force user actions. Original company archive is still necessary to verify whether this mechanism is its actual defect.
5. Use deterministic source-hash cache of small decisions, with existing-style 128-entry LRU memory bound. Eviction changes only compute cost; every Pod can derive the same result. No PG table/field. First request computes optional evidence after admitted per-part budgets, then adjusts graph transforms. Cached requests use exactly the same matrix before source scale/origin/FK and do not re-read optional collision positions. Rig, preview, editor joint movement/attachments and exact export use the same articulation function.
6. Preserve existing finite geometry, native face/texture/memory bounds. If a package's collision is deliberately different, it may not supply enough evidence; no automatic correction or rejection in that case. Existing persisted seven-view PNGs are not reassigned by runtime deployment; regenerate with original source under the corrected convention only after the runtime is deployed and verified.

## Verification

Initial local tests (not a five-round claim): 6 new inference regressions and 37 existing URDF/compat/private HTTP tests passed. New regressions exercise actual source geometry in both conventions, mirror/nonuniform scale, independent unchanged joint FK and editor scale, authored visual-origin compensation, mixed/ambiguous evidence and missing/malformed optional collision acceptance. Five fresh-process native verification rounds use the exact 11 original and 22 convention-converted packages, with seven-view real native PNG, articulated editor frame with attached static tool, and actual private exact export/re-import. Results are tracked separately as runs finish; no company SSO/PG/MinIO or finite-cgroup claim is made by the isolated native runner. Vendor source archives and images are not committed.

### Final five independent native worker rounds

[Numeric evidence and source package SHA-256 manifest](glb-urdf-axis-five-rounds-20261231.json). Completed five independent fresh processes, each 33 model cases (11 original official packages + same geometry standard Y-up GLB conversion + same geometry legacy raw ROS Z-up GLB). Every case used real private HTTP multipart with asset integrity verification, rig metadata, catalog seven-view raster, articulated exact editor frame with static tool attached to native link, exact assembly export and GLB re-import; no mocked Render response.

| Round | Cases | Catalog PNGs | Exact editor/assembly/export |
|---|---:|---:|---:|
| 1 | 33/33 | 231/231 | 33/33 |
| 2 | 33/33 | 231/231 | 33/33 |
| 3 | 33/33 | 231/231 | 33/33 |
| 4 | 33/33 | 231/231 | 33/33 |
| 5 | 33/33 | 231/231 | 33/33 |
| **Total** | **165/165** | **1155/1155** | **165/165** |

- All **770/770** converted-view alpha rasters exactly match corresponding same-round original-source alpha masks (silhouette IoU 1.000; RGB differences max 17 pixels, ≤4 intensity values; max foreground mean absolute channel difference 0.00049/255).
- Manual visual check of the 231 unique original/standard/legacy seven-view screenshots across first round: connected geometry and same visible components in all seven directions. No clip; 1155/1155 alpha bounding boxes strictly inside raster. All **924/924** repeated view PNG SHA-256 and decoded RGBA identical to round one, not merely matching counts. All 385 original-source views across five rounds had identical alpha to previous pre-fix original renders; minor RGB rounding on 1–8 pixels in differing pre/post original frames (max channel delta 7), not a meaningful rendered difference. Official source accessories and diffuse-material behavior are retained, not repaired/deleted (e.g. FANUC's tiny authored pedestal detail).
- All **165/165** exact articulated editor/assembly frame alpha rasters match same-round original; **132/132** repeated editor frame PNG SHA-256 and RGBA identical. Max neutral/posed per-link bounds differences 0.00005494/0.00005331 mm, all joints' independent matrix transforms retained, exact assembly export re-import extents delta 0.0 mm, triangle counts unchanged.
- Every standard-conventional Y-up case inferred correction, every legacy/raw ROS Z-up case preserved authored behavior, official DAE/OBJ unchanged.
- Evidence deliverables: per-round seven-column, three-convention screenshot sheets (55 in total) and exact editor assembled frame sheets, each round archive ~2.2MB; per-image PNG/RGBA/alpha SHA-256 report plus source manifest and executable diagnostic scripts in separate record ZIP. No original or converted vendor model bytes stored in the report repository.

The exact original company-uploaded ZIP remains unavailable. The reproduced mechanism is established on the same named official source geometry, but company-specific confirmation and formal resource-constrained integrated deployment remain separate acceptance conditions.

### Complete native suite

Final entire isolated Render pytest after restoring the pinned existing glTF codec dependencies in the new checkout: **402 passed, zero skipped, 163.42s**. Initial setup-only run had unavailable codec modules (2 failed / 6 errors, remaining 394 passed); no such results were counted as acceptance. Restored the ignored local dependency link without code/policy changes and reran all tests from start. Command: `PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VTK_SMP_MAX_THREADS=1 LP_NUM_THREADS=1 .venv/bin/python -m pytest -q`. Ruff changed files and git diff --check passed.
