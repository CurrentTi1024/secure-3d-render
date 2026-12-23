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

## Second independent isolation: Linux localhost inside one container

An independent actual Render workload from Linux sibling sender to
Docker-private network also reproduced a same-length body integrity
mismatch (Phase1 seq165, Pod2 dual-arm frame, 31,444,685 bytes; strict
cache audit12/12, no extra), so Windows published forwarding was
not necessary. The next pure echo diagnostic removed even that
bridge and Windows client.

Probe commit `0c9f8f09be9bc5b0e0a28579747c84176b2f35a3` adds
independent SHA256, BLAKE2b, CRC32 and direct byte comparison; all four
are checked at each observed boundary, no raw hashes or bytes retained.
Seven injected fragmentation/bad-block controls passed (0.22s).
One Linux Docker container with network-none (no published ports or
Docker sibling bridge), 2CPU/2GiB; separate server and client
processes communicate over 127.0.0.1 TCP. Same 31,444,666-byte
high-entropy deterministic seed 20261223, fresh connections, planned
300 requests per protocol at aggregate2RPS, stop at first anomaly.

**Actual 40 observed, 39 pass, 1 mismatch and stop (exit1).**
Raw standard-library HTTP reader failure seq38 (0.223s), not h11/ASGI:

| Boundary | Bytes | SHA256 | BLAKE2b | CRC32 | Direct bytes |
|---|---:|---|---|---|---|
| Sender immediately before stdlib send | 31,444,666 | match | match | match | match |
| Raw HTTP receiver localhost | 31,444,666 | mismatch | mismatch | mismatch | mismatch |

Sender-provided SHA header also matched receiver's independent
synthetic expected SHA. First differing zero-based 4KiB block
6913 (offset 28,315,648). 19 raw HTTP successful, 20 h11 successful;
one raw HTTP failed. The pure sibling control phase was deliberately
not run following stop-on-first-mismatch. Exact owned container
and network label inventories empty after cleanup; no kernel,
system or network changes, no model files, native render, cache,
multipart or credentials involved.

[Actual same-container result](verification/transport-echo-20261223/linux-same-container-loopback.json).

**Interpretation:** Docker published port, Windows sender, sibling
bridge, h11, ASGI, multipart and native geometry are not necessary
for this mismatch. Verified bytes in the Linux sender differ from
the bytes observed by the raw Python HTTP receiver on localhost
TCP inside the same Docker/WSL Linux environment. Separate digest
implementations plus direct byte comparison agree; this rules out
a mere SHA reporting error in the probe. It does not establish
which Linux/runtime/socket/buffer/virtualization/hardware component
caused the alteration. Further approved non-invasive controls can
compare raw `socket.recv_into`, Unix-domain socket/pipe, in-memory
copy, or independent Linux environment. No unsupported hardware
diagnosis, no suppression of genuine failed requests; retain
strict integrity and bounded retry, and the production capacity
gate remains open.

### Bounded non-network negative control

Actual separate 1CPU/2GiB Linux container network-none, exact
`66bd1348906aabd49621a5c3e3ce16a636f50415` probe. 100 rounds forced
in-process copy of the same 31,444,666-byte immutable synthetic
expected input (distinct copy, not an alias), checking source
before and after, copy SHA256/BLAKE2b/CRC32/direct bytes.
Then 100 rounds parent-to-independently spawned child through an
anonymous OS pipe (os.write/os.read), child independently regenerates
the same high-entropy data and compares all four, parent verifies
source before and after and exact sent byte count. Capped at
2 rounds/s; stop on first anomaly. No TCP, no model, no additional
memory stress or system settings.

**200/200 exact, 100/100 copy and 100/100 pipe; child exit0,
container cleaned and exact label query empty.**
[Numeric control evidence](verification/transport-echo-20261223/linux-nonnetwork-control.json).

These negative controls alongside the reproduced same-container TCP
raw HTTP mismatch narrow the observed phenomenon toward the TCP/socket
transfer path in this specific environment; they do not prove general
memory/hardware health, exact kernel/virtualization implementation cause,
or production network reliability. No system adjustments recommended
based on these bounded controls alone.
