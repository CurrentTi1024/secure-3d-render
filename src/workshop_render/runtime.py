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
    if device not in {"cpu", "auto"}:
        raise RuntimeError("RENDER_DEVICE must be cpu or auto")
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
    return device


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
    software = "llvmpipe" in driver.lower()
    if requested == "cpu" and (
        not software or window.GetClassName() != "vtkOSOpenGLRenderWindow"
    ):
        raise RuntimeError(f"CPU mode requires OSMesa llvmpipe, got {driver}")
    logging.getLogger("uvicorn.error").info(
        "Render backend: %s, %s", window.GetClassName(), driver
    )
    return "llvmpipe" if software else "auto"


@asynccontextmanager
async def lifespan(app):
    requested = configure_device()
    worker = PinnedWorker()
    app.state.worker = worker
    try:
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
            raise
        finally:
            del app.state.worker
