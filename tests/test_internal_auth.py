"""Private render API-key checks, including actual ASGI path."""

import asyncio

import httpx
import pytest

from workshop_render.internal_auth import configured_api_key, key_matches
from workshop_render.samples import fixture

STRONG_KEY = "synthetic-key-for-render-test-only-123"


@pytest.mark.parametrize(
    "environment,key,valid",
    [
        (None, STRONG_KEY, True),
        ("production", STRONG_KEY, True),
        ("production", "test", False),
        ("production", "test-internal", False),
        (None, "test", False),
        (None, "test-internal", False),
        ("development", "test-internal", True),
        ("development", "test", False),
        ("development", "test-image", False),
        ("development", "test-text", False),
        ("development", "test-render", False),
        ("development", "test-browser", False),
        ("development", STRONG_KEY, True),
        ("development", None, False),
        ("production", None, False),
        ("production", "short", False),
        ("production", "a" * 513, False),
        ("development", "invalid,joined-key" * 3, False),
        ("prod", STRONG_KEY, False),
        ("", STRONG_KEY, False),
    ],
)
def test_environment_key_contract(monkeypatch, environment, key, valid):
    monkeypatch.setenv("WORKER_TOKEN", STRONG_KEY)
    monkeypatch.setenv("RENDER_API_KEY", STRONG_KEY)
    for name, value in (("WORKSHOP_ENV", environment), ("WORKSHOP_INTERNAL_API_KEY", key)):
        monkeypatch.delenv(name, raising=False)
        if value is not None:
            monkeypatch.setenv(name, value)
    if valid:
        assert configured_api_key() == key
    else:
        with pytest.raises(RuntimeError):
            configured_api_key()


@pytest.mark.parametrize(
    "headers",
    [[], ["wrong"], ["test"], ["test-internal"], ["test-image"], ["test-text"], ["test-render"], ["test-browser"], ["a" * 513], ["한글"], ["test,test"], [STRONG_KEY, STRONG_KEY]],
)
def test_invalid_credentials(headers):
    assert not key_matches(headers, STRONG_KEY)


@pytest.mark.parametrize("key", [STRONG_KEY, "test-internal"])
def test_http_auth_and_private_health(monkeypatch, key):
    monkeypatch.setenv("WORKSHOP_ENV", "development" if key == "test-internal" else "production")
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", key)
    from workshop_render import main

    monkeypatch.setattr(main, "API_KEY", configured_api_key())
    monkeypatch.setenv("LOCAL_DEMO", "1")
    monkeypatch.setattr(main.app.state, "backend", "test", raising=False)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://render"
        ) as client:
            for headers in (
                {},
                {"X-API-Key": "wrong"},
                {"X-API-Key": "test"},
                {"X-API-Key": "test-image"},
                {"X-API-Key": "test-text"},
                {"X-API-Key": "test-render"},
                {"X-API-Key": "test-browser"},
                {"Authorization": "Bearer " + key},
                [("X-API-Key", key), ("X-API-Key", key)],
                {"X-API-Key": key + "," + key},
            ):
                response = await client.post(
                    "/api/v1/render/demo", json={"name": "block"}, headers=headers
                )
                assert response.status_code == 401
                assert response.json() == {
                    "code": 401, "message": "Authentication required", "data": None,
                }
                assert "www-authenticate" not in response.headers
                assert key not in response.text
            success = await client.post(
                "/api/v1/render/demo", json={"name": "block"}, headers={"X-API-Key": key}
            )
            assert success.status_code == 200
            assert success.content == fixture("block")
            assert (await client.get("/health")).status_code == 200

    asyncio.run(run())
