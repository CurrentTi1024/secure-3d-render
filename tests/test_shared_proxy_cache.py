import ssl
import threading
import time

import pytest

from workshop_render.geometry import shared_proxy_cache as cache


class Response:
    def __init__(self, payload, mac, size=None):
        self.payload = payload
        self.headers = {
            "Content-Length": str(len(payload) if size is None else size),
            "x-amz-meta-proxy-mac": mac,
        }
        self.closed = False
        self.released = False

    def stream(self, *_args, **_kwargs):
        yield self.payload

    def close(self):
        self.closed = True

    def release_conn(self):
        self.released = True


class Store:
    def __init__(self):
        self.objects = {}
        self.done = threading.Event()
        self.response = None
        self.block = None
        self.reject = False

    def get_object(self, bucket, key):
        if self.reject:
            raise PermissionError()
        if self.block:
            self.block.wait()
        payload, mac = self.objects[bucket, key]
        self.response = Response(payload, mac)
        return self.response

    def put_object(self, bucket, key, stream, size, **kwargs):
        self.objects[bucket, key] = (stream.read(size), kwargs["metadata"]["proxy-mac"])
        self.done.set()


def wait_idle(adapter):
    for _ in range(100):
        if not adapter._slot.locked():
            return
        time.sleep(.01)
    raise AssertionError("cache slot did not finish")


def test_two_brokers_signed_cache_roundtrip_and_tamper():
    store = Store()
    a = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    b = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    digest, raw = b"d" * 32, b"x" * 32
    a.put(digest, 4000, raw)
    assert store.done.wait(1)
    wait_idle(a)
    assert b.get(digest, 4000) == raw
    wait_idle(b)
    assert store.response.closed and store.response.released
    assert b.get(digest, 4001) is None
    wait_idle(b)
    key = (a.bucket, a.key(digest, 4000))
    _, mac = store.objects[key]
    store.objects[key] = (b"y" * 32, mac)
    assert b.get(digest, 4000) is None
    wait_idle(b)
    store.objects[key] = (raw, "bad")
    assert b.get(digest, 4000) is None
    wait_idle(b)
    store.reject = True
    assert b.get(digest, 4000) is None


def test_cache_timeout_does_not_queue_or_block_fallback(monkeypatch):
    monkeypatch.setattr(cache, "GET_WAIT_SECONDS", .03)
    store = Store()
    store.block = threading.Event()
    a = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    start = time.monotonic()
    try:
        assert a.get(b"d" * 32, 4000) is None
        assert time.monotonic() - start < .25
        assert a._slot.locked()
        a.put(b"d" * 32, 4000, b"x" * 32)
        assert not store.objects
        assert a.get(b"d" * 32, 4000) is None
    finally:
        store.block.set()
        wait_idle(a)


def test_declared_object_size_and_insecure_opt_in_disabled(monkeypatch):
    store = Store()
    adapter = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    response = Response(b"x" * 32, "a" * 64, cache.MAX_OBJECT + 1)
    monkeypatch.setattr(store, "get_object", lambda *_: response)
    assert adapter.get(b"d" * 32, 4000) is None
    wait_idle(adapter)
    assert response.closed and response.released
    monkeypatch.delenv("RENDER_PROXY_CACHE_ENABLED", raising=False)
    cache.configured_cache.cache_clear()
    assert cache.configured_cache() is None
    cache.configured_cache.cache_clear()

def test_geometry_shared_hit_and_invalid_derivative_cold_fallback(monkeypatch):
    from benchmarks.bench_high_density import surface
    from workshop_render.geometry import scene_budget
    from workshop_render.geometry.glb import binary

    store = Store()
    a = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    b = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    raw = binary(surface(100))
    key = scene_budget.source_key(raw)
    stats = scene_budget.static_stats(raw, key)
    target = 10000
    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "configured_cache", lambda: a)
    first = scene_budget.proxy_model(raw, key, stats, target)
    assert store.done.wait(1)
    wait_idle(a)
    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "configured_cache", lambda: b)
    real_simplify = scene_budget.simplify_model

    def no_cold(*_):
        raise AssertionError("Shared cache should avoid cold decimation")

    monkeypatch.setattr(scene_budget, "simplify_model", no_cold)
    second = scene_budget.proxy_model(raw, key, stats, target)
    assert scene_budget.count(first) == scene_budget.count(second) <= target
    wait_idle(b)
    # Authenticated but structurally invalid bytes must still never reach rendering.
    name = b.key(key, target)
    corrupt = b"x" * 32
    store.objects[b.bucket, name] = (corrupt, b.signature(name, corrupt))
    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "simplify_model", real_simplify)
    fallback = scene_budget.proxy_model(raw, key, stats, target)
    assert scene_budget.count(fallback) == scene_budget.count(first)
    wait_idle(b)
    scene_budget.clear_cache()

@pytest.fixture
def cache_env(monkeypatch):
    for key in ("INSECURE_LOCAL", "DISPOSABLE_TEST", "CA_FILE", "SESSION_TOKEN"):
        monkeypatch.delenv("RENDER_PROXY_CACHE_" + key, raising=False)
    for key, value in {
        "ENABLED": "1", "ENDPOINT": "cache.internal:9000",
        "BUCKET": "workshop-render-proxy-test", "HMAC_HEX": "a" * 64,
        "ACCESS_KEY": "synthetic-user", "SECRET_KEY": "synthetic-pass",
    }.items():
        monkeypatch.setenv("RENDER_PROXY_CACHE_" + key, value)
    cache.configured_cache.cache_clear()
    yield monkeypatch
    cache.configured_cache.cache_clear()


@pytest.mark.parametrize("host,test_flag,allowed", [
    ("localhost:9000", "0", False),
    ("127.0.0.1:9000", "1", True),
    ("wk-proxy-minio-a1234567890f:9000", "1", True),
    ("cache.internal:9000", "1", False),
    ("wk-proxy-minio-ordinary:9000", "1", False),
    ("wk-proxy-minio-a1234567890f.evil:9000", "1", False),
    ("127.0.0.1:99999", "1", False),
])
def test_plaintext_requires_disposable_opt_in_and_exact_test_host(cache_env, host, test_flag, allowed):
    cache_env.setenv("RENDER_PROXY_CACHE_INSECURE_LOCAL", "1")
    cache_env.setenv("RENDER_PROXY_CACHE_DISPOSABLE_TEST", test_flag)
    cache_env.setenv("RENDER_PROXY_CACHE_ENDPOINT", host)
    assert (cache.configured_cache() is not None) == allowed


def test_tls_is_verified_and_optional_ca_bundle_configured(cache_env):
    import certifi
    cache_env.setenv("RENDER_PROXY_CACHE_CA_FILE", certifi.where())
    adapter = cache.configured_cache()
    assert adapter is not None
    context = adapter.client._http.connection_pool_kw["ssl_context"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2


def test_invalid_ca_and_malformed_secrets_fail_soft(cache_env, tmp_path):
    invalid_ca = tmp_path / "invalid.pem"
    invalid_ca.write_text("not a cert", encoding="ascii")
    cache_env.setenv("RENDER_PROXY_CACHE_CA_FILE", str(invalid_ca))
    assert cache.configured_cache() is None
    cache.configured_cache.cache_clear()
    cache_env.delenv("RENDER_PROXY_CACHE_CA_FILE")
    cache_env.setenv("RENDER_PROXY_CACHE_HMAC_HEX", "a " * 64)
    assert cache.configured_cache() is None