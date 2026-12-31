# Fab 48-instance Render candidate — 2026-12-31

**Not production release acceptance.** Main's count is 24. This coordinated
feature proposes exactly 48 instances, distinct rig references, uploaded
multipart model parts, and prepared display LOD descriptors. A single Render
private protocol constant, `MAX_SCENE_INSTANCES`, owns these related checks;
49 must reject. No change to the 24MiB local/shared LOD cache object cap,
32MiB source/64MiB aggregate/68MiB multipart envelope, 256KiB options,
3M original/1M rendered display, 1M/source and 1.5M/scene exact,
native URDF, texture, decoded vertex/visual/attribute, one-in-flight or
egress resource boundaries. No permission relaxation.

The canonical private OpenAPI and public Platform contracts belong to the
[API feature branch](https://github.com/CurrentTi1024/secure-3d-render-api/tree/feature/fab-environment-lod-20261231/docs/v2.4);
this document records Render implementation and empirical evidence, not a second
OpenAPI definition. API must expose its effective capability to Web and enforce
it at its editor scene and multipart boundaries. Enable the 48 capability
only after all serving Render replicas support 48 (a random single Pod is
not proof); existing scenes must not become unrecoverable on rollback. Ordinary
UI receives actionable capacity/operation messages, not internal face or
memory counters.

## Isolated test provenance

- Exact Render baseline `57ad4a3025a611e5b49bfe84a280364221247818`.
- Local initial count-only candidate `f82bf8cbb31f8cc429468ddd5bc6ba9acb7158dd`,
  tree `18f11bf12294becff9d8243556e44deb8a9a6f06`; actual 48 contract and density
  evidence below. Later documentation, test extensions and benchmark defaults
  do not change the tested count/geometry behavior.
- Dot Cloud Linux, one logical CPU affinity per diagnostic child, verified
  VTK 9.7.3 / llvmpipe LLVM 19.1.7. Synthetic grids plus existing public KUKA
  archive. No company Windows, corporate data, real K8s, or external MinIO/PG.
  Private ASGI is the actual Render route but in-process, not actual network.
  Cold source and three warm samples per native case; warm p95 is sample max,
  not production percentile. Per-case process RSS HWM, not cgroup limit/SLA.

```bash
PYTHONPATH=src:. python -B -m benchmarks.fab_capacity_probe \
  /tmp/fab-48-contract-unique.json --contract-only --expected-cap 48
PYTHONPATH=src:. python -B -m benchmarks.fab_capacity_probe \
  /tmp/fab-48-near-1m-unique.json --nodes 48 --faces 1000000 \
  --warm-samples 3 --expected-cap 48
```

## Direct Render evidence (count change only)

| Actual private ASGI route; approximately 300k visible triangles | Result |
|---|---|
| 8 / 24 / 25 / 48 simple instances | All actual PNG success |
| 49 and 96 instances | Business 422 in ~4.5 / 3 ms |
| 48 distinct GLB sources, 5,341,147 request bytes | 731 ms, three valid PNGs |
| 48 distinct GLB + two native KUKA instances, 5,504,049 request bytes | 603 ms, three valid PNGs |
| Wrong GLB / wrong SHA, then new valid frame | Business 422 / HTTP503, recovered |
| Six simultaneous mixed requests | One success, five bounded 503 + Retry-After; then valid mixed PNG 389 ms |
| Health live/ready | Both 200; process HWM 505.45MiB |

The actual private boundary test is not a claim that every 48-instance group
fits the model/scene/vertex/texture/byte envelope.

## 48 instances near the unchanged 1M display budget

Four native cases and a private ASGI contract case all completed
(5/5 child cases); 48 lower-layer cases each rendered real
composite/background/selected PNGs and verified PNG format and dimensions.

| Source type | Original faces | Native cold ms | Native warm p50 ms | Native RSS HWM MiB |
|---|---:|---:|---:|---:|
| Shared GLB | 998,784 | 513 | 382 | 397 |
| 48 independent GLBs | 998,784 | 2,304 | 1,206 | 568 |
| Shared GLB + two KUKA instances with distinct legal joint poses | 993,912 | 594 | 404 | 408 |
| Independent GLB + two KUKA instances | 993,912 | 1,587 | 1,152 | 574 |

**Actual** private ASGI route: 48 distinct GLB sources (18,146,447 request bytes)
rendered in 1.305s; 48 mixed instances (18,116,361 bytes) rendered in 1.854s.
Both returned all three complete PNGs. Six near-1M mixed requests at once
gave one successful image in 1.672s and five controlled retryable 503s.
A new mixed request recovered in 1.074s; both health checks returned 200.
The ASGI process HWM, including the concurrent synthetic clients, was
803.88MiB; this is not a Docker cgroup memory or sustained throughput
guarantee. 49/96 continued to reject. Hardware, source repetition, fixture
textures and network/database costs can profoundly alter these timings.

Raw evidence:
- [48 private contract/300k](../performance/fab-48-candidate-contract-20261231.json)
- [48 near-1M native/private contract](../performance/fab-48-candidate-near-1m-20261231.json)

## Persistent display LOD original authority and security

Targeted private Render boundary/display LOD regressions: 23 passed at the
initial extended local candidate. Existing unauthenticated routes remain 401,
including lod-build; 48 multipart files validated, 49 parts explicitly reject.
The 48-descriptor request schema accepts the allowed count but does not bypass
the authoritative original geometry ceiling. A real 500k source builds a
verified persistent LOD via the private route. Twenty placements (10M
logical original faces) reject both when uploaded as the original and
when supplied with its actual marked LOD and authenticated descriptor.
Six placements (3M original) still produce genuine PNG, preserve the
original count, use bounded proxy geometry and correctly reject precise
export of the derivative. This validates that preview optimization and
count expansion cannot waive original model budgets. No 10M original scene
or 96-instance contract is enabled.

## Release gate

Candidate 48 may proceed to coordinated feature CI. No main merge based on
this single worker. API/Frontend single effective capability, 49 rejection,
current schema, docs and UX copy; true isolated PG/MinIO/Render and browser
assembly/save/reopen plus exact operations; multi-pod target-image capacity,
cache and fault recovery; and formal company deployment validation are
all separate gates. See [capacity tool](fab-capacity-probe.md).

## Complete local Render regression

Final 48 candidate: **425 passed, zero skipped, 63.12s** in the isolated
Linux native environment (full repository pytest, not just the benchmark).
The fourth count boundary (rig references 48 accepted / 49 rejected by
private protocol) is explicitly tested. `python -m ruff check src tests`
and benchmark-specific Ruff passed, along with `git diff --check`; the
single AA CI import formatting issue was corrected without changing the test's
behavior. The regression and private benchmark still do not enable the
public API effective capacity or claim production deployment.
