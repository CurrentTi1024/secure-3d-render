# Synthetic transport isolation — reproduced byte mismatch upstream of h11

## Why this test

Third actual diagnostic Render soak stopped on seq200559 (dual-arm
six view), sender-signed HTTP body vs raw ASGI body SHA mismatch at
the same length 31,444,666 bytes. The integrity guard rejected before
compute; other 870 body checks and strict 12-key cache audit passed.
This independent test removes all native geometry, VTK, multipart,
ZIP, MinIO and application/cache processing. It does not deploy or
modify network/kernel settings.

## Actual controlled probe

Probe code `22f2b6b3ffdc8cd9e9c2f89d023150da259835c4`.
Exact high-entropy deterministic Python `random.Random(20261223).randbytes`
31,444,666-byte payload; fresh stdlib HTTPConnection each request,
same immutable bytes and sender SHA header; instrument
`HTTPConnection.send` immediately before the socket send. Receiver
checks expected payload/hash independently. A simple raw HTTP reader
and Uvicorn custom H11Protocol listener run side by side. The latter
observes asyncio socket-delivered `data_received` bytes *before*
calling the original h11 parser, then independently hashes final
ASGI body. Only safe booleans/lengths and first differing 4KiB block
index retained. No body or byte values captured.

Local Windows host and original Linux Docker runtime, 1 CPU/2 GiB
server, private labelled network, published 127.0.0.1 ports. No
native rendering or company input.

| Path | Requests | Result |
|---|---:|---|
| Windows localhost, raw and h11 | 8 | 8/8 exact |
| Windows → Docker published loopback, raw and h11 smoke | 8 | 8/8 exact |
| Linux sibling direct private network, raw and h11 smoke | 8 | 8/8 exact |
| Windows → Docker published, planned 300+300 at 2 requests/s | 75 observed | 74 exact, 1 mismatch; stopped |

Last diagnostic failure on fresh h11 connection, seq73 (0.360s):
sender bytes 31,444,666, match true; received SHA header matches
independent expected hash; Linux raw socket input bytes 31,444,666,
match false, first bad block 6269; h11 ASGI payload same length,
match false, identical first bad block 6269. This zero-based
4KiB block begins at offset 25,677,824 (no byte values retained).
38 standalone raw HTTP requests succeeded, 36 h11 succeeded and
one failed. Scheduler stopped on the first anomaly (one bounded
in-flight request drained). Exact owned server/sibling containers
and private network cleaned; final label queries empty. No retry
or bypass of the detection.

## Interpretation

The mismatch is reproducible without Render, multipart, ZIP, cache
or native geometry. Sender-buffer verification succeeds and the
receiver already observes altered bytes before h11 processing.
The ASGI body matches the location of that raw mismatch. This
strongly locates the failure on the sender-to-Linux raw receive
boundary, not in the h11 parser or application. It does **not**
identify which host/TCP/Docker/WSL/virtualization/software/hardware
component on that boundary caused the altered bytes. The tiny
control samples cannot establish direct-network or Windows-only
reliability, nor justify a production deployment environment claim.

The independent ingress integrity guard and one bounded private
API retry after unambiguous precompute rejection are necessary
defenses; do not classify a failed first offered request as a
success. The original failed long-soak gates remain recorded.
No kernel changes or unverified hardware conclusions. Future
approved diagnostics can run longer direct sibling and Windows
control paths, compare actual raw socket recv with alternate
environment/host, and independently measure first bad block
signatures. Keep model/cache quality guards unchanged.

[Windows control](verification/transport-echo-20261223/windows-smoke.json),
[published smoke](verification/transport-echo-20261223/published-smoke.json),
[sibling direct smoke](verification/transport-echo-20261223/sibling-smoke.json),
[actual stopped published run](verification/transport-echo-20261223/published.json).
