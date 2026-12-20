"""Decode one bounded 7z archive in a short-lived private subprocess."""

import io
import os
import posixpath
import struct
import sys
from zipfile import ZIP_STORED, ZipFile

MAGIC = bytes.fromhex("37 7a bc af 27 1c")
MAX_COMPRESSED = 32 * 1024**2
MAX_MEMBER = 32 * 1024**2
MAX_EXPANDED = 64 * 1024**2
MAX_XML = 2 * 1024**2
MAX_PATHS = 256
MAX_PATH_LENGTH = 255
MAX_MEMORY = 384 * 1024**2

MALFORMED = 2
ENCRYPTED = 3
INVALID_CONTENTS = 4
LIMIT = 5
UNAVAILABLE = 6


class BundleProblem(ValueError):
    def __init__(self, code):
        self.code = code


def _limit_windows_memory():
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("per_process_user_time", ctypes.c_longlong),
            ("per_job_user_time", ctypes.c_longlong),
            ("flags", wintypes.DWORD),
            ("min_working_set", ctypes.c_size_t),
            ("max_working_set", ctypes.c_size_t),
            ("active_process_limit", wintypes.DWORD),
            ("affinity", ctypes.c_size_t),
            ("priority_class", wintypes.DWORD),
            ("scheduling_class", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("basic", BasicLimits),
            ("io", ctypes.c_ulonglong * 6),
            ("process_memory", ctypes.c_size_t),
            ("job_memory", ctypes.c_size_t),
            ("peak_process_memory", ctypes.c_size_t),
            ("peak_job_memory", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
    ]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limits.process_memory = MAX_MEMORY
    if not job or not kernel.SetInformationJobObject(
        job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
    ) or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        raise OSError("Could not establish decoder memory limit")
    # Keep the OS handle open for the lifetime of this private decoder.


def _set_process_limits():
    if os.name == "nt":
        _limit_windows_memory()
    else:
        import resource

        _, inherited_max = resource.getrlimit(resource.RLIMIT_AS)
        limit = min(MAX_MEMORY, inherited_max) if inherited_max != resource.RLIM_INFINITY else MAX_MEMORY
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        _, inherited_cpu = resource.getrlimit(resource.RLIMIT_CPU)
        cpu = min(5, inherited_cpu) if inherited_cpu != resource.RLIM_INFINITY else 5
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))


def _valid_name(name):
    return (
        0 < len(name) <= MAX_PATH_LENGTH
        and name.isprintable()
        and not any(c in name for c in "\\\\:%?#")
        and not name.startswith("/")
        and all(part not in ("", ".", "..") for part in name.split("/"))
        and posixpath.normpath(name) == name
    )


def _decode(data, output):
    import py7zr

    if len(data) < 32 or data[:6] != MAGIC:
        raise BundleProblem(MALFORMED)
    offset, size = struct.unpack_from("<QQ", data, 12)
    if size == 0 or offset + size + 32 != len(data):
        raise BundleProblem(MALFORMED)  # Reject missing volumes and trailing archives.

    class Sink(py7zr.Py7zIO):
        def __init__(self, expected):
            self.data = io.BytesIO()
            self.expected = expected

        def write(self, chunk):
            if self.data.tell() + len(chunk) > self.expected:
                raise BundleProblem(LIMIT)
            return self.data.write(chunk)

        def read(self, size=None):
            return self.data.read(-1 if size is None else size)

        def seek(self, offset, whence=0):
            result = self.data.seek(offset, whence)
            if result > self.expected:
                raise BundleProblem(LIMIT)
            return result

        def flush(self):
            self.data.flush()

        def size(self):
            return self.data.getbuffer().nbytes

    class Factory(py7zr.WriterFactory):
        def __init__(self, lengths):
            self.lengths = lengths
            self.files = {}

        def create(self, filename):
            # py7zr uses the platform's path separators for output names.
            name = filename.replace(os.sep, "/")
            if name in self.files or name not in self.lengths:
                raise BundleProblem(INVALID_CONTENTS)
            out = Sink(self.lengths[name])
            self.files[name] = out
            return out

    try:
        with py7zr.SevenZipFile(
            io.BytesIO(data), max_extract_size=MAX_EXPANDED, blocksize=128 * 1024, mp=False
        ) as archive:
            if archive.needs_password():
                raise BundleProblem(ENCRYPTED)
            if len(archive.files) > MAX_PATHS:
                raise BundleProblem(LIMIT)
            seen = set()
            lengths = {}
            total = 0
            for member in archive.files:
                name = member.filename
                if (
                    not _valid_name(name)
                    or name in seen
                    or member.is_symlink
                    or member.is_junction
                    or not (member.is_file or member.is_directory)
                ):
                    raise BundleProblem(INVALID_CONTENTS)
                seen.add(name)
                if member.is_directory:
                    continue
                if name.casefold().endswith((".7z", ".zip", ".rar", ".tar", ".gz", ".xz", ".bz2")):
                    raise BundleProblem(INVALID_CONTENTS)
                length = member.uncompressed
                max_size = MAX_XML if name.casefold().endswith(".urdf") else MAX_MEMBER
                total += length
                if not 0 <= length <= max_size or total > MAX_EXPANDED:
                    raise BundleProblem(LIMIT)
                lengths[name] = length
            if sum(name.casefold().endswith(".urdf") for name in lengths) != 1:
                raise BundleProblem(INVALID_CONTENTS)
            factory = Factory(lengths)
            archive.extractall(factory=factory)
            if lengths != {name: sink.size() for name, sink in factory.files.items()}:
                raise BundleProblem(INVALID_CONTENTS)
    except py7zr.PasswordRequired:
        raise BundleProblem(ENCRYPTED) from None
    # Windows pipe streams may report a position even though it cannot be used
    # for ZIP offsets. Present an explicitly write-only stream on every platform.
    class WriteOnly:
        def write(self, data):
            return output.write(data)

        def flush(self):
            output.flush()

    with ZipFile(WriteOnly(), "w", compression=ZIP_STORED) as normalized:
        for name, sink in factory.files.items():
            with sink.data.getbuffer() as content:
                normalized.writestr(name, content)


def main():
    try:
        _set_process_limits()
    except (ImportError, OSError, ValueError):
        return UNAVAILABLE
    try:
        data = sys.stdin.buffer.read(MAX_COMPRESSED + 1)
        if len(data) > MAX_COMPRESSED:
            return LIMIT
        _decode(data, sys.stdout.buffer)
        return 0
    except BundleProblem as exc:
        return exc.code
    except ImportError:
        return UNAVAILABLE
    except MemoryError:
        return LIMIT
    except Exception:
        return MALFORMED


if __name__ == "__main__":
    raise SystemExit(main())
