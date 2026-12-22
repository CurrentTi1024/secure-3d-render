# V2.3 optional shared display proxy cache experiment

This is a separate local follow-up branch, not included in the production candidate. It keeps all original authoritative inputs, native articulation, exact pick/measure and source storage unchanged. It reduces repeated CPU decimation when requests land on different Render Pods. It does **not** remove the API→Render original payload transport or source-statistics preflight cost. No browser endpoint, no AI worker work, no user model history.

## Data and trust boundary

```mermaid
flowchart LR
  API[Authenticated API] -->|original GLB private multipart| R1[Render Pod 1]
  API -->|same original GLB| R2[Render Pod 2]
  R1 -->|validated derived display GLB only| C[(Private disposable MinIO bucket)]
  C -->|HMAC + bound validated derivative| R2
  R1 -->|PNG only| API
  R2 -->|PNG only| API
```

- Dedicated bucket name `workshop-render-proxy-<environment>`; **not** the application's source/assets bucket. Bucket private, encrypted at rest and TLS in transit. Administratively provision lifecycle expiry (e.g. 7 days) and storage quota; cache has no ListBucket/delete/global source permissions. MinIO principal may only `s3:GetObject` and `s3:PutObject` on `arn:aws:s3:::<bucket>/display-proxy/v1/*`. Region configured explicitly, no discovery or bucket creation by renderer. No public anonymous access. The disposable benchmark's synthetic-only independent MinIO uses its own root credential, not a production policy acceptance; wrong credentials tested separately.
- Object path `display-proxy/v1/{HMAC_SHA256(secret,algorithm_version || source_SHA256 || cap)}.glb`; source path/name/workspace/user never stored. HMAC key is a common 32-byte random secret injected securely into Render pods. Per-object metadata contains keyed integrity MAC over object key + SHA256 bytes; key rotation yields misses and old entries expire. Identical authorized original bytes can share a display derivative across workspaces; this has no browsing or enumeration path but may produce timing side-channels within authorized renderer callers. If policy requires per-workspace cache isolation, API must supply authenticated scope and include it in the digest (not implemented here).
- Cache read ≤24 MiB; content length, HMAC and decoded GLB structural limits/triangle count/texture limit/original bounding envelope all validated before use. Corrupt/missing/oversize entry treated as miss, recalculated only in display-only path. Existing process LRU still ≤24 MiB/6 entries. Raw original payload remains ≤32 MiB/model and ≤64 MiB/request.
- One daemon I/O slot per Render process, no queue or multipart parallelism; request wait ≤750 ms on a read, socket connect/read timeout 0.5/0.75s, no retries; timeout opens 10s cooldown and cold rendering fallback. A stalled background operation can hold its one bounded bytes object until transport unwinds but no further I/O can accumulate. Write is asynchronous best effort; clients see normal render results if cache unavailable. This does not deduplicate a simultaneous cross-Pod cold miss. A deployment-level prewarm can reduce first-open latency separately, without placing decimation into AI generation workers.

## Enablement (disabled by default)

Set the following only after creating scoped credentials/bucket/lifecycle and approved internal TLS endpoint; keep secrets out of code and logs. `RENDER_PROXY_CACHE_INSECURE_LOCAL=1` only in disposable loopback/Docker-network tests, never PROD. Invalid configuration disables optional cache and emits a sanitized warning. No automatic creation of buckets or policies.

```text
RENDER_PROXY_CACHE_ENABLED=1
RENDER_PROXY_CACHE_ENDPOINT=<internal-host:port>
RENDER_PROXY_CACHE_BUCKET=workshop-render-proxy-prod
RENDER_PROXY_CACHE_ACCESS_KEY=<scoped-secret>
RENDER_PROXY_CACHE_SECRET_KEY=<scoped-secret>
RENDER_PROXY_CACHE_HMAC_HEX=<64 hex characters>
RENDER_PROXY_CACHE_REGION=us-east-1
```

Run `python -m pytest -q` and `python benchmarks/v23_shared_cache.py` after building local tag `workshop-render:v23-shared-proxy-local`. The Docker benchmark creates/runs/deletes a unique private network, independent MinIO and fresh 1CPU/1GiB render containers; it uses synthetic meshes only. The RC checkout and its PostgreSQL/MinIO are untouched. Production admission remains one inflight operation per Render container.
## Actual local results (2026-12-23)

Windows i5-12400F Docker Desktop Linux, Mesa llvmpipe/VTK 9.7.3, fresh independent 1CPU/1GiB containers, read-only filesystem, non-root UID 10001. Built actual image `sha256:9553c00dd3040333e7ee425ce5a76737c2a949112e5c3c00cad1f5532fda3c9d` (342,515,840 bytes). Synthetic two distinct static GLBs, original 1,996,570 faces, display 983,040 faces, 35,973,452 original bytes; HTTP multipart 35,974,039 bytes each request. Two independently persisted derivatives 8,865,184 and 8,865,208 bytes.

| Fresh Pod scenario | HTTP/business | wall seconds | core-s | cgroup peak MiB | process RSS HWM MiB |
|---|---|---:|---:|---:|---:|
| Cold cache | 200/0 | 7.681 | 7.690 | 474.6 | 674.0 |
| Cross-Pod shared hit | 200/0 | 1.809 | 1.812 | 424.7 | 623.0 |
| Corrupt signed metadata/body fallback | 200/0 | 7.696 | 7.694 | 465.1 | 666.9 |
| Wrong MinIO credentials fallback | 200/0 | 7.715 | 7.738 | 450.9 | 652.9 |
| Offline endpoint fallback | 200/0 | 7.620 | 7.591 | 451.3 | 652.3 |

All rendered valid PNGs with matching original/display triangle counts, no OOM; all five Render workers and independent MinIO/network disposed after test. Fresh shared-hit latency/CPU cost about 76.5% lower than cold, not the same as same-Pod warm latency and not a production throughput SLO. Raw bytes are still sent each time; shared cache adds ~16.9 MiB remote derivative traffic on fresh Pod. Remote object lifecycle/quota and least privilege policy must be validated on company MinIO before enabling. 107 pytest regressions passed, Ruff passed; dedicated tests include invalid HMAC, signed invalid geometry, oversized length, permission errors, deadline/cooldown and no queued I/O. No actual multi-tenant data or production object storage touched.