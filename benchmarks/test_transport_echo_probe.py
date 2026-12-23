"""Lightweight controls for the pure transport probe itself."""

import hashlib
import random
import zlib

import pytest

from benchmarks import transport_echo_probe as probe


@pytest.fixture
def expected(monkeypatch):
    data = random.Random(42).randbytes(12301)
    monkeypatch.setattr(probe, "EXPECTED", data)
    monkeypatch.setattr(probe, "SIZE", len(data))
    monkeypatch.setattr(probe, "SHA", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(probe, "BLAKE", hashlib.blake2b(data).digest())
    monkeypatch.setattr(probe, "CRC", zlib.crc32(data))
    probe.PROBES.clear()
    yield data
    probe.PROBES.clear()


def test_fragmented_byte_comparison_and_exact_bad_block(expected):
    good = probe.Compare()
    for i in range(0, len(expected), 333):
        good.feed(expected[i : i + 333])
    assert good.result() == {
        "bytes": len(expected),
        "match": True,
        "first_bad_block": None,
        "sha_match": True,
        "blake_match": True,
        "crc_match": True,
        "byte_match": True,
    }
    bad = probe.Compare()
    corrupted = bytearray(expected)
    corrupted[8192 + 17] ^= 1
    for i in range(0, len(corrupted), 255):
        bad.feed(corrupted[i : i + 255])
    assert bad.result() == {
        "bytes": len(expected),
        "match": False,
        "first_bad_block": 2,
        "sha_match": False,
        "blake_match": False,
        "crc_match": False,
        "byte_match": False,
    }


@pytest.mark.parametrize("split", [1, 5, 10, 50, 90, 100])
def test_raw_protocol_observes_body_before_h11_exact_header_split(monkeypatch, expected, split):
    class Transport:
        closed = False

        def close(self):
            self.closed = True

    pristine = []
    monkeypatch.setattr(probe.H11Protocol, "connection_made", lambda *_: None)
    monkeypatch.setattr(
        probe.H11Protocol, "data_received", lambda _, data: pristine.append(data)
    )
    monkeypatch.setattr(probe.H11Protocol, "connection_lost", lambda *_: None)
    proto = object.__new__(probe.RawProtocol)
    proto.transport = Transport()
    proto.connection_made(proto.transport)
    header = (
        b"POST /echo HTTP/1.1\r\nX-Probe-Sequence: 17\r\nContent-Length: "
        + str(len(expected)).encode()
        + b"\r\n\r\n"
    )
    body = bytearray(expected)
    body[4096] ^= 1
    wire = header + bytes(body)
    for i in range(0, len(wire), split):
        proto.data_received(wire[i : i + split])
    assert not proto.transport.closed
    assert b"".join(pristine) == wire
    assert probe.PROBES[17].result() == {
        "bytes": len(expected),
        "match": False,
        "first_bad_block": 1,
        "sha_match": False,
        "blake_match": False,
        "crc_match": False,
        "byte_match": False,
    }
    proto.connection_lost(None)
    assert 17 not in probe.PROBES
