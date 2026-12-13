"""The house as one picture seen from the street, for the 2D and sparkle effects.

Every run sits in the same field: x across the house and y up, in bulb spacings, in the
layout's own proportions (the gable outline rises at the roof's real pitch, so one unit up
is one unit across: a circle drawn with these numbers is round on the house). The Eaves,
the Peak's zigzag, the Tip and the Accent all share it, so a wave or a sweep crosses the
whole front in one piece.

Depth: the Eaves and the Peak hang on the roof edge with their bulbs pointing out to the
street; the Accent (porch, garage) hangs lower with its bulbs pointing down, washing the
porch roof and the garage face. depth(p) is 1 for such a run and 0 for the rest. The 2D
effects place those bulbs DEPTH units further back, so a ring from the gable reaches the
porch a moment later, and soften them a little, so the house reads in two layers.

A run counts as pointing down when its name says porch, garage, accent, soffit or under
(the name of the run, or of the run it continues).
"""
from __future__ import annotations

DEPTH = 4.0                   # how far back a downward run sits, in bulb spacings
DOWN_WORDS = ("accent", "porch", "garage", "soffit", "under")

_depth_of: dict = {}


def depth(p) -> float:
    """1.0 for a bulb of a run that points down (the Accent), else 0.0."""
    v = _depth_of.get(p.run)
    if v is None:
        low = str(p.run).lower()
        v = _depth_of[p.run] = 1.0 if any(w in low for w in DOWN_WORDS) else 0.0
    return v


def point(p) -> tuple[float, float, float]:
    """(x, y, z) of a bulb in the street field, in bulb spacings (z: how far back)."""
    return p.sx, p.sy, depth(p) * DEPTH
