"""Optional private derived-GLB cache; never stores or serves original assets."""

import hashlib
import hmac
import io
import logging
import os
import re
import ssl
import threading
import time
from concurrent.futures import Future, TimeoutError
from functools import lru_cache
from uuid import UUID

LOG = logging.getLogger(__name__)
VERSION = "vtk-decimatepro-9.7.3-bounds-sampled-scoped-v2"
MAX_OBJECT = 24 * 1024**2
GET_WAIT_SECONDS = 0.75
TIMEOUT_COOLDOWN_SECONDS = 10


def validated_scope(value):
    """Only a canonical, non-nil backend workspace UUID enables any cache."""
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        parsed = UUID(value)
        return parsed.bytes if parsed.int != 0 and str(parsed) == value else None
    except ValueError:
        return None


class SharedProxyCache:
    """One bounded I/O operation per process; request timeout never queues work.

    The daemon I/O slot owns any pending object bytes until it completes. If
    the network stalls past the caller deadline, normal cold rendering proceeds;
    further cache work fails soft until that slot is free. Socket timeouts and
    zero retries bound ordinary transport failures independently.
    """

    def __init__(self, client, bucket, secret):
        self.client = client
        self.bucket = bucket
        self.secret = secret
        self._slot = threading.Lock()
        self._skip_until = 0.0

    def key(self, scope, source_digest, cap):
        assert isinstance(scope, bytes) and len(scope) == 16 and any(scope)
        assert len(source_digest) == 32 and 0 < cap <= 1_000_000
        claim = VERSION.encode() + b"\x00" + scope + source_digest + cap.to_bytes(4, "big")
        digest = hmac.new(self.secret, claim, hashlib.sha256).hexdigest()
        return f"display-proxy/v1/{digest}.glb"

    def signature(self, key, raw):
        claim = key.encode("ascii") + b"\x00" + hashlib.sha256(raw).digest()
        return hmac.new(self.secret, claim, hashlib.sha256).hexdigest()

    def _submit(self, fn, *args):
        if time.monotonic() < self._skip_until or not self._slot.acquire(blocking=False):
            return None
        future = Future()

        def run():
            try:
                future.set_result(fn(*args))
            except Exception:
                LOG.debug("Derived cache operation failed")
                future.set_result(None)
            finally:
                self._slot.release()

        try:
            threading.Thread(target=run, name="derived-proxy-cache", daemon=True).start()
        except Exception:
            self._slot.release()
            return None
        return future

    def _read(self, key):
        response = self.client.get_object(self.bucket, key)
        try:
            size = int(response.headers.get("Content-Length", "0"))
            signature = response.headers.get("x-amz-meta-proxy-mac", "")
            if not 28 <= size <= MAX_OBJECT or not re.fullmatch(r"[0-9a-f]{64}", signature):
                return None
            data = bytearray()
            for part in response.stream(256 * 1024, decode_content=False):
                if len(data) + len(part) > size:
                    return None
                data.extend(part)
            if len(data) != size or not hmac.compare_digest(self.signature(key, data), signature):
                return None
            return bytes(data)
        finally:
            response.close()
            response.release_conn()

    def get(self, scope, source_digest, cap):
        future = self._submit(self._read, self.key(scope, source_digest, cap))
        if future is None:
            return None
        try:
            return future.result(timeout=GET_WAIT_SECONDS)
        except TimeoutError:
            self._skip_until = time.monotonic() + TIMEOUT_COOLDOWN_SECONDS
            LOG.debug("Derived cache read deadline exceeded")
            return None

    def _write(self, key, raw):
        self.client.put_object(
            self.bucket, key, io.BytesIO(raw), len(raw),
            content_type="model/gltf-binary",
            metadata={"proxy-mac": self.signature(key, raw)},
            part_size=MAX_OBJECT, num_parallel_uploads=1,
        )

    def put(self, scope, source_digest, cap, raw):
        if 28 <= len(raw) <= MAX_OBJECT:
            self._submit(self._write, self.key(scope, source_digest, cap), raw)


@lru_cache(maxsize=1)
def configured_cache():
    if os.environ.get("RENDER_PROXY_CACHE_ENABLED") != "1":
        return None
    try:
        from minio import Minio
        from urllib3 import PoolManager, Timeout

        endpoint = os.environ["RENDER_PROXY_CACHE_ENDPOINT"]
        bucket = os.environ["RENDER_PROXY_CACHE_BUCKET"]
        secret_hex = os.environ["RENDER_PROXY_CACHE_HMAC_HEX"]
        if (not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", endpoint)
                or not re.fullmatch(r"workshop-render-proxy-[a-z0-9-]{3,40}", bucket)
                or not re.fullmatch(r"[a-fA-F0-9]{64}", secret_hex)):
            raise ValueError("Invalid derived cache configuration")
        host, separator, port = endpoint.partition(":")
        if separator and not 1 <= int(port) <= 65535:
            raise ValueError("Invalid derived cache port")
        secret = bytes.fromhex(secret_hex)
        insecure = os.environ.get("RENDER_PROXY_CACHE_INSECURE_LOCAL") == "1"
        ca_file = os.environ.get("RENDER_PROXY_CACHE_CA_FILE")
        if insecure and (
            os.environ.get("RENDER_PROXY_CACHE_DISPOSABLE_TEST") != "1"
            or ca_file
            or (host not in {"127.0.0.1", "localhost"}
                and not re.fullmatch(r"wk-proxy-minio-[0-9a-f]{12}", host))
        ):
            raise ValueError("Plaintext is limited to explicitly disposable local cache tests")
        tls = ssl.create_default_context(cafile=ca_file) if not insecure else None
        if tls is not None:
            tls.check_hostname = True
            tls.verify_mode = ssl.CERT_REQUIRED
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
        client = Minio(
            endpoint, access_key=os.environ["RENDER_PROXY_CACHE_ACCESS_KEY"],
            secret_key=os.environ["RENDER_PROXY_CACHE_SECRET_KEY"],
            session_token=os.environ.get("RENDER_PROXY_CACHE_SESSION_TOKEN"),
            secure=not insecure, region=os.environ.get("RENDER_PROXY_CACHE_REGION", "us-east-1"),
            cert_check=True,
            http_client=PoolManager(maxsize=1, block=True,
                                    timeout=Timeout(connect=0.5, read=0.75), retries=False,
                                    ssl_context=tls, cert_reqs=ssl.CERT_REQUIRED),
        )
        return SharedProxyCache(client, bucket, secret)
    except Exception:
        LOG.warning("Optional derived proxy cache disabled: invalid configuration")
        return None