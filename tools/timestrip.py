"""Time-strip: a preset's motion over time as one PNG, to judge speed and smoothness.

    python3 tools/timestrip.py comets candy-cane-chase --seconds 12 --out /tmp/strips/before
        [--start 0] [--fps 20] [--every 1] [--tip 12] [--layout layouts/house.json] [--px 3]
        [--rowpx 1] [--run Eaves]

One image per preset: <out>-<preset>.png. Each image row is one frame (time runs down,
--every N keeps every Nth frame), each column a bulb in strip order, the runs side by side
with a dark gap between them (labelled in the file name order: Eaves | Peak | Accent ...).
A dot moving smoothly draws a straight, soft diagonal; stepping shows as a staircase, a
flicker as noise, a muddy crossfade as a dim band. Colours are the values the effect makes
(before the boxes' gamma), which is roughly how they look on a phone screen.
Needs no browser: the PNG is written with the standard library.
"""
from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from preview import default_layout_file, house_layout  # noqa: E402
from goveelights.cli import load_scene  # noqa: E402


def write_png(path: Path, rows: list[bytes], w: int, h: int):
    raw = b"".join(b"\x00" + r for r in rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    path.write_bytes(png)


def strip(what: str, L, seconds: float, fps: float, start: float = 0.0, every: int = 1,
          px: int = 3, gap: int = 6, rowpx: int = 1, only: str = "") -> tuple[list[bytes], int, int]:
    scene = load_scene(what, [])
    cols_order = []                      # (strip index or None for a gap)
    for k, r in enumerate(r for r in L.runs if not only or r.name == only):
        if k:
            cols_order += [None] * max(1, gap // px)
        cols_order += [p.i for p in r.pixels]
    w = len(cols_order) * px
    rows = []
    n = int((start + seconds) * fps)
    for f in range(n + 1):
        t = f / fps
        frame = scene.render(t, L)
        if t < start - 1e-9 or (f - int(start * fps)) % every:
            continue
        line = bytearray()
        for i in cols_order:
            if i is None:
                c = (28, 28, 34)
            else:
                v = frame[i]
                c = tuple(max(0, min(255, int(x * 255 + 0.5))) for x in v)
            line += bytes(c) * px
        rows += [bytes(line)] * rowpx
    return rows, w, len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("presets", nargs="+")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--fps", type=float, default=20.0)
    ap.add_argument("--every", type=int, default=1, help="keep every Nth frame")
    ap.add_argument("--px", type=int, default=3, help="image pixels per bulb")
    ap.add_argument("--rowpx", type=int, default=1, help="image pixels per frame (taller to zoom in on time)")
    ap.add_argument("--run", default="", help="draw only this run")
    ap.add_argument("--tip", type=int, default=0, help="add a Tip with this many visible bulbs")
    ap.add_argument("--layout", default=str(default_layout_file()))
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    L = house_layout(a.layout)
    if a.tip:
        from goveelights import addrun
        L = addrun.layout_with_tip(L, visible=a.tip)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    for pid in a.presets:
        rows, w, h = strip(pid, L, a.seconds, a.fps, a.start, a.every, a.px, rowpx=a.rowpx, only=a.run)
        dst = out.parent / f"{out.name}-{Path(pid).stem}.png"
        write_png(dst, rows, w, h)
        print(f"wrote {dst} ({w}x{h})")


if __name__ == "__main__":
    main()
