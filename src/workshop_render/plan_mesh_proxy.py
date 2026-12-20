"""Plan triangle budgets offline; never generate, modify, or serve geometry."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

from defusedxml.ElementTree import fromstring

from .errors import InvalidInput
from .geometry import urdf
from .geometry.glb import MAX_BYTES, read_visual_mesh


def allocate(rows, target, minimum=64, keep_percent=25):
    if min(target, minimum) < 1 or not 1 <= keep_percent <= 100:
        raise ValueError("Use positive triangle counts and a keep percent between 1 and 100.")
    original = sum(row["triangles"] for row in rows)
    low = [
        min(row["triangles"], max(minimum, (row["triangles"] * keep_percent + 99) // 100))
        if row["external"]
        else row["triangles"]
        for row in rows
    ]
    wanted, floor = min(original, target), sum(low)
    if wanted < floor:
        raise ValueError(f"Target {target} is below the protected minimum {floor}.")
    room = original - floor
    if not room:
        return low, floor
    shares = [
        divmod((wanted - floor) * (row["triangles"] - base), room)
        for row, base in zip(rows, low, strict=True)
    ]
    caps = [base + quotient for base, (quotient, _) in zip(low, shares, strict=True)]
    order = sorted(range(len(rows)), key=lambda i: (-shares[i][1], i))
    for i in order[: wanted - sum(caps)]:
        caps[i] += 1
    return caps, floor


def urdf_rows(data):
    scene, links, _ = urdf.articulate(data)
    xml, origin, files = urdf.bundle(data)
    root = fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    rows = []
    for link in root.findall("link"):
        name, index = link.attrib["name"], 0
        for visual, entry in enumerate(link.findall("visual")):
            shape = entry.find("geometry")[0]
            external = shape.tag == "mesh"
            path = urdf.resolve(shape.attrib["filename"], origin, files) if external else None
            parts = len(urdf.mesh_file(path, files[path]).parts) if external else 1
            for part in range(parts):
                _, mesh = scene.graph[f"{name}_{index}"]
                rows.append(
                    {
                        "link": name,
                        "visual": visual,
                        "part": part,
                        "external": external,
                        "format": PurePosixPath(path).suffix.lower()[1:]
                        if external
                        else shape.tag,
                        "triangles": len(scene.geometry[mesh].faces),
                    }
                )
                index += 1
    return rows, links


def plan(data, suffix, target, minimum=64, keep_percent=25):
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Input must be at most 32 MiB.")
    if suffix == ".glb":
        scene, _ = read_visual_mesh(data, max_texture_pixels=32_000_000)
        rows = [
            {
                "link": None,
                "instance": node,
                "format": "glb",
                "external": True,
                "triangles": len(scene.geometry[scene.graph[node][1]].faces),
            }
            for node in sorted(scene.graph.nodes_geometry)
        ]
        links = []
    elif suffix in {".urdf", ".zip", ".7z"}:
        actual = (
            ".zip"
            if data.startswith(b"PK")
            else (".7z" if data.startswith(urdf.sevenzip.MAGIC) else ".urdf")
        )
        if suffix != actual:
            raise ValueError("File type does not match the extension.")
        rows, links = urdf_rows(data)
    else:
        raise ValueError("Use GLB, expanded URDF or a supported URDF ZIP/7z bundle.")
    caps, floor = allocate(rows, target, minimum, keep_percent)
    totals = {link: {"triangles": 0, "proposed_cap": 0} for link in links}
    for row, cap in zip(rows, caps, strict=True):
        row["proposed_cap"] = cap
        if row["link"] is not None:
            totals[row["link"]]["triangles"] += row["triangles"]
            totals[row["link"]]["proposed_cap"] += cap
    return {
        "mode": "report-only",
        "source_digest": hashlib.sha256(data).hexdigest(),
        "source_triangles": sum(row["triangles"] for row in rows),
        "requested_cap": target,
        "proposed_cap_sum": sum(caps),
        "protected_floor": floor,
        "links": totals,
        "visual_instances": rows,
        "collision": "not counted or modified",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--triangles", required=True, type=int)
    parser.add_argument("--minimum-per-visual", default=64, type=int)
    parser.add_argument("--keep-percent", default=25, type=int)
    args = parser.parse_args()
    try:
        with args.source.open("rb") as src:
            report = plan(
                src.read(MAX_BYTES + 1),
                args.source.suffix.lower(),
                args.triangles,
                args.minimum_per_visual,
                args.keep_percent,
            )
    except (InvalidInput, OSError, TypeError, ValueError, KeyError, IndexError) as exc:
        parser.exit(2, f"Refused: {exc}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
