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

A run counts as pointing down when its role says so (a run added "at the porch"), or, when
it has no role or the role is "accent", when its name says porch, garage, accent, soffit or
under. A run whose role puts it on the roof (peak, roofline) points out, whatever its name.
A run that continues another (the Tip on the Peak) is judged by its own role and by the
name it draws under (the host's).
"""
from __future__ import annotations

DEPTH = 4.0                   # how far back a downward run sits, in bulb spacings
DOWN_WORDS = ("accent", "porch", "garage", "soffit", "under")

DOWN_ROLES = ("porch",)
OUT_ROLES = ("peak", "roofline")

_depth_of: dict = {}


def depth(p) -> float:
    """1.0 for a bulb of a run that points down (the Accent), else 0.0."""
    role = getattr(p, "role", None)
    key = (p.run, role)
    v = _depth_of.get(key)
    if v is None:
        if role in DOWN_ROLES:
            v = 1.0
        elif role in OUT_ROLES:
            v = 0.0
        else:
            low = str(p.run).lower()
            v = 1.0 if any(w in low for w in DOWN_WORDS) else 0.0
        if len(_depth_of) > 1000:
            _depth_of.clear()
        _depth_of[key] = v
    return v


def point(p) -> tuple[float, float, float]:
    """(x, y, z) of a bulb in the street field, in bulb spacings (z: how far back)."""
    return p.sx, p.sy, depth(p) * DEPTH
