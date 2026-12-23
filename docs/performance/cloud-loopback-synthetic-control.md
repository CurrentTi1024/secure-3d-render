# Independent cloud Linux synthetic localhost control (2026-12-23)

Only generated pseudo-random bytes; no model, user/company files, credentials, raw digests, or packet capture. Independent cloud executor: Linux 6.18.64 x86_64, AMD EPYC 9V74, 9 visible logical CPUs / affinity, about 9.7 GiB RAM, Python 3.12.16. Uvicorn and h11 were already available. No Docker, podman, nerdctl, Docker socket, or mounted/writable cgroup controller; the environment cannot enforce the four-Pod 1 CPU / 2 GiB deployment limits.

The standalone script and exact report are retained alongside this note. Sender and server independently regenerate the same 31,444,685 pseudorandom bytes, seed 20261223, no payload logging. Each request uses a fresh local TCP HTTPConnection, checks the SHA256 of the exact immutable transmitted object and the receiver's incremental SHA256 and direct bytes. A mismatch would report only first differing canonical 64 KiB block offsets and stop further sends.

| Protocol | Offered load | Successful / attempted | Elapsed | Success P95 | Client CPU / RSS high-water | Server lifetime CPU / RSS high-water |
|---|---:|---:|---:|---:|---|---|
| stdlib raw HTTP | 2 RPS | 300/300 | 149.573s | 87.8ms | 9.992 core-s / 82.125 MiB | 15.755 core-s / 76.637 MiB |
| Uvicorn h11 ASGI | 2 RPS | 300/300 | 149.591s | 100.0ms | 8.724 core-s / 112.367 MiB | 19.012 core-s / 113.711 MiB |

All 600 checks passed; zero mismatching offsets or failures. Each phase's independent server child was terminated and joined, no remaining test processes. Localhost on a different cloud host is not the same path as the user's Docker/WSL system, nor a native Render workload. This is an independent negative reproduction, not proof of the local corruption origin or cloud/production capacity/SLA.

Artifact SHA256 (files, not synthetic body):
- script: `da8c5a4a31b095853a854bf521d687bcfc93682d231a168e36f850c997971e52`
- report: `e0f0b141850d4d828692cdcec316a24a7b1a72ac3641dd7b281e7ce7f5d83cf9`
