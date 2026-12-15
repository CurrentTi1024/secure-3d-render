"""Compatibility entry point for existing uvicorn worker:app commands."""

from src.workshop_render.main import app

__all__ = ["app"]
