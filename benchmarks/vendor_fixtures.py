"""Prepare the pinned vendor fixtures, or check previously downloaded packages."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

SOURCES = Path(__file__).with_name("vendor_sources.json")


def check(data, expected, path):
    header = b"blob " + str(len(data)).encode() + b"\0"
    if hashlib.sha1(header + data, usedforsecurity=False).hexdigest() != expected:
        raise ValueError(f"Git blob mismatch: {path}")
    return data


def prepare(folder, download=False):
    specs = json.loads(SOURCES.read_text(encoding="utf8"))
    for name, spec in specs.items():
        target = folder / (name + ".zip")
        if download and not target.exists():
            folder.mkdir(parents=True, exist_ok=True)
            fetch(spec, target)
        with ZipFile(target) as archive:
            if sorted(archive.namelist()) != sorted(spec["files"]):
                raise ValueError(f"Unexpected contents: {name}")
            for path, digest in spec["files"].items():
                check(archive.read(path), digest, path)
        print(f"Verified {name}: {len(spec['files'])} files", flush=True)


def fetch(spec, target):
    root = f"https://raw.githubusercontent.com/{spec['repo']}/{spec['commit']}/"

    def read_file(path):
        url = root + quote(spec["prefix"] + path)
        with urlopen(url, timeout=60) as response:
            data = response.read(32 * 1024**2 + 1)
        return path, check(data, spec["files"][path], path)

    with TemporaryDirectory(dir=target.parent) as temp:
        output = Path(temp) / target.name
        with (
            ThreadPoolExecutor(max_workers=4) as pool,
            ZipFile(output, "w", ZIP_DEFLATED) as archive,
        ):
            for path, data in pool.map(read_file, spec["files"]):
                archive.writestr(path, data)
        output.replace(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    prepare(args.folder, args.download)
