"""Explicit validation boundary for untrusted assets and frame inputs."""

from contextlib import contextmanager
from struct import error as StructError
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
from zlib import error as ZlibError

from defusedxml.common import DefusedXmlException
from PIL import UnidentifiedImageError
from PIL.Image import DecompressionBombError


class InvalidInput(ValueError):
    """A request or model outside the supported contract."""


class NoSurface(InvalidInput):
    """A valid measurement/selection ray hit no visible surface."""


@contextmanager
def decode_input():
    """Translate format errors only while decoding untrusted in-memory content."""
    try:
        yield
    except InvalidInput:
        raise
    except (
        ValueError, TypeError, KeyError, IndexError, OverflowError, EOFError, RecursionError,
        StructError, ParseError, BadZipFile, ZlibError, DefusedXmlException,
        UnidentifiedImageError, DecompressionBombError,
    ) as exc:
        raise InvalidInput("Unsupported model or scene") from exc
