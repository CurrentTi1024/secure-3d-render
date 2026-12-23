# Warm mixed-vendor Render 422 / shared-cache audit diagnostic

## Scope and release decision

This is an independent diagnostic branch from Render main
`eeba677911ca3eb7cbc12200af890b719453f21e`. The earlier warm 4-Pod
30-minute actual run reported four unexpected business 422 responses and
a final cache audit RuntimeError. It did **not** establish production
acceptance. The following bounded diagnostic does not reproduce the errors;
it must not be treated as a repaired warm soak. The cap and quality gates
remain unchanged (3M original scene, 1M visible, native exact, strict
topology/sample-drift and scope/HMAC guards).

## Original incident

| Phase/sequence | Team/pod | Recipe/action | HTTP/business | Detail |
|---|---|---|---|---|
| 2/24 | 3/1 | fab_arm/frame | 200/422 | Unsupported model or scene |
| 2/309 | 3/2 | dual_arm/preview-six | 200/422 | Unsupported model or scene |
| 2/419 | 4/4 | fab_dog/preview-six | 200/422 | Topology-preserving display reduction could not reach its safe budget |
| 3/117 | 3/2 | dual_arm/frame | 200/422 | Unsupported model or scene |

The earlier runner recorded 12 prewarm keys and 14 objects at the last
segment snapshot. Its allowed-key mapping is the exact (team scope,
source SHA-256, fixed cap) Cartesian set, with cap 702587 for arm/gripper,
446102 for two arms/gripper and 212593 for dog. Audit aborts at the first
unknown key, oversize payload, invalid GLB/HMAC/length, or (separately)
missing all expected writes; it only persists verified-row details after
the full scan. The original report persisted only RuntimeError, not the
safe category or partial evidence. The disposable bucket and signing key
were subsequently destroyed. The additional objects, if the snapshot
was consistent, imply at least two keys outside the 12-key expected
set. The reason is **unresolved**: the recorded requests have constant
source hash and scale; successful geometry counts match expectations,
all 2112 request rows independently group into exactly 12 distinct team/case/source combinations (174–178 calls each); rotation and joint pose are excluded from cap selection, and a cache put
can occur before final scene validation. None of this proves a particular
unexpected key, incorrect source, drift, or corruption.

## Exact bounded replay (2026-12-23, local Windows-hosted Linux Docker)

- Image `workshop-render:v23-mixed-opt-local` (original baseline), actual
  Uvicorn HTTP, 1 CPU and 2 GiB cgroup, isolated network-none container.
- Machine GLB reproduces original SHA-256
  `ecdd56fa08198917bbedcc544fa71fcd20a6f44648196664a3ddb44bf100fe30`:
  18,012,172 bytes, 999,698 faces. Every vendor fixture is checked against
  the original report's SHA-256. No proprietary inputs.
- Four original exact pose/action/team cases, repeated three times with
  cleared local display/stats cache followed by the same local cache hit;
  no shared cache. Native mesh cache follows the normal service behavior.
- **24/24** HTTP 200/code0, exact known original triangles and visible
  <=1,000,000. All have expected approximate flag. No 422 reproduced.
- Cold (n=12): min 3.392s, median 4.415s, max 6.116s.
- Local cache (n=12): min 0.836s, median 1.115s, max 1.602s.
- Cgroup peak 855,023,616 bytes (815.4 MiB); limit 2 GiB. No OOM,
  OOM kill or memory-limit events. CPU usage 70.98s. No multi-pod
  throughput inferred.
- Raw diagnostic rows and cgroup counters:
  [reproduction](verification/warm-422-replay-20261223/reproduction.json),
  [cgroup](verification/warm-422-replay-20261223/cgroup.json).
  Replay harness is `benchmarks/v23_reproduce_warm_422.py`.

## Independently demonstrated fixes

These defects do not establish the cause of the four original 422s.
The malformed local-cache regression and shared restore MemoryError
regression failed on the baseline, then passed after correcting cache
behavior. A replacement accounting regression checks exact byte totals
and unchanged entry count. Decode only recognized format/contract
errors as a miss, discard rejected process-local bytes, and rebuild from
the original source using all existing quality checks. Never cold-retry
a resource/internal failure. Production response shape stays unchanged;
the validation handler records only code-owned function/line and cause
type, not user content, identifiers, credentials or exception text.

Targeted tests: 24/24 in `tests/test_shared_proxy_cache.py`. Full local pinned Windows Python regression: 128/128 in 7.21s with one BLAS/OMP thread; Ruff checks passed. Exact tested code commit: `b0270f365934b86d696dc9514619fd5a142d50ec`. The full unit regression is not a replacement for multi-Pod Linux integration.
The original warm soak failure remains open.

## Next diagnostic gate (not run)

Coordinate with other local load tests. Start two isolated workers with
the same 1 CPU/2 GiB profile and an ephemeral TLS MinIO/STS scoped
derivative bucket; use the actual baseline or an identified instrumented
candidate. Prewarm the affected 3 teams/3 cases, verify persisted
keys and HMAC before replay, then alternate the four exact cases between
workers with identical bytes and controlled interleaving. Record actual
preflight source/native counts, allocated cap, hit/miss/put and safe
error stack stage; verify every persisted object after each bounded
round against its independently derived allowed scope/source/cap and
strict GLB/HMAC. On an unexpected key, persist a safe classification
before cleanup, including which observed cap generated it, without
publishing keys, raw hashes of secret material, or credentials. Stop on
the first anomaly, preserve the sanitized evidence, and clean all
generated resources. Repeat only as needed to prove a cause. If none
reproduce, require a new instrumented warm soak before claiming closure.

Do not broaden the expected key set to make the final audit pass, lower
quality thresholds, enable dense editing, or alter the production
release gate to mask these failures.
