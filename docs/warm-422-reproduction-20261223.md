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

## Two-Pod shared-cache diagnostic plan (executed below)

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

## Two-Pod actual replay outcome (2026-12-23)

Candidate `a46d3e93c5d906329621b792c585781b4b235f64` loaded committed Render
source read-only into the original pinned Linux runtime image. Strict audit
runner `03fb12ce26a1b52977f9bfbe01dcab44ea797338`. Two isolated Render
workers, each 1 CPU / 2 GiB, one in-flight worker; disposable TLS MinIO/STS
scope cache. Source and vendor archive hashes exactly matched the original
run; no company inputs.

- Exit 0; **32/32** real HTTP 200/code0 with expected triangle counts:
  12 prewarm requests, 8 exact prior failure poses/actions, 12 forced
  cross-worker eviction/reuse requests. No 422, transport failure, or
  geometry-evidence error.
- Prewarm elapsed 54.734s. Both strict audits: exactly 12 allowed,
  12 HMAC/GLB/STS verified, 0 missing, 0 unknown, 0 unexpectedly observed
  source/cap. No audit guard relaxed.
- All 32 selected cap traces used exact known source face count 999,698
  and caps: 702,587 (arm/gripper), 446,102 (dual arm/gripper),
  212,593 (dog). Seven local hits, 13 shared hits, 12 shared misses,
  12 put attempts.
- Peak cgroup 782.2 MiB (Pod 1), 739.5 MiB (Pod 2); no OOM or
  memory-limit events. This sequential bounded test is not a throughput
  or concurrent-load benchmark.
- All three containers, one network, one volume removed; private
  credential temp directory removed; independently queried exact-label
  inventory empty.

[Sanitized summary](verification/warm-422-replay-20261223/two-pod-summary.json),
[requests](verification/warm-422-replay-20261223/two-pod-requests.json),
[worker traces](verification/warm-422-replay-20261223/two-pod-traces.json).

**Conclusion:** the independently demonstrated cache fault fixes are
validated on the candidate, and the specific failing case inputs work
under controlled TLS/STS shared-cache reuse. The original rare 4/2100
business 422s and 14-versus-12 object audit discrepancy remain
unexplained; this short passing diagnostic does not replace an
instrumented long concurrent soak. Retain the original failed release
gate until further actual evidence warrants closure.

## Final full Linux regression

Exact source/evidence commit `fc93dd6793cb4a69920a14380e1eb56ef4f8def9`,
same production source as `b0270f365934b86d696dc9514619fd5a142d50ec`.
Original local pinned Linux image, candidate repository mounted read-only,
offline network-none, 1 CPU and 2 GiB memory. The production runtime
contained no pytest; pure Python pytest/httpx dependencies from the
pinned existing local cache were copied into an isolated read-only
mount (no platform-native binaries or replacement production packages).
First setup found the pytest `py.py` compatibility shim missing; adding
that test-only shim resolved the tooling issue. The actual complete
`pytest -q -p no:cacheprovider tests` run: **128 passed in 8.25s,
exit 0**, native geometry/render, private transport, 7z, shared-cache,
and boundary tests included. Ruff passed. Labelled test container and
copied isolated dependencies verified removed. No further production
code changes after this regression.

Recommended follow-up before declaring the original shared-cache
incident resolved: use the strict audit runner and worker diagnostics
on a fresh bounded 30-minute warm mixed-vendor run with the same four
1 CPU/2 GiB workers, 12 scoped derivative keys and rate profile;
capture safe per-request cap/count and failure stage plus every key
classification before cleanup. Preserve the historical failed run
regardless of outcome. Do not start the 4h run or claim final target
deployment capacity until this gate is accepted.
