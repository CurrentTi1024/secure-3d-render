# V2.4 optional shared display proxy cache

This integrated module is optional and disabled by default; these local experiments do not constitute formal production deployment acceptance. It keeps all original authoritative inputs, native articulation, exact pick/measure and source storage unchanged. It reduces repeated CPU decimation when requests land on different Render Pods. It does **not** remove the API→Render original payload transport or source-statistics preflight cost. No browser endpoint, no AI worker work, no user model history.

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

- Dedicated bucket name `workshop-render-proxy-<environment>`; **not** the application's source/assets bucket. Bucket private, encrypted at rest and TLS in transit. Administratively provision lifecycle expiry (e.g. 7 days) and storage quota; cache has no ListBucket/delete/global source permissions. MinIO principal may only `s3:GetObject` and `s3:PutObject` on `arn:aws:s3:::<bucket>/display-proxy/v1/*`. Region configured explicitly, no discovery or bucket creation by renderer. No public anonymous access. The synthetic-only independent MinIO benchmark first used its own root credential, then tested actual prefix-restricted STS session credentials; neither is company production policy acceptance.
- Object path `display-proxy/v1/{HMAC_SHA256(secret,algorithm_version || workspace_UUID_bytes || source_SHA256 || cap)}.glb`; source path/name/raw workspace UUID/user never stored in object path, metadata, or logs. HMAC key is a common 32-byte random secret injected securely into Render pods. Per-object metadata contains keyed integrity MAC over object key + SHA256 bytes; key rotation yields misses and old entries expire. The private `frame`, `preview-views` and legacy `preview-six` option `cacheScope` must be a canonical non-nil lowercase workspace UUID injected from the authorized backend principal, never trusted from browser JSON. All models in a request, including Robot Library, use that workspace namespace. Missing/malformed scope disables both local derivative/source-stat and persistent cache reuse; the render still works on cold geometry. Identical source bytes in different workspaces cannot hit each other's derivative. No cross-team content-sharing optimization. General shared resource/LRU eviction contention remains; pre-existing URDF 7z normalization single-entry cache is separately keyed by source bytes and is not part of the scoped static derivative cache.
- Cache read ≤24 MiB; content length, HMAC and decoded GLB structural limits/triangle count/texture limit/original bounding envelope all validated before use. Corrupt/missing/oversize entry treated as miss, recalculated only in display-only path. Existing process LRU still ≤24 MiB/6 entries. Raw original payload remains ≤32 MiB/model and ≤64 MiB/request.
- One daemon I/O slot per Render process, no queue or multipart parallelism; request wait ≤750 ms on a read, socket connect/read timeout 0.5/0.75s, no retries; timeout opens 10s cooldown and cold rendering fallback. A stalled background operation can hold its one bounded bytes object until transport unwinds but no further I/O can accumulate. Write is asynchronous best effort; clients see normal render results if cache unavailable. This does not deduplicate a simultaneous cross-Pod cold miss. A deployment-level prewarm can reduce first-open latency separately, without placing decimation into AI generation workers.

## Enablement (disabled by default)

Set the following only after creating scoped credentials/bucket/lifecycle and approved internal TLS endpoint; keep secrets out of code and logs. TLS is mandatory (certificate and hostname verification, TLS >=1.2), using system trust or optional `RENDER_PROXY_CACHE_CA_FILE` mounted approved CA PEM. Plaintext requires both `RENDER_PROXY_CACHE_DISPOSABLE_TEST=1` and `RENDER_PROXY_CACHE_INSECURE_LOCAL=1`, with hostname exactly localhost, 127.0.0.1 or `wk-proxy-minio-<12 lowercase hex>` synthetic Docker hostname; optional CA cannot be combined with plaintext. Never set these test flags in production. Invalid configuration disables optional cache and emits a sanitized warning. No automatic creation of buckets or policies.

```text
RENDER_PROXY_CACHE_ENABLED=1
RENDER_PROXY_CACHE_ENDPOINT=<internal-host:port>
RENDER_PROXY_CACHE_BUCKET=workshop-render-proxy-prod
RENDER_PROXY_CACHE_ACCESS_KEY=<scoped-secret>
RENDER_PROXY_CACHE_SECRET_KEY=<scoped-secret>
RENDER_PROXY_CACHE_SESSION_TOKEN=<optional scoped temporary credential token>
RENDER_PROXY_CACHE_HMAC_HEX=<64 hex characters>
RENDER_PROXY_CACHE_REGION=us-east-1
RENDER_PROXY_CACHE_CA_FILE=<optional trusted internal CA PEM path>
```

Run `python -m pytest -q` and `python benchmarks/v23_shared_cache.py --tls --scoped` (benchmark-only dependency boto3) after building local tag `workshop-render:v23-shared-proxy-local`. The Docker benchmark creates/runs/deletes a unique private network, independent MinIO and fresh 1CPU/1GiB render containers; it uses synthetic meshes only. The RC checkout and its PostgreSQL/MinIO are untouched. Production admission remains one inflight operation per Render container.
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
## TLS hardening rerun

The follow-up image `sha256:68bfb6bd9534f7508fd40f5de72ac21cae2583cab1612ab570ceb9d31cf3bd4e` (342,516,178 bytes, UID:GID 10001:10001) ran the identical synthetic workload with an independent disposable MinIO using a generated certificate with SAN matching its exact Docker hostname and 127.0.0.1, mounted CA certificate only into Render. No private key mounted into Render. Actual 1CPU/1GiB results: cold 7.352s / 451.3MiB cgroup; fresh shared hit 1.580s / 425.8MiB; corrupt fallback 8.490s; credential failure 7.989s; offline 7.529s; alternate Docker alias with mismatched TLS hostname 7.840s. All 200/code0 valid PNG, matching face counts, no OOM. Wrong hostname specifically missed the otherwise available cache, proving certificate hostname verification. All isolated containers/network removed. 116 pytest and Ruff passed, including invalid/malformed CA/secret/endpoint and disposable flag/host allowlist.

The company IAM policy and team-scope integration remain opt-in deployment gates. The MinIO admin CLI was not available in existing image; Docker Hub mirror returned 403, Quay 401, official CLI checksum download 410. A separate actual MinIO STS 900-second temporary session credential with inline GetObject/PutObject policy restricted to the cache prefix succeeded on cache object read/write; ListBucket, existing non-prefix original-object read and non-prefix write all returned AccessDenied. Production credentials must be separately provisioned, not minted by Render; optional session token is static configuration and expires safely to cold fallback, rotate by updating secret and restarting Pod or add an approved refresh integration. Root synthetic fixture is not a company policy check.
Final `--tls --scoped` rerun used actual scoped STS credentials injected into every Render Pod (except intentional invalid credentials), rather than root credentials. Fresh cold 8.866s/8.706 core-s/451.4MiB cgroup; fresh shared hit 2.770s/2.448 core-s/460.7MiB; corrupt 9.672s; permission 7.638s; offline 7.800s; wrong hostname 8.464s. All six HTTP200/code0 valid PNG, 1,996,570→983,040 faces, no OOM and all local test containers/network removed. Higher wall time variability is measured local host contention, not a target SLA. Raw transport unchanged. Actual scoped session denied ListBucket and existing original key Get/Put before rendering; positive Render cache Get/Put succeeded with exactly two persisted derivatives. Final image `sha256:f344af79a003df5f5197a92b220ede5873980fd12703fcd426b6acd049c7db92` (342,516,204 bytes), nonroot UID 10001. Full regression 116 passed (10.79s), Ruff and git diff-check clean. The experiment can be integrated default-off into a candidate without changing public endpoints; production activation still requires the backend authenticated scope integration and company MinIO deployment policy acceptance.
## Final workspace scope validation

Private Render display option `cacheScope` is backend-injected canonical non-nil UUID; no browser passthrough. Both static source-stat and derivative process caches partition by the same 16-byte scope (bounded aggregate LRU); persistent HMAC key uses a new scoped algorithm version. No scope or invalid scope means no cache read/write; exact geometry behavior unaffected. Older unscoped benchmark numbers are historical for the corresponding commit; updated `v23_lod_capacity.py` supplies one synthetic UUID, also inherited by shared-body soak benchmark.

Final actual TLS + prefix-scoped STS 1CPU/1GiB image `sha256:2d080c858b4fae27ccab14d8ac103ac6a0d8aac7f4253bfd9c99d62252b8d3ad` (342,516,457 bytes) used identical original 1,996,570 triangles / 35,973,452 bytes and rendered 983,040 triangles. Same workspace fresh cold 7.802s/7.808 core-s/474.3MiB cgroup; fresh same-workspace shared hit 1.613s/1.600 core-s/425.1MiB; second workspace with identical input bytes fresh cold 7.825s/7.794 core-s/451.5MiB; created two **additional** independent signed objects (total four). Corrupt/permission/offline/wrong-host fallbacks 7.707/9.041/9.857/8.897s. All seven HTTP200/code0 valid PNG, no OOM, original source-key read/write/ListBucket denied by actual scoped credential. This demonstrates content-hit separation, not complete elimination of contention timing. 124 local pytest regressions passed; Ruff clean. Keep the optional shared service disabled until approved company configuration, authenticated backend scope integration and residual pre-existing 7z cache policy are resolved.