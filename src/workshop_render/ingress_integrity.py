"""Private multipart completeness and optional caller-asserted byte integrity."""

import asyncio
import hashlib
import logging
import os
import re
import secrets

from .errors import InvalidInput

# Uvicorn configures its service logger, not the root logger. Route opt-in
# diagnostic records through that configured handler so successful checks
# are observable on the actual Linux HTTP server, not only in test caplog.
LOG = logging.getLogger("uvicorn.error")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
DECIMAL = re.compile(r"[1-9][0-9]{0,7}\Z")
DIAGNOSTIC_SEQUENCE = re.compile(r"(?:0|[1-9][0-9]{0,8})\Z")


class AssetIntegrityError(Exception):
    "The authenticated caller's asserted bytes do not match the received payload."


def _manifest(headers, max_bytes):
    lengths = headers.getlist("x-render-asset-bytes")
    hashes = headers.getlist("x-render-asset-sha256")
    if not lengths and not hashes:
        if os.getenv("RENDER_REQUIRE_ASSET_INTEGRITY") == "1":
            raise InvalidInput("Asset integrity assertions required")
        return None, None
    if (
        len(lengths) != 1
        or len(hashes) != 1
        or not DECIMAL.fullmatch(lengths[0])
        or not SHA256.fullmatch(hashes[0])
    ):
        raise InvalidInput("Invalid asset integrity assertions")
    length = int(lengths[0])
    if not 0 < length <= max_bytes:
        raise InvalidInput("Invalid asset integrity assertions")
    return length, hashes[0]


def _diagnostic_sequence(headers):
    if os.getenv("RENDER_INGRESS_DIAGNOSTICS") != "1":
        return None
    seqs = headers.getlist("x-render-diagnostic-sequence")
    if not seqs:
        return None
    if len(seqs) != 1 or not DIAGNOSTIC_SEQUENCE.fullmatch(seqs[0]):
        raise InvalidInput("Invalid diagnostic sequence")
    return int(seqs[0])


class BodyDiagnostic:
    """Streaming hash for opted-in synthetic diagnostics; no body retention."""

    def __init__(self, expected, action, sequence, declared):
        self.expected = expected
        self.action = action
        self.sequence = sequence
        self.declared = declared
        self.digest = hashlib.sha256()

    def update(self, chunk):
        self.digest.update(chunk)

    def finish(self, received):
        match = secrets.compare_digest(self.digest.hexdigest(), self.expected)
        LOG.log(
            logging.INFO if match else logging.WARNING,
            "render_ingress_body action=%s diagnostic_sequence=%d "
            "declared_bytes=%d actual_bytes=%d body_hash_match=%s",
            self.action,
            self.sequence,
            self.declared,
            received,
            match,
        )
        if not match:
            raise AssetIntegrityError


def body_diagnostic(headers, action, declared):
    if os.getenv("RENDER_INGRESS_DIAGNOSTICS") != "1":
        return None
    sequence = _diagnostic_sequence(headers)
    hashes = headers.getlist("x-render-diagnostic-body-sha256")
    if not hashes:
        return None
    if len(hashes) != 1 or not SHA256.fullmatch(hashes[0]) or sequence is None:
        raise InvalidInput("Invalid diagnostic body integrity assertion")
    return BodyDiagnostic(hashes[0], action, sequence, declared)


async def read_asset(file, *, max_bytes, action, part_index, request_headers):
    # Starlette records the number of parsed bytes separately from the spool
    # read. A short read must never silently become a new asset/cache identity.
    if type(file.size) is not int or not 0 < file.size <= max_bytes:
        raise InvalidInput("Invalid asset size")
    expected_size, expected_sha = _manifest(file.headers, max_bytes)
    data = await file.read(max_bytes + 1)
    actual_size = len(data)
    spool_match = actual_size == file.size
    length_match = None if expected_size is None else actual_size == expected_size
    hash_match = None
    if expected_sha is not None and type(data) is bytes and 0 < actual_size <= max_bytes:
        # Hash in a worker thread; don't block health/readiness while verifying
        # a large upload. The caller admission/body limits bound work and bytes.
        actual_sha = (await asyncio.to_thread(hashlib.sha256, data)).hexdigest()
        hash_match = secrets.compare_digest(actual_sha, expected_sha)
    valid = (
        type(data) is bytes
        and 0 < actual_size <= max_bytes
        and spool_match
        and length_match is not False
        and hash_match is not False
    )
    diagnostic = os.getenv("RENDER_INGRESS_DIAGNOSTICS") == "1"
    if diagnostic or not valid:
        # No file names, workspace IDs, digest values, tokens or request body.
        # Sequence is numeric synthetic diagnostic input only, opt-in.
        LOG.log(
            logging.INFO if valid else logging.WARNING,
            "render_ingress action=%s part_index=%d diagnostic_sequence=%s "
            "expected_bytes=%s parsed_bytes=%d actual_bytes=%d "
            "length_match=%s spool_match=%s hash_match=%s",
            action,
            part_index,
            _diagnostic_sequence(request_headers),
            expected_size,
            file.size,
            actual_size,
            length_match,
            spool_match,
            hash_match,
        )
    if not valid:
        raise AssetIntegrityError
    return data
