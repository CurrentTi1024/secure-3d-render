# V2.4 render contract verification

The private health endpoint reports actual OpenGL capability after a real warm
render: llvmpipe, software, gpu, or unknown. CPU requires OSMesa/llvmpipe;
explicit GPU fails startup on software or unknown capability. Auto reports
observed capability, not the requested mode. GPU performance is not certified.

Production configuration: CPU process uses one native executor and one
admitted compute request by default. Configure startupProbe for warmup
(GET /health, 5s period, 12 failures), readinessProbe (GET /health,
5s period, 2 failures), livenessProbe (GET /health, 10s period, 3 failures),
and terminationGracePeriodSeconds=30. A healthy busy request remains ready
until the 120s native stall watchdog; new admission then rejects. API compute
timeout 90s releases no native permit until the future truly ends. Docker
opts into hard exit only if native shutdown cannot drain in 10s; the process
supervisor must restart it. The explicit uvicorn graceful shutdown deadline
is 15s. Never kill a running native thread directly. Docker healthcheck
alone does not restart a container; production Kubernetes/external supervisor
is required. Egress is separately bounded (2 slots, 30s send deadline).

Local verification: real Windows renderer tests plus controlled faults.
Linux and realistic throughput, GPU, and target cluster resource bounds require
separate evidence from the end-to-end acceptance runner.
