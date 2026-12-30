# Native browser motion regression fixture

Test-only, generated asymmetric GLB and URDF boxes. It translates the browser
frame payload into a genuine private ASGI Render request, returns only PNGs
and camera metadata. The control flow does not require a company credential,
object store, or provider and does not prove those integrations.

From the Render repository, using its existing test environment:

```bash
WORKSHOP_MOTION_FIXTURE=1 WORKSHOP_ENV=development \
WORKSHOP_INTERNAL_API_KEY=local-editor-motion-fixture-key-123456 \
PYTHONPATH=src:tests python -m uvicorn editor_motion_browser_bridge:app \
  --host 127.0.0.1 --port 18731
```

From the frontend repository:

```bash
WORKSHOP_MOTION_RENDER_FIXTURE=http://127.0.0.1:18731 \
WORKSHOP_MOTION_EVIDENCE=./motion-evidence \
WORKSHOP_MOTION_DETAIL=1 \
node tests/e2e/workshop-editor-motion.test.mjs
```

Use an existing Chromium install or set WORKSHOP_CHROMIUM as for other browser
tests. The test opens a fresh browser, checks real pointer gestures, native
pixel-marker signs, three changed intermediate raster samples, no pointermove
network requests, a retained temporary frame during delayed responses,
one decoded authoritative release frame, independent background layer,
cancellation, and stale viewport resize fencing. Stop the fixture after use.
Do not deploy it, expose a non-loopback bind, or reuse it as a production API.
