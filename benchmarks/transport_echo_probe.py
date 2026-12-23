"""Synthetic transport-only comparison; no model bytes, no Render compute."""

import argparse
import concurrent.futures
import hashlib
import http.client
import http.server
import json
import random
import threading
import time
import zlib
from pathlib import Path

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

SIZE = 31_444_666
EXPECTED = random.Random(20261223).randbytes(SIZE)
SHA = hashlib.sha256(EXPECTED).hexdigest()
BLAKE = hashlib.blake2b(EXPECTED).digest()
CRC = zlib.crc32(EXPECTED)
PROBES = {}


class Compare:
    def __init__(self):
        self.count = 0
        self.digest = hashlib.sha256()
        self.blake = hashlib.blake2b()
        self.crc = 0
        self.bad_block = None

    def feed(self, data):
        start, end = self.count, self.count + len(data)
        self.digest.update(data)
        self.blake.update(data)
        self.crc = zlib.crc32(data, self.crc)
        if self.bad_block is None and data != memoryview(EXPECTED)[start:end]:
            for i, (a, b) in enumerate(zip(data, memoryview(EXPECTED)[start:end])):
                if a != b:
                    self.bad_block = (start + i) // 4096
                    break
            if self.bad_block is None:
                self.bad_block = min(end, SIZE) // 4096
        self.count = end

    def result(self):
        correct_length = self.count == SIZE
        sha_match = self.digest.hexdigest() == SHA
        blake_match = self.blake.digest() == BLAKE
        crc_match = self.crc == CRC
        byte_match = self.bad_block is None and correct_length
        return {
            "bytes": self.count,
            "match": correct_length and sha_match and blake_match and crc_match and byte_match,
            "sha_match": sha_match,
            "blake_match": blake_match,
            "crc_match": crc_match,
            "byte_match": byte_match,
            "first_bad_block": self.bad_block,
        }


def seq_from(value):
    if isinstance(value, bytes):
        value = value.decode("ascii")
    if not (value.isascii() and value.isdecimal() and 0 <= int(value) <= 999999):
        raise ValueError("invalid synthetic sequence")
    return int(value)


class RawRequest(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_POST(self):
        try:
            assert self.path == "/echo" and int(self.headers["Content-Length"]) == SIZE
            seq = seq_from(self.headers["X-Probe-Sequence"])
            compare = Compare()
            while compare.count < SIZE:
                chunk = self.rfile.read(min(64 * 1024, SIZE - compare.count))
                if not chunk:
                    break
                compare.feed(chunk)
            data = json.dumps(
                {
                    "seq": seq,
                    "header_match": self.headers["X-Probe-Sha256"] == SHA,
                    "raw": compare.result(),
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True
        except Exception:
            self.send_error(400)


class RawProtocol(H11Protocol):
    """Observe socket chunks before they enter h11; one fresh connection/request."""

    def connection_made(self, transport):
        self.prefix = bytearray()
        self.seq = None
        self.probe = Compare()
        super().connection_made(transport)

    def data_received(self, data):
        if self.seq is None:
            self.prefix.extend(data)
            idx = self.prefix.find(b"\r\n\r\n")
            if idx >= 0:
                try:
                    assert idx <= 8192
                    head = bytes(self.prefix[:idx])
                    fields = [
                        line.split(b":", 1)[1].strip()
                        for line in head.split(b"\r\n")[1:]
                        if line.partition(b":")[0].lower() == b"x-probe-sequence"
                    ]
                    assert len(fields) == 1
                    self.seq = seq_from(fields[0])
                except Exception:
                    self.transport.close()
                    return
                PROBES[self.seq] = self.probe
                self.probe.feed(memoryview(self.prefix)[idx + 4 :])
                self.prefix = bytearray()
            elif len(self.prefix) > 8192:
                self.transport.close()
                return
        else:
            self.probe.feed(data)
        super().data_received(data)

    def connection_lost(self, exc):
        if self.seq is not None and PROBES.get(self.seq) is self.probe:
            PROBES.pop(self.seq, None)
        super().connection_lost(exc)


async def app(scope, receive, send):
    headers = dict(scope["headers"])
    seq = seq_from(headers[b"x-probe-sequence"])
    assert scope["path"] == "/echo" and int(headers[b"content-length"]) == SIZE
    compare = Compare()
    while True:
        message = await receive()
        if message["type"] != "http.request":
            break
        compare.feed(message.get("body", b""))
        if not message.get("more_body", False):
            break
    raw = PROBES.get(seq)
    data = json.dumps(
        {
            "seq": seq,
            "header_match": headers[b"x-probe-sha256"].decode("ascii") == SHA,
            "raw": raw.result() if raw else None,
            "asgi": compare.result(),
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(data)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": data})


class CheckedConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sender = None

    def send(self, data):
        if isinstance(data, (bytes, bytearray, memoryview)) and len(data) == SIZE:
            compare = Compare()
            compare.feed(data)
            self.sender = compare.result()
        return super().send(data)


def one(host, port, kind, seq):
    start = time.monotonic()
    conn = CheckedConnection(host, port, timeout=30)
    try:
        conn.request(
            "POST",
            "/echo",
            body=EXPECTED,
            headers={
                "X-Probe-Sequence": str(seq),
                "X-Probe-Sha256": SHA,
                "Connection": "close",
            },
        )
        res = conn.getresponse()
        result = json.loads(res.read(4096))
        row = {
            "protocol": kind,
            "seq": seq,
            "status": res.status,
            "sender": conn.sender,
            "server": result,
            "elapsed_s": time.monotonic() - start,
        }
        row["ok"] = (
            res.status == 200
            and result["seq"] == seq
            and conn.sender is not None
            and conn.sender["match"]
            and result["header_match"]
            and result["raw"] is not None
            and result["raw"]["match"]
            and (kind == "raw" or result["asgi"]["match"])
        )
        return row
    except Exception as exc:
        return {
            "protocol": kind,
            "seq": seq,
            "ok": False,
            "error": type(exc).__name__,
            "elapsed_s": time.monotonic() - start,
        }
    finally:
        conn.close()


def client(args):
    rows = []
    stop = False
    start = time.monotonic()
    specs = [
        (kind, port, i * 2 + j)
        for i in range(args.requests)
        for j, (kind, port) in enumerate((("raw", args.raw_port), ("h11", args.asgi_port)))
    ]
    pending = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for i, (kind, port, seq) in enumerate(specs):
            finished = {f for f in pending if f.done()}
            pending -= finished
            for f in finished:
                row = f.result()
                rows.append(row)
                stop |= not row["ok"]
            if stop:
                break
            wait = start + i / args.rps - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            if len(pending) >= 4:
                finished, pending = concurrent.futures.wait(
                    pending, return_when=concurrent.futures.FIRST_COMPLETED
                )
                for f in finished:
                    row = f.result()
                    rows.append(row)
                    stop |= not row["ok"]
                if stop:
                    break
            pending.add(pool.submit(one, args.host, port, kind, seq))
            if i % 20 == 0:
                print(
                    json.dumps(
                        {"path": args.label, "scheduled": i + 1, "completed": len(rows)}
                    ),
                    flush=True,
                )
            if args.output:
                args.output.write_text(json.dumps({"path": args.label, "rows": rows}, indent=2))
        for f in concurrent.futures.as_completed(pending):
            row = f.result()
            rows.append(row)
            stop |= not row["ok"]
    summary = {
        "path": args.label,
        "planned": len(specs),
        "observed": len(rows),
        "success": sum(r["ok"] for r in rows),
        "failures": sum(not r["ok"] for r in rows),
        "body_bytes": SIZE,
        "rps": args.rps,
        "rows": sorted(rows, key=lambda r: r["seq"]),
    }
    if args.output:
        args.output.write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}), flush=True)
    return int(stop or len(rows) != len(specs))


def start_servers(host, raw_port, asgi_port):
    raw = http.server.ThreadingHTTPServer((host, raw_port), RawRequest)
    raw.daemon_threads = True
    raw_thread = threading.Thread(target=raw.serve_forever, daemon=True)
    raw_thread.start()
    config = uvicorn.Config(
        app,
        host=host,
        port=asgi_port,
        http=RawProtocol,
        loop="asyncio",
        lifespan="off",
        access_log=False,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    asgi_thread = threading.Thread(target=server.run, daemon=True)
    asgi_thread.start()
    for _ in range(100):
        if server.started:
            return raw, raw_thread, server, asgi_thread
        if not asgi_thread.is_alive():
            break
        time.sleep(0.1)
    raise RuntimeError("echo server did not start")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("local", "server", "client"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--raw-port", type=int, default=18930)
    parser.add_argument("--asgi-port", type=int, default=18931)
    parser.add_argument("--requests", type=int, default=300, help="requests per protocol")
    parser.add_argument("--rps", type=float, default=2, choices=(1.0, 2.0))
    parser.add_argument("--label", default="synthetic")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.requests <= 600:
        raise ValueError("bounded workload 1..600 per protocol")
    if args.mode == "client":
        return client(args)
    raw, raw_thread, server, asgi_thread = start_servers(
        args.host, args.raw_port, args.asgi_port
    )
    try:
        print("SYNTHETIC_ECHO_READY", flush=True)
        if args.mode == "local":
            return client(args)
        while asgi_thread.is_alive():
            time.sleep(1)
    finally:
        server.should_exit = True
        raw.shutdown()
        raw.server_close()
        raw_thread.join(5)
        asgi_thread.join(5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
