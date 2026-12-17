"""Local synthetic reference, not a production capacity forecast."""

import statistics
from time import perf_counter, process_time

from workshop_render import renderer
from workshop_render.geometry.glb import posed, read
from workshop_render.samples import fixture


def bench():
    sources = [fixture("chamber"), fixture("arm")]
    for count in (1, 2, 5, 10, 20):
        samples = []
        nodes = [
            {"id": str(i), "position": [i * 1250, 0, 0], "rotation": [0, 0, 0]}
            for i in range(count)
        ]
        for k in range(11):
            wall, cpu = perf_counter(), process_time()
            assets = [read(b) for b in sources[: min(count, 2)]]
            scene = posed([(n, assets[i % 2]) for i, n in enumerate(nodes)])
            result = renderer.render(scene, {"view": "iso", "selected": "0"})
            if not k and count == 1:
                print(renderer.window.ReportCapabilities()[:160])
            if k:
                samples.append(
                    ((perf_counter() - wall) * 1000, (process_time() - cpu) * 1000)
                )
        print(
            count,
            "triangles",
            sum(len(m.faces) for m in scene.geometry.values()),
            "median ms",
            round(statistics.median(t for t, c in samples), 1),
            "max ms",
            round(max(t for t, c in samples), 1),
            "mean CPU ms",
            round(statistics.mean(c for t, c in samples), 1),
            "KiB",
            round(
                sum(len(result[x]) for x in ["image", "background", "layer"]) / 1024, 1
            ),
            flush=True,
        )


if __name__ == "__main__":
    bench()
