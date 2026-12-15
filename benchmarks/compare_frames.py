"""Compare CPU/GPU full-frame PNGs saved by bench_capacity."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cpu", type=Path)
    parser.add_argument("gpu", type=Path)
    args = parser.parse_args()
    names = {p.name for p in args.cpu.glob("*.png")}
    if not names or names != {p.name for p in args.gpu.glob("*.png")}:
        parser.error("Expected matching, non-empty PNG sets")
    for name in sorted(names):
        frames = []
        for directory in (args.cpu, args.gpu):
            with Image.open(directory / name) as im:
                frames.append(np.asarray(im.convert("RGBA"), dtype=np.int16))
        a, b = frames
        if a.shape != b.shape:
            raise ValueError(f"{name}: frame size mismatch")
        x, y = a[:, :, 3] > 0, b[:, :, 3] > 0
        common = x & y
        if not common.any():
            raise ValueError(f"{name}: no common foreground")
        iou = common.sum() / (x | y).sum()
        mae = np.abs(a[common, :3] - b[common, :3]).mean()
        print(f"{name} IoU {iou:.6f} RGB_MAE {mae:.3f}")


if __name__ == "__main__":
    main()
