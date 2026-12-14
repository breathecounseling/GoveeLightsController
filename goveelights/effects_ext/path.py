"""Path: a light that travels through the parts of the house in the order you pick
(a fuse: the Eaves, then up the Peak, then the Porch), with something to do when it
arrives.

The route is a list of part names (runs or zones, the names Create's Where uses). Inside a
run the light follows the bulbs in the run's own order (the Peak carries on into the Tip
that continues it); inside a zone it goes along the lights. A part that the house doesn't
have plays on its stand-in, like any layer's target (layout.Layout.layer_indices). No route:
the whole house, along the lights.

Timing comes from the scene's timeline, not the speed slider: the trip starts when the
layer starts (its "life" start, scene.py) and takes travel_s seconds, so another layer
can start the moment it arrives (life "after": this layer; Effect.arrival below). With
"Again" on it waits pause_s and goes again.

Only the layer's own target is drawn (normally Everywhere), so a route can be cropped
like any other layer.
"""
from __future__ import annotations

import math

from ..color import BLACK, from_light, lerp, palette
from ..effects import EFFECTS, Param, frame_effect

ARRIVE = ["nothing", "flash", "fill"]
WHITE = (1.0, 1.0, 1.0)
FLASH_S = 0.8            # the arrival flash dies away over about this long
FILL_S = 0.6             # the route lights up over this long on "fill"


def order(layout, route) -> list[int]:
    """Strip indexes in the order the light visits them: each part in turn, a run along its
    own bulbs (with the run that continues it), a zone along the lights; a bulb already
    visited is not visited twice. Empty route: the whole house along the lights."""
    if not route:
        return list(range(layout.n))
    seen, out = set(), []
    for name in route:
        r = layout.run(name) if isinstance(name, str) else None
        if r is not None and r.pixels and not layout.zones.get(name):
            # along the run, carrying on into a run that continues it (the Tip); a run that
            # itself continues another goes along its own bulbs only
            idx = [p.i for p in r.pixels] if r.pixels[0].ext else list(r.pixels[0].seq)
        else:
            idx = layout.layer_indices(name)
        for i in idx:
            if i not in seen:
                seen.add(i)
                out.append(i)
    return out


def _order(ctx, route) -> list[int]:
    key = ("path", tuple(route))
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:      # ids are reused after a layout is freed
        return hit[1]
    o = order(ctx.layout, route)
    ctx.cache[key] = (ctx.layout, o)
    return o


def arrival(P: dict) -> float:
    """Seconds from the layer's start until the light reaches the end of the route."""
    return float(P["travel_s"])


@frame_effect("path", "Path", [
    Param("route", "route", [], "Route", help="the parts of the house it goes through, in order; "
                                              "none: the whole house along the lights"),
    Param("colors", "colors", ["#ffb040", "#ff3010"], help="along the route, first part to last"),
    Param("travel_s", "number", 8.0, "Time to get there (s)", 0.5, 120, 0.5,
          help="how long the light takes from the start of the route to the end", role="period"),
    Param("tail", "number", 12, "Tail (bulbs)", 0, 120, 1, help="how far behind the head it still glows"),
    Param("behind", "number", 0.0, "Left lit behind it", 0, 1, 0.05,
          help="0: the route goes dark again behind the tail; 1: it stays fully lit", role="level"),
    Param("arrive", "choice", "flash", "When it gets there", options=ARRIVE,
          help="nothing; flash: the last part flashes white; fill: the whole route lights up"),
    Param("again", "bool", True, "Again", help="go round again after a pause"),
    Param("pause_s", "number", 3.0, "Pause before going again (s)", 0, 60, 0.5),
], "A light travels through the parts of the house in the order you pick, like a fuse, "
   "and flashes or fills the route when it gets there. Other layers can start when it arrives.",
   group="Along the lights")
def path(t, ctx, P, st):
    out = [BLACK] * ctx.layout.n
    seq = _order(ctx, P["route"])
    n = len(seq)
    if not n:
        return out
    trip = max(0.5, P["travel_s"])
    since = P.get("_since", t)
    if since < 0:
        return out
    if P["again"]:
        since %= trip + max(0.0, P["pause_s"])
    head = since / trip * (n - 1) if n > 1 else since / trip
    after = since - trip                          # seconds since it arrived (< 0: on the way)
    tail, behind = max(0.0, P["tail"]), max(0.0, min(1.0, P["behind"]))
    cols, mine = P["colors"], set(ctx.idx)
    fill = 0.0
    if after >= 0 and P["arrive"] == "fill":
        fill = min(1.0, after / FILL_S)
    flash = math.exp(-after / FLASH_S * 3.0) if after >= 0 and P["arrive"] == "flash" else 0.0
    last = set()
    if flash > 0.003:
        # the last part of the route: the bulbs of the last name (the whole route if none)
        tail_n = len(_order(ctx, P["route"][-1:])) if P["route"] else n
        last = set(seq[max(0, n - tail_n):])
    for k, i in enumerate(seq):
        if i not in mine:
            continue
        d = head - k                               # how far the head is past this bulb
        if d < -1.0:
            v = 0.0
        elif d < 0.0:
            v = from_light(1.0 + d)                # the head gliding onto it
        elif tail > 0:
            v = max(0.0, 1.0 - d / tail)
        else:
            v = 1.0 if d < 1.0 else 0.0
        if d >= 0:
            v = max(v, behind)
        v = max(v, fill)
        c = palette(cols, k / max(1, n - 1), cyclic=False) if len(cols) > 1 else cols[0]
        if v <= 0.0 and not (flash and i in last):
            continue
        c = (c[0] * v, c[1] * v, c[2] * v)
        if flash and i in last:
            c = lerp(c, WHITE, flash)
        out[i] = c
    return out


EFFECTS["path"].arrival = arrival
# left on Cover it still lets the look under it show where it is dark (a fuse over a scene)
EFFECTS["path"].normal_blend = lambda P: "lighten"
