# Independent GLB dense 100k candidate (not production)

Base: Render study 441677b. Default feature remains disabled; standard enabled
profile remains 10,000 source triangles and 100,000 output triangles. Explicit
server-only \`GLB_SURFACE_EDIT_PROFILE=dense-100k\` (with \`GLB_SURFACE_EDIT=1\`) is
a candidate for static surface removal, with 100,000 source, 150,000 output and
4,000 crossing triangles. Unknown profile disables routes; requests cannot
select or raise the limits. The existing API/FE integration is 10k only and
must remain unchanged until synchronized cross-repo acceptance. All replicas
must share the same profile. No solid Boolean or browser GLB access.

Defense-in-depth: strict semantic integer glTF references and declared buffer
ranges, parent verifies output files with pinned directory descriptor and no
symlink/hardlink/FIFO, bounded minimal RGB/RGBA PNG framing/CRC/scanlines with
no ancillary metadata, extra compressed streams or trailing bytes. Same-UID
native child can still potentially access parent resources; these checks are
not a sandbox. Before PROD, require separate isolated UID/container with
no mounted service credentials, read-only root, bounded scratch, network
deny, seccomp and deployment-specific load/failure testing. Keep disabled.

Cloud preparation used synthetic fixtures only. Exact prior cloud working
tree was lost on environment reset before commit. The prior run of similar
source reported 55 targeted tests passing; that is not evidence of this
reconstruction. Reconstructed locally in a dedicated Windows worktree; exact
commit and tests will be recorded separately when they complete. No claim
of 100k capacity or production readiness at this stage.
