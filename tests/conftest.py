"""Finalize GL contexts on their owning threads before interpreter shutdown."""
import sys

import pytest


@pytest.fixture(scope="session", autouse=True)
def close_vtk_contexts():
    yield
    from workshop_render import renderer

    main = sys.modules.get("workshop_render.main")
    if main is not None:
        main._test_worker.close(renderer.close_window)
    renderer.close_window()
