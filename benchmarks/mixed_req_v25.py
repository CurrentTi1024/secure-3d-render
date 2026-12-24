import base64
import http.client
import io
import json
import time

from PIL import Image


def req(port, token, body, boundary, action):
    start = time.perf_counter()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=90)
    try:
        conn.request(
            "POST",
            "/api/v1/render/" + action,
            body=body,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
            },
        )
        r = conn.getresponse()
        obj = json.loads(r.read(12 * 1024**2 + 1024))
        elapsed = 1000 * (time.perf_counter() - start)
        data = obj.get("data") or {}
        row = {
            "http": r.status,
            "code": obj["code"],
            "message": obj.get("message"),
            "retry_after": r.getheader("Retry-After"),
            "wall_ms": elapsed,
            **{
                k: data[k]
                for k in (
                    "approximate",
                    "originalTriangles",
                    "renderedTriangles",
                    "dimensionsMm",
                )
                if k in data
            },
        }
        if r.status == 200 and obj["code"] == 0:
            pictures = [data["image"]] if action == "frame" else list(data["views"].values())
            assert len(pictures) == (1 if action == "frame" else 7)
            for picture in pictures:
                with Image.open(io.BytesIO(base64.b64decode(picture, validate=True))) as im:
                    assert im.format == "PNG" and im.size == (
                        (1000, 700) if action == "frame" else (512, 360)
                    ), im.size
                    im.verify()
            row["png_verified"] = True
        return row
    finally:
        conn.close()
