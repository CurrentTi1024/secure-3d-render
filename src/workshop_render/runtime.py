"""Configure and verify the pinned VTK rendering backend."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from . import renderer
from .geometry.glb import read
from .samples import fixture
from .scheduling import PinnedWorker


def configure_device():
    default = "cpu" if os.getenv("LOCAL_DEMO") == "1" else "auto"
    device = os.getenv("RENDER_DEVICE", default).lower()
    if device not in {"cpu", "gpu", "auto"}:
        raise RuntimeError("RENDER_DEVICE must be cpu, gpu or auto")
    if device == "cpu":
        if os.name == "nt":
            directory = Path(__file__).resolve().parents[2] / ".local" / "mesa"
            if (directory / "osmesa.dll").is_file():
                os.environ["PATH"] = str(directory) + os.pathsep + os.environ["PATH"]
        os.environ.update(
            VTK_DEFAULT_OPENGL_WINDOW="vtkOSOpenGLRenderWindow",
            GALLIUM_DRIVER="llvmpipe",
            LIBGL_ALWAYS_SOFTWARE="1",
        )
        os.environ.setdefault("LP_NUM_THREADS", "1")
        os.environ.setdefault("VTK_SMP_MAX_THREADS", "1")
    elif device == "gpu":
        # The CPU image defaults are intentionally incompatible with GPU
        # deployment. Remove software forcing; the probe still fails closed
        # if the host/window/backend actually resolves to software.
        os.environ.pop("GALLIUM_DRIVER", None)
        os.environ.pop("LIBGL_ALWAYS_SOFTWARE", None)
        if os.environ.get("VTK_DEFAULT_OPENGL_WINDOW") == "vtkOSOpenGLRenderWindow":
            os.environ.pop("VTK_DEFAULT_OPENGL_WINDOW")
    return device


def classify_backend(window_type, driver):
    name = driver.casefold()
    if "llvmpipe" in name:
        return "llvmpipe"
    if window_type == "vtkOSOpenGLRenderWindow" or any(
        marker in name for marker in ("softpipe", "swiftshader", "software rasterizer",
                                      "gdi generic", "swrast", "lavapipe", "microsoft basic")
    ):
        return "software"
    # Positive evidence rather than assuming every unknown OpenGL driver is GPU.
    if any(marker in name for marker in (
        "nvidia", "geforce", "quadro", "radeon", "amd", "intel", "iris", "apple"
    )):
        return "gpu"
    return "unknown"


def warm_worker(requested):
    renderer.render(read(fixture("block")), {"view": "front"})
    window = renderer.current_window()
    driver = next(
        (
            row.partition(":")[2].strip()
            for row in window.ReportCapabilities().splitlines()
            if "OpenGL renderer string:" in row
        ),
        "unknown",
    )
    window_type = window.GetClassName()
    actual = classify_backend(window_type, driver)
    if requested == "cpu" and (
        actual != "llvmpipe" or window_type != "vtkOSOpenGLRenderWindow"
    ):
        raise RuntimeError("CPU mode requires OSMesa llvmpipe")
    if requested == "gpu" and actual != "gpu":
        raise RuntimeError("GPU mode requires a verified hardware OpenGL renderer")
    logging.getLogger("uvicorn.error").info(
        "Render backend: requested=%s actual=%s window=%s driver=%s",
        requested, actual, window_type, driver,
    )
    return actual



@asynccontextmanager
async def lifespan(app):
    requested = configure_device()
    worker = PinnedWorker()
    app.state.worker = worker
    try:
        startup_timeout = float(os.getenv("WORKER_STARTUP_TIMEOUT", "30"))
        if not 0 < startup_timeout <= 120:
            raise RuntimeError("Invalid render startup timeout")
        async with asyncio.timeout(startup_timeout):
            app.state.backend = await worker.run_lifecycle(warm_worker, requested)
        yield
    finally:
        app.state.backend = None
        try:
            await asyncio.to_thread(worker.close, renderer.close_window)
        except TimeoutError:
            logging.getLogger("uvicorn.error").critical(
                "Native renderer failed to drain; process supervisor must terminate the worker"
            )
            if os.getenv("WORKER_HARD_EXIT_ON_STALL") == "1":
                # Only the dedicated container process opts in. Python cannot
                # safely interrupt stuck VTK C++ or force-join a native thread.
                os._exit(1)
            raise
        finally:
            del app.state.worker
