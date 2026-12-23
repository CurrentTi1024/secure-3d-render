import ssl
import threading
import time

import pytest

from workshop_render.geometry import shared_proxy_cache as cache

SCOPE_UUID = "11111111-1111-4111-8111-111111111111"
OTHER_UUID = "22222222-2222-4222-8222-222222222222"
SCOPE = cache.validated_scope(SCOPE_UUID)
OTHER = cache.validated_scope(OTHER_UUID)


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
    a.put(SCOPE, digest, 4000, raw)
    assert store.done.wait(1)
    wait_idle(a)
    assert b.get(SCOPE, digest, 4000) == raw
    wait_idle(b)
    assert b.key(OTHER, digest, 4000) != a.key(SCOPE, digest, 4000)
    assert b.get(OTHER, digest, 4000) is None
    wait_idle(b)
    assert store.response.closed and store.response.released
    assert b.get(SCOPE, digest, 4001) is None
    wait_idle(b)
    key = (a.bucket, a.key(SCOPE, digest, 4000))
    _, mac = store.objects[key]
    store.objects[key] = (b"y" * 32, mac)
    assert b.get(SCOPE, digest, 4000) is None
    wait_idle(b)
    store.objects[key] = (raw, "bad")
    assert b.get(SCOPE, digest, 4000) is None
    wait_idle(b)
    store.reject = True
    assert b.get(SCOPE, digest, 4000) is None


def test_cache_timeout_does_not_queue_or_block_fallback(monkeypatch):
    monkeypatch.setattr(cache, "GET_WAIT_SECONDS", .03)
    store = Store()
    store.block = threading.Event()
    a = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    start = time.monotonic()
    try:
        assert a.get(SCOPE, b"d" * 32, 4000) is None
        assert time.monotonic() - start < .25
        assert a._slot.locked()
        a.put(SCOPE, b"d" * 32, 4000, b"x" * 32)
        assert not store.objects
        assert a.get(SCOPE, b"d" * 32, 4000) is None
    finally:
        store.block.set()
        wait_idle(a)


def test_declared_object_size_and_insecure_opt_in_disabled(monkeypatch):
    store = Store()
    adapter = cache.SharedProxyCache(store, "workshop-render-proxy-test", b"a" * 32)
    response = Response(b"x" * 32, "a" * 64, cache.MAX_OBJECT + 1)
    monkeypatch.setattr(store, "get_object", lambda *_: response)
    assert adapter.get(SCOPE, b"d" * 32, 4000) is None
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
    stats = scene_budget.static_stats(raw, key, SCOPE)
    target = 10000
    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "configured_cache", lambda: a)
    first = scene_budget.proxy_model(raw, key, stats, target, SCOPE)
    assert store.done.wait(1)
    wait_idle(a)
    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "configured_cache", lambda: b)
    real_simplify = scene_budget.simplify_model

    def no_cold(*_):
        raise AssertionError("Shared cache should avoid cold decimation")

    monkeypatch.setattr(scene_budget, "simplify_model", no_cold)
    second = scene_budget.proxy_model(raw, key, stats, target, SCOPE)
    assert scene_budget.count(first) == scene_budget.count(second) <= target
    wait_idle(b)
    # Authenticated but structurally invalid bytes must still never reach rendering.
    name = b.key(SCOPE, key, target)
    corrupt = b"x" * 32
    store.objects[b.bucket, name] = (corrupt, b.signature(name, corrupt))
    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "simplify_model", real_simplify)
    fallback = scene_budget.proxy_model(raw, key, stats, target, SCOPE)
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

@pytest.mark.parametrize("value", [None, "", "bad", {}, 12,
    "00000000-0000-0000-0000-000000000000", "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"])
def test_invalid_scope_disables_cache(value):
    assert cache.validated_scope(value) is None


def test_local_stats_and_proxy_cache_are_isolated_or_disabled(monkeypatch):
    from benchmarks.bench_high_density import surface
    from workshop_render.geometry import scene_budget
    from workshop_render.geometry.glb import binary

    scene_budget.clear_cache()
    raw = binary(surface(100))
    key = scene_budget.source_key(raw)
    monkeypatch.setattr(scene_budget, "configured_cache", lambda: None)
    stats1 = scene_budget.static_stats(raw, key, SCOPE)
    assert scene_budget.static_stats(raw, key, SCOPE) is stats1
    assert scene_budget.static_stats(raw, key, OTHER) is not stats1
    assert scene_budget.static_stats(raw, key) is not scene_budget.static_stats(raw, key)
    real = scene_budget.simplify_model
    calls = []

    def counted(*args):
        calls.append(True)
        return real(*args)

    monkeypatch.setattr(scene_budget, "simplify_model", counted)
    try:
        scene_budget.proxy_model(raw, key, stats1, 10000, SCOPE)
        scene_budget.proxy_model(raw, key, stats1, 10000, SCOPE)
        scene_budget.proxy_model(raw, key, stats1, 10000, OTHER)
        def remote_forbidden():
            raise AssertionError("Missing scope must not configure or access remote cache")
        monkeypatch.setattr(scene_budget, "configured_cache", remote_forbidden)
        scene_budget.proxy_model(raw, key, stats1, 10000)
        scene_budget.proxy_model(raw, key, stats1, 10000)
        assert len(calls) == 4
        assert len(scene_budget._proxy_cache) == 2
    finally:
        scene_budget.clear_cache()

def test_invalid_local_proxy_is_evicted_and_rebuilt(monkeypatch):
    from benchmarks.bench_high_density import surface
    from workshop_render.geometry import scene_budget
    from workshop_render.geometry.glb import binary

    raw = binary(surface(100))
    key = scene_budget.source_key(raw)
    stats = scene_budget.static_stats(raw, key, SCOPE)
    target = 10000
    cache_key = (SCOPE, key, target)
    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "configured_cache", lambda: None)
    try:
        scene_budget._remember_proxy(cache_key, b"invalid")
        assert scene_budget._proxy_bytes == len(b"invalid")
        restored = scene_budget.proxy_model(raw, key, stats, target, SCOPE)
        assert 0 < scene_budget.count(restored) <= target
        assert scene_budget._proxy_bytes == sum(map(len, scene_budget._proxy_cache.values()))
        assert scene_budget._proxy_cache[cache_key] != b"invalid"
        again = scene_budget.proxy_model(raw, key, stats, target, SCOPE)
        assert scene_budget.count(restored) == scene_budget.count(again)
    finally:
        scene_budget.clear_cache()


def test_proxy_cache_replacement_does_not_double_count(monkeypatch):
    from workshop_render.geometry import scene_budget

    monkeypatch.setattr(scene_budget, "CACHE_BYTES", 20)
    scene_budget.clear_cache()
    try:
        scene_budget._remember_proxy("first", b"abcd")
        scene_budget._remember_proxy("second", b"xyz")
        scene_budget._remember_proxy("first", b"1234")
        assert len(scene_budget._proxy_cache) == 2
        assert scene_budget._proxy_bytes == 7
    finally:
        scene_budget.clear_cache()


def test_memory_error_on_cached_proxy_is_not_cold_retried(monkeypatch):
    from workshop_render.geometry import scene_budget

    class Shared:
        def get(self, *_args):
            return b"derivative"

    def exhausted(*_args):
        raise MemoryError

    def no_retry(*_args, **_kwargs):
        pytest.fail("must not allocate new geometry after memory exhaustion")

    scene_budget.clear_cache()
    monkeypatch.setattr(scene_budget, "configured_cache", lambda: Shared())
    monkeypatch.setattr(scene_budget, "_restore_proxy", exhausted)
    monkeypatch.setattr(scene_budget, "read", no_retry)
    try:
        with pytest.raises(MemoryError):
            scene_budget.proxy_model(b"original", b"d" * 32, None, 4000, SCOPE)
    finally:
        scene_budget.clear_cache()
