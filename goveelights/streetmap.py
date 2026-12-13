"""Map from the street: place the bulbs on the house without a clear camera view
(More -> Map from the street). See docs/MAPPING.md.

Camera mapping needs a clear view of every bulb; a big tree in the yard hides half the
house. This works from wherever you can see a corner:

  landmarks     the house shows one bright bulb; you step it (+1, +10, -1, -10) until it
                sits on a corner, a peak or the end of the porch, then tap which landmark
                that is. Bulbs are evenly spaced along a run, so the bulbs between two
                landmarks fall on the straight line between them.
  measurements  optional tape-measure lengths (a wall, a gable's width and height, the
                porch, the garage, the bulb spacing) make the proportions true where nothing
                else can (the zigzag's row gap, so pictures on the Peak are not squashed).
  photo         optional: one daytime photo from anywhere, even partial or from off to one
                side; tap where the lit bulb (or a landmark) is. Its proportions count like a
                measurement (its perspective is worked out from the taps).
  camera        bulbs the camera did see (camera mapping, also part of the house) stay
                exactly where it put them and anchor the rest.

Everything goes into one fit. The unknowns are the landmarks' positions (plus each run's
bulb spacing, the feet-to-layout scale and each photo's placement); every source adds
straight-line equations with an uncertainty:

  drawing   the house drawing (layouts/house.json, or the geometry the app had when the
            street map started) as an elastic sketch: each stretch keeps its direction
            (stiff) and roughly its length (soft); neighbouring runs stay together.
  bulbs     on a run anything measured: each stretch's length = its bulbs x the run's one
            spacing (tight between marked corners, looser where the bulb count is a guess).
            A run nothing measured stays exactly as drawn.
  tape      length / width / height between landmarks = feet x scale.
  photo     a tapped point = the photo's own perspective (a plane-to-plane projective map:
            scale, turn, offset, and the foreshortening of a photo taken off to one side)
            applied to the tap.
  camera    a landmark on a camera-mapped bulb sits where the camera saw it.

A weighted least-squares solve (a few rounds: re-straightened lengths, and taps or marks
that don't agree with the rest count less) gives the positions and, from the same maths,
how sure each section is ("about +/- 1 bulb"). Nothing changes on the house until "Use
this map"; the camera card's "Undo last" steps back the last map of either kind.

Config (cfg.data["street_map"]):
  outline   {mac: {"count", "knots", "hidden"}}  the drawing each run had when the street
            map started (the landmarks are its corners; frozen so they keep their ids)
  marks     {mac: {landmark id: bulb}}           physical bulb index on each landmark
  measures  {measure id: {"ft": float, "text": str}}
  photos    [{"id", "w", "h", "taps": [[mac, bulb, x, y], ...]}]
  applied   {landmark id: bulb}                  where zone edges were moved to last time
  cleared   {mac: run name}                      marks dropped because the run's bulbs changed
Per device entry: "camera_mapped": [[from, to], ...] physical bulbs the camera measured.
"""
from __future__ import annotations

import json
import math
import re

from .layout import ASPECT_RANGE, Run

KEY = "street_map"
MAX_PHOTOS = 3
MAX_TAPS = 120
MOVE = 0.1                     # a run is rewritten only if one of its bulbs moves more than this (bulb spacings)
MAX_CORNERS = 16               # corners found on a camera-mapped run (named ones come on top)
MAX_PHOTO_SIDE = 20000         # pixels
SQUARE = 0.15                  # placing a photo: its stretch / shear beyond plain scale and turn (share of its scale)
TILT = 0.3                     # ... and its perspective, in its own unit frame (about a photo 35 degrees off square)
FREE = 3.0                     # the same two in the solve, once placed: all but free
HUBER = 3.0                    # robust rounds: a photo tap or camera point this many bulb spacings
                               # from where the rest puts it counts half (a wrong tap fades out)


# ======================================================================= lengths
_UNIT = {"ft": 1.0, "feet": 1.0, "foot": 1.0, "'": 1.0, "in": 1 / 12, "inch": 1 / 12, "inches": 1 / 12,
         '"': 1 / 12, "m": 3.28084, "metre": 3.28084, "meter": 3.28084, "metres": 3.28084,
         "meters": 3.28084, "cm": 0.0328084, "mm": 0.00328084}
_PART = re.compile(r"\s*(\d+(?:[.,]\d+)?)\s*(ft|feet|foot|inches|inch|in|metres|meters|metre|meter|mm|cm|m|'|\"|″|′)?")


def parse_length(text, default: str = "ft") -> float:
    """A tape-measure reading in feet: "24", "24.5", "24' 6\"", "24 ft 6 in", "6 in",
    "7.3 m", "730 cm". A bare number is in `default` units ("ft", or "in" for a bulb
    spacing). Raises ValueError on anything else."""
    s = str(text or "").strip().lower().replace("″", '"').replace("′", "'").replace("''", '"')
    if not s:
        raise ValueError("empty")
    pos, total, parts = 0, 0.0, 0
    while pos < len(s):
        m = _PART.match(s, pos)
        if not m or m.end() == pos:
            raise ValueError(f"can't read {text!r}: write it like 24' 6\" or 7.3 m")
        num = float(m.group(1).replace(",", "."))
        unit = m.group(2)
        if unit is None:
            # "24' 6": a bare number after feet is inches
            unit = "in" if parts and default == "ft" else default
        total += num * _UNIT[unit]
        parts += 1
        pos = m.end()
        while pos < len(s) and s[pos] in " ,+":
            pos += 1
    if not (0 < total < 1000):
        raise ValueError(f"{text!r} is not a believable length")
    return total


def say_length(ft: float) -> str:
    """Feet and inches the way a tape reads: 24' 6\", 10 in."""
    if ft < 2:
        return f"{ft * 12:.1f} in".replace(".0 in", " in")
    whole = int(ft)
    inch = round((ft - whole) * 12)
    if inch == 12:
        whole, inch = whole + 1, 0
    return f"{whole}' {inch}\"" if inch else f"{whole}'"


# ======================================================================= storage
def state(cfg) -> dict:
    v = cfg.data.get(KEY)
    if not isinstance(v, dict):
        v = cfg.data[KEY] = {}
    for k, d in (("outline", dict), ("marks", dict), ("measures", dict), ("photos", list), ("applied", dict),
                 ("cleared", dict)):
        if not isinstance(v.get(k), d):
            v[k] = d()
    return v


def camera_ranges(d: dict, run: Run | None = None) -> list[list[int]]:
    """Physical bulb ranges the camera measured on this run: the device entry's record
    (camera mapping writes it), or for a run mapped before that record existed, the whole
    run when its geometry has a knot for most bulbs (as hexcanvas decides)."""
    n = int(d.get("pixel_count") or 0)
    v = d.get("camera_mapped")
    if isinstance(v, list):
        out = []
        for r in v:
            try:
                a, b = int(r[0]), int(r[1])
            except (TypeError, ValueError, IndexError):
                continue
            a, b = max(0, min(a, b)), min(n - 1, max(a, b)) if n else max(a, b)
            if a <= b:
                out.append([a, b])
        return sorted(out)
    if d.get("geometry_guess"):
        return []
    knots = {int(k[0]) for k in d.get("geometry") or () if isinstance(k, (list, tuple)) and len(k) >= 3}
    shown = n - len(set(d.get("hidden") or []))
    if n and shown > 0 and len(knots) >= 0.6 * shown:
        return [[0, n - 1]]
    return []


def merge_ranges(ranges, gap: int = 0) -> list[list[int]]:
    out = []
    for a, b in sorted([int(a), int(b)] for a, b in ranges):
        if out and a <= out[-1][1] + 1 + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def ranges_of(bulbs, gap: int = 8) -> list[list[int]]:
    """Consecutive runs of bulb indexes (gaps up to `gap` bridged, as camera mapping
    interpolates across them)."""
    return merge_ranges([[k, k] for k in bulbs], gap)


def _in(k: int, ranges) -> bool:
    return any(a <= k <= b for a, b in ranges)


# ======================================================================= the outline
def _positions(knots, count) -> list[tuple[float, float]]:
    return Run(mac="", name="", count=count, geometry=knots).positions()


def _visible(count: int, hidden) -> list[int]:
    hid = set(hidden or ())
    return [k for k in range(count) if k not in hid]


def _dp(idx: list[int], pos, tol: float) -> list[int]:
    """Douglas-Peucker on a chain of bulb indexes: the corners of the polyline."""
    if len(idx) <= 2:
        return list(idx)
    a, b = idx[0], idx[-1]
    ax, ay = pos[a]
    bx, by = pos[b]
    L = math.hypot(bx - ax, by - ay)
    best, at = -1.0, None
    for k in idx[1:-1]:
        px, py = pos[k]
        d = (abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / L) if L > 1e-9 else math.hypot(px - ax, py - ay)
        if d > best:
            best, at = d, k
    if best <= tol:
        return [a, b]
    j = idx.index(at)
    return _dp(idx[:j + 1], pos, tol)[:-1] + _dp(idx[j:], pos, tol)


def outline_of(cfg, run: Run) -> dict | None:
    """The run's frozen drawing (made from its geometry the first time it's needed).
    None for a run with no drawing at all (it sits on a placeholder line)."""
    sm = state(cfg)
    o = sm["outline"].get(run.mac)
    if (isinstance(o, dict) and o.get("count") == run.count and isinstance(o.get("knots"), list)
            and o.get("hidden") == sorted(run.hidden)):
        return o
    if not run.geometry:
        return None
    knots = []
    for k in run.geometry:
        try:
            knots.append([int(k[0]), float(k[1]), float(k[2])])
        except (TypeError, ValueError, IndexError):
            continue
    if not knots:
        return None
    o = {"count": run.count, "knots": knots, "hidden": sorted(run.hidden)}
    sm["outline"][run.mac] = o
    if sm["marks"].pop(run.mac, None):           # another bulb count: old marks mean nothing (say so)
        sm["cleared"][run.mac] = run.name
    return o


def _corners(pos, lo: int, hi: int) -> list[int]:
    """The corners of a camera-mapped run: Douglas-Peucker on lightly smoothed positions,
    with a tolerance above the camera's own scatter, at most MAX_CORNERS of them (so a
    noisy map doesn't turn every wobble into a corner)."""
    idx = list(range(lo, hi + 1))
    if len(idx) < 5:
        return idx
    sm_ = {}
    for k in idx:
        ks = [q for q in range(k - 2, k + 3) if lo <= q <= hi]
        sm_[k] = (sum(pos[q][0] for q in ks) / len(ks), sum(pos[q][1] for q in ks) / len(ks))
    sm_[lo], sm_[hi] = pos[lo], pos[hi]
    # the scatter: the median second difference (a straight, even run has none)
    d2 = sorted(math.hypot(pos[k - 1][0] - 2 * pos[k][0] + pos[k + 1][0], pos[k - 1][1] - 2 * pos[k][1] + pos[k + 1][1])
                for k in idx[1:-1])
    noise = d2[len(d2) // 2] / 2.88 if d2 else 0.0
    tol = max(0.4, 4 * noise / math.sqrt(5))
    pts = _dp(idx, sm_, tol)
    while len(pts) > MAX_CORNERS:
        tol *= 1.3
        pts = _dp(idx, sm_, tol)
    return pts


def _tip_names(run: Run, pts: list[int], pos, tip: dict) -> dict[int, str] | None:
    """A Tip's landmarks by its rows (Fourth run -> on top of the Peak): "Tip: 7-bulb row,
    left end", "Tip: the top bulb"."""
    try:
        rows = [int(n) for n in tip.get("rows") or ()]
    except (TypeError, ValueError):
        return None
    if not rows:
        return None
    nm, out, k = run.name, {}, 0
    for j, n in enumerate(rows):
        a, b = k, k + n - 1
        k += n
        last = j == len(rows) - 1
        for q in pts:
            if not a <= q <= b:
                continue
            if n == 1:
                out[q] = f"{nm}: the top bulb" if last else f"{nm}: 1-bulb row"
                continue
            other = b if q == a else a
            side = "left" if pos[q][0] <= pos[other][0] else "right"
            out[q] = f"{nm}: {n}-bulb row, {side} end" if q in (a, b) else f"{nm}: {n}-bulb row, bulb {q - a + 1}"
    for q in pts:
        out.setdefault(q, f"{nm}: bulb {q + 1}")
    if pts:
        out[pts[0]] += " (bulb 1)" if pts[0] == 0 else ""
    return out


def _house_specs(cfg) -> tuple[dict, list]:
    """This house's landmark names and measurements from layouts/house.json, when its
    boxes are this config's: ({(mac, bulb): name}, [measure spec with macs])."""
    try:
        from .config import HOUSE_LAYOUT
        if not HOUSE_LAYOUT.exists():
            return {}, []
        data = json.loads(HOUSE_LAYOUT.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, ImportError):
        return {}, []
    return house_specs(data, cfg)


def house_specs(data: dict, cfg) -> tuple[dict, list]:
    devs = data.get("devices") if isinstance(data, dict) else None
    if not isinstance(devs, dict) or not set(devs) & set(cfg.devices):
        return {}, []
    mac_of = {}
    for m, e in devs.items():
        if isinstance(e, dict) and m in cfg.devices and e.get("name"):
            mac_of[e["name"]] = m
    names = {}
    for e in data.get("landmarks") or []:
        try:
            m = mac_of.get(e["run"])
            if m:
                names[(m, int(e["bulb"]))] = str(e["name"])
        except (KeyError, TypeError, ValueError):
            continue
    meas = []
    for e in data.get("measures") or []:
        try:
            ma, mb = mac_of.get(e["a"][0]), mac_of.get((e.get("b") or e["a"])[0])
            if not ma or not mb:
                continue
            meas.append({"id": str(e["id"]), "name": str(e["name"]), "kind": str(e["kind"]),
                         "a": f"{ma}#{int(e['a'][1])}", "b": f"{mb}#{int((e.get('b') or e['a'])[1])}",
                         "mac": ma, "top": bool(e.get("top", True))})
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    return names, meas


def _zigzag_rows(pts: list[int], pos) -> list[tuple[int, int]]:
    """A zigzag's rows as (first, last) landmark pairs, bottom first; [] if the run is not
    a zigzag (three or more level stretches of 3+ bulbs, running alternate ways)."""
    rows = []
    for a, b in zip(pts, pts[1:]):
        dx, dy = pos[b][0] - pos[a][0], pos[b][1] - pos[a][1]
        if b - a >= 3 and abs(dy) <= 0.25 * abs(dx):
            rows.append((a, b, 1 if dx > 0 else -1))
    if len(rows) < 3 or any(r1[2] == r2[2] for r1, r2 in zip(rows, rows[1:])):
        return []
    return [(a, b) for a, b, _ in rows]


def _auto_names(run: Run, pts: list[int], pos) -> dict[int, str]:
    """Plain names for a run's landmarks from the shape of its drawing."""
    nm = run.name
    out = {pts[0]: f"{nm}: bulb 1 end (next to the box)"}
    if len(pts) > 1:
        out[pts[-1]] = f"{nm}: far end"
    rows = _zigzag_rows(pts, pos)
    if rows:
        for r, (a, b) in enumerate(rows, 1):
            left, right = (a, b) if pos[a][0] < pos[b][0] else (b, a)
            row = "bottom row" if r == 1 else "top row" if r == len(rows) else f"row {r}"
            out[left] = f"{nm}: {row}, left end" + (" (bulb 1)" if left == pts[0] else "")
            out[right] = f"{nm}: {row}, right end" + (" (bulb 1)" if right == pts[0] else "")
        for k in pts:
            out.setdefault(k, f"{nm}: bend between rows")
        return out
    inner = pts[1:-1]
    kinds = {}
    for j, k in enumerate(pts[1:-1], 1):
        near = [pos[q][1] for q in pts[max(0, j - 2):j + 3] if q != k]
        side = (pos[pts[j - 1]][1], pos[pts[j + 1]][1])
        y = pos[k][1]
        kinds[k] = "top of a peak" if y >= max(near) and y > min(side) + 1.0 else \
            "bottom of a dip" if y <= min(near) and y < min(side) - 0.5 else "corner"
    for kind in ("top of a peak", "bottom of a dip", "corner"):
        same = sorted((k for k in inner if kinds[k] == kind), key=lambda k: pos[k][0])
        for j, k in enumerate(same, 1):
            out[k] = f"{nm}: {kind}" + (f" near bulb {k + 1}" if len(same) > 1 else "")
    return out


def landmarks(cfg, layout) -> list[dict]:
    """Every run's landmarks (the corners of its drawing), in bulb order per run:
    {"id", "mac", "run", "bulb0" (the drawing's bulb), "x0", "y0" (its place in the
    drawing), "name", "offer" (listed in the app), "row" (zigzag row, or None)}."""
    names, _ = _house_specs(cfg)
    out = []
    for r in layout.runs:
        o = outline_of(cfg, r)
        if o is None:
            continue
        vis = _visible(r.count, o["hidden"])
        if not vis:
            continue
        pos = _positions(o["knots"], r.count)
        lo, hi = vis[0], vis[-1]
        kn = sorted({int(k[0]) for k in o["knots"]})
        dense = len(kn) >= 0.6 * len(vis)
        own = {k: v for (m, k), v in names.items() if m == r.mac and lo <= k <= hi and k not in r.hidden}
        if dense:                                    # a camera-mapped run: its corners, and the named ones
            found = _corners(pos, lo, hi)
            pts = sorted(set(own) | {lo, hi} | {k for k in found if all(abs(k - q) > 2 for q in own)})
        else:                                        # a drawing: every knot was put there on purpose
            pts = sorted({lo, hi} | {k for k in kn if lo < k < hi})
        tip = (cfg.devices.get(r.mac) or {}).get("tip")
        auto = _tip_names(r, pts, pos, tip) if isinstance(tip, dict) else None
        auto = auto or _auto_names(r, pts, pos)
        rows = {}
        for j, (a, b) in enumerate(_zigzag_rows(pts, pos)):
            rows[a] = rows[b] = j
        for k in pts:
            out.append({"id": f"{r.mac}#{k}", "mac": r.mac, "run": r.name, "bulb0": k, "lo": lo, "hi": hi,
                        "x0": pos[k][0], "y0": pos[k][1], "name": own.get(k) or auto[k],
                        "offer": (k in own if own else True) and k not in r.hidden, "row": rows.get(k)})
    return out


# ======================================================================= marks
def marks(cfg) -> dict:
    return state(cfg)["marks"]


def _fixed(ls: list[dict], m: dict) -> dict[int, int]:
    """{drawing bulb: physical bulb} of a run's landmarks whose bulb is known: the marked
    ones, and the run's first and last bulbs you can see (they are those bulbs whatever
    the drawing says)."""
    known = {lm["bulb0"]: int(m[lm["id"]]) for lm in ls if lm["id"] in m}
    for lm in (ls[0], ls[-1]):
        if lm["bulb0"] in (lm["lo"], lm["hi"]):
            known.setdefault(lm["bulb0"], lm["bulb0"])
    return known


def estimate_bulbs(lms: list[dict], mk: dict) -> dict[str, int]:
    """The bulb on each landmark: its mark (the run's first and last bulbs are known
    anyway), else the drawing's bulb moved by as much as the known landmarks either side
    of it moved, in proportion. Kept in order, at least one bulb apart where there's room."""
    out = {}
    by_run: dict[str, list[dict]] = {}
    for lm in lms:
        by_run.setdefault(lm["mac"], []).append(lm)
    for mac, ls in by_run.items():
        m = mk.get(mac) or {}
        known = sorted(_fixed(ls, m).items())
        est, fixed = [], []
        for lm in ls:
            b0 = lm["bulb0"]
            k = next((b for a, b in known if a == b0), None)
            if k is not None:
                est.append(k)
                fixed.append(True)
                continue
            lo = max((kb for kb in known if kb[0] < b0), default=None)
            hi = min((kb for kb in known if kb[0] > b0), default=None)
            if lo and hi:
                f = (b0 - lo[0]) / (hi[0] - lo[0])
                b = round(b0 + (1 - f) * (lo[1] - lo[0]) + f * (hi[1] - hi[0]))
            elif lo or hi:
                k = lo or hi
                b = b0 + (k[1] - k[0])
            else:
                b = b0
            est.append(min(max(b, lm["lo"]), lm["hi"]))
            fixed.append(False)
        for i in range(1, len(ls)):                  # in order: forwards ...
            if not fixed[i] and est[i] <= est[i - 1]:
                est[i] = est[i - 1] + 1
        for i in range(len(ls) - 2, -1, -1):         # ... and back from the end
            if not fixed[i] and est[i] >= est[i + 1]:
                est[i] = est[i + 1] - 1
        for i, lm in enumerate(ls):
            out[lm["id"]] = min(max(est[i], lm["lo"]), lm["hi"])
    return out


def tail_notes(lms: list[dict], mk: dict, layout) -> list[str]:
    """When the marks put more bulbs before the run's last mark than the drawing has (or
    fewer before its first), the bulbs past it are squeezed against the hidden ones: say
    so, as hidden bulbs that are really on the house are the usual reason."""
    out = []
    by_run: dict[str, list[dict]] = {}
    for lm in lms:
        by_run.setdefault(lm["mac"], []).append(lm)
    for mac, ls in by_run.items():
        m = mk.get(mac) or {}
        r = layout.run(mac)
        own = [lm for lm in ls if lm["id"] in m]
        if not own or r is None:
            continue
        last, first = own[-1], own[0]
        lo, hi = ls[0]["lo"], ls[0]["hi"]
        s = int(m[last["id"]]) - last["bulb0"]
        if s > 0 and hi < r.count - 1 and last["bulb0"] != hi:
            out.append(f"{r.name}: your marks put {s} more bulb{'s' if s > 1 else ''} before {last['name']} than the "
                       f"drawing has, so the stretch after it is squeezed. Bulbs {hi + 2} to {r.count} are set as hidden "
                       f"(not on the house): if some of them really are on the house, check them with Bulb check.")
        s = int(m[first["id"]]) - first["bulb0"]
        if s < 0 and lo > 0 and first["bulb0"] != lo:
            out.append(f"{r.name}: your marks put {-s} fewer bulb{'s' if s < -1 else ''} before {first['name']} than the "
                       f"drawing has. Bulbs 1 to {lo} are set as hidden (not on the house): if some of them really are "
                       f"on the house, check them with Bulb check.")
    return out


def set_mark(cfg, layout, lid: str, bulb: int | None) -> dict:
    """Mark the landmark `lid` at physical bulb `bulb` (None clears it). Refuses a bulb
    that is hidden, past the end, or out of order with the run's other marks."""
    lms = {lm["id"]: lm for lm in landmarks(cfg, layout)}
    lm = lms.get(lid)
    if lm is None:
        raise ValueError("that landmark isn't on the house any more: reload the page")
    r = layout.run(lm["mac"])
    mk = state(cfg)["marks"].setdefault(lm["mac"], {})
    if bulb is None:
        mk.pop(lid, None)
        if not mk:
            state(cfg)["marks"].pop(lm["mac"], None)
        cfg.save()
        return lm
    bulb = int(bulb)
    if not 0 <= bulb < r.count:
        raise ValueError(f"{r.name} has bulbs 1 to {r.count}")
    if bulb in r.hidden:
        raise ValueError(f"bulb {bulb + 1} on {r.name} is hidden (not on the house)")
    for end in (lm["lo"], lm["hi"]):                # the first and last bulbs are their own corners
        e = next((o for o in lms.values() if o["mac"] == lm["mac"] and o["bulb0"] == end), None)
        if e is not None and e["id"] != lid and bulb == end:
            raise ValueError(f"bulb {bulb + 1} is {e['name']}: pick the bulb on this corner")
    for oid, ob in mk.items():
        o = lms.get(oid)
        if o is None or oid == lid:
            continue
        if ob == bulb:
            raise ValueError(f"bulb {bulb + 1} is already marked as {o['name']}")
        if (o["bulb0"] < lm["bulb0"]) != (ob < bulb):
            raise ValueError(f"that's out of order: {o['name']} is bulb {ob + 1}. The landmarks go in order "
                             f"along the run; check the bulb, or clear that mark first")
    mk[lid] = bulb
    state(cfg)["cleared"].pop(lm["mac"], None)
    cfg.save()
    return lm


# ======================================================================= measurements
def measures(cfg, layout, lms: list[dict] | None = None) -> list[dict]:
    """The measurements worth taking on this house: this house's own list
    (layouts/house.json "measures") or ones made from the drawing's shape: the longer
    straight stretches, each peak's width and height, a zigzag's height and bottom-row
    width, and the bulb spacing. {"id", "name", "kind" (dist / dx / dy / pitch), "a",
    "b" (landmark ids), "mac", "top" (worth doing first)}."""
    lms = lms if lms is not None else landmarks(cfg, layout)
    ids = {lm["id"] for lm in lms}
    _, own = _house_specs(cfg)
    own = [m for m in own if m["a"] in ids and m["b"] in ids]
    if own:
        return own
    out = []
    by_run: dict[str, list[dict]] = {}
    for lm in lms:
        by_run.setdefault(lm["mac"], []).append(lm)
    gauge = _gauge(layout, by_run)
    for mac, ls in by_run.items():
        run = ls[0]["run"]
        rows = sorted({lm["row"] for lm in ls if lm["row"] is not None})
        if rows:
            r0 = [lm for lm in ls if lm["row"] == rows[0]]
            rt = [lm for lm in ls if lm["row"] == rows[-1]]
            out.append({"id": f"dy:{r0[0]['id']}:{rt[0]['id']}", "name": f"{run}: height from the bottom row to the top row",
                        "kind": "dy", "a": r0[0]["id"], "b": rt[0]["id"], "mac": mac, "top": True})
            out.append({"id": f"dist:{r0[0]['id']}:{r0[-1]['id']}", "name": f"{run}: bottom row, end to end",
                        "kind": "dist", "a": r0[0]["id"], "b": r0[-1]["id"], "mac": mac, "top": True})
            continue
        for a, b in zip(ls, ls[1:]):
            if b["bulb0"] - a["bulb0"] >= 6:
                out.append({"id": f"dist:{a['id']}:{b['id']}", "name": f"{_short(a, run)} to {_short(b, run)}",
                            "kind": "dist", "a": a["id"], "b": b["id"], "mac": mac, "top": b["bulb0"] - a["bulb0"] >= 15})
        for j in range(1, len(ls) - 1):
            p, a, b = ls[j], ls[j - 1], ls[j + 1]
            if p["y0"] > max(a["y0"], b["y0"]) + 1.0:
                out.append({"id": f"dx:{a['id']}:{b['id']}", "name": f"{_short(p, run)}: width, foot to foot",
                            "kind": "dx", "a": a["id"], "b": b["id"], "mac": mac, "top": True})
                low = a if a["y0"] <= b["y0"] else b
                out.append({"id": f"dy:{low['id']}:{p['id']}", "name": f"{_short(p, run)}: height above its foot",
                            "kind": "dy", "a": low["id"], "b": p["id"], "mac": mac, "top": True})
    if gauge:
        g = by_run[gauge]
        out.append({"id": f"pitch:{gauge}", "name": f"Bulb spacing on {g[0]['run']} (centre to centre)",
                    "kind": "pitch", "a": g[0]["id"], "b": g[0]["id"], "mac": gauge, "top": True})
    return out


def _short(lm: dict, run: str) -> str:
    n = lm["name"]
    return n[len(run) + 2:] if n.startswith(run + ": ") else n


def set_measures(cfg, layout, values: dict) -> list[str]:
    """Save tape readings {measure id: text}; an empty text clears one. Returns the ids
    that couldn't be read (the others are saved)."""
    known = {m["id"]: m for m in measures(cfg, layout)}
    sm = state(cfg)["measures"]
    bad = []
    for mid, text in (values or {}).items():
        m = known.get(str(mid))
        if m is None:
            continue
        text = str(text or "").strip()
        if not text:
            sm.pop(m["id"], None)
            continue
        try:
            ft = parse_length(text, "in" if m["kind"] == "pitch" else "ft")
        except ValueError:
            bad.append(m["id"])
            continue
        if m["kind"] == "pitch" and ft > 5:
            bad.append(m["id"])
            continue
        sm[m["id"]] = {"ft": round(ft, 5), "text": text[:30]}
    cfg.save()
    return bad


# ======================================================================= photos
def set_photo(cfg, pid: str, w: int, h: int, taps: list | None, layout=None) -> dict | None:
    """Save one photo's taps [[mac, bulb, x, y], ...] (x, y in the photo's pixels); taps
    None (or empty) removes the photo. Up to MAX_PHOTOS photos."""
    sm = state(cfg)
    try:
        w, h = int(w), int(h)
    except (TypeError, ValueError):
        w = h = 0
    if taps and not (1 <= w <= MAX_PHOTO_SIDE and 1 <= h <= MAX_PHOTO_SIDE):
        raise ValueError(f"that photo size ({w} x {h}) can't be right: pick the photo again")
    pid = str(pid)[:40]
    ph = [p for p in sm["photos"] if isinstance(p, dict) and p.get("id") != pid]
    clean = []
    for t in taps or []:
        try:
            mac, k, x, y = str(t[0]), int(t[1]), float(t[2]), float(t[3])
        except (TypeError, ValueError, IndexError):
            continue
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        if layout is not None:
            r = layout.run(mac)
            if r is None or not 0 <= k < r.count:
                continue
        clean = [c for c in clean if (c[0], c[1]) != (mac, k)] + [[mac, k, round(x, 1), round(y, 1)]]
    out = None
    if clean:
        if len(ph) >= MAX_PHOTOS:
            raise ValueError(f"up to {MAX_PHOTOS} photos: remove one first")
        out = {"id": pid, "w": int(w), "h": int(h), "taps": clean[-MAX_TAPS:]}
        ph.append(out)
    sm["photos"] = ph
    cfg.save()
    return out


# ======================================================================= the fit
class _Solver:
    """Weighted linear least squares over a handful of unknowns (normal equations,
    Cholesky). Rows are kept so they can be re-weighted and re-linearised."""

    def __init__(self):
        self.n = 0
        self.rows: list[dict] = []

    def var(self) -> int:
        self.n += 1
        return self.n - 1

    def row(self, coeffs: dict, rhs: float, sigma: float, kind: str = "", ref=None, robust: bool = False,
            build=None):
        r = {"c": coeffs, "rhs": rhs, "s": max(1e-6, sigma), "kind": kind, "ref": ref, "robust": robust,
             "w": 1.0, "build": build}
        self.rows.append(r)
        return r

    def solve(self) -> tuple[list[float], list[list[float]]]:
        n = self.n
        N = [[0.0] * n for _ in range(n)]
        b = [0.0] * n
        for r in self.rows:
            wt = r["w"] / (r["s"] * r["s"])
            items = [(i, a) for i, a in r["c"].items() if a]
            for i, a in items:
                b[i] += wt * a * r["rhs"]
                Ni = N[i]
                for j, c in items:
                    Ni[j] += wt * a * c
        L = _cholesky(N)
        return _chol_solve(L, b), L

    @staticmethod
    def value(r: dict, x: list[float]) -> float:
        return sum(a * x[i] for i, a in r["c"].items()) - r["rhs"]


def _cholesky(A):
    n = len(A)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        Li = L[i]
        for j in range(i + 1):
            Lj = L[j]
            s = A[i][j] - sum(Li[k] * Lj[k] for k in range(j))
            if i == j:
                Li[i] = math.sqrt(max(s, 1e-12))
            else:
                Li[j] = s / Lj[j]
    return L


def _chol_solve(L, b):
    n = len(L)
    y = [0.0] * n
    for i in range(n):
        y[i] = (b[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (y[i] - sum(L[k][i] * x[k] for k in range(i + 1, n))) / L[i][i]
    return x


class _Cov:
    """Entries of the inverse normal matrix (the unknowns' covariance), from L^-1:
    cov(i, j) = sum over k of Li[k][i] * Li[k][j]."""

    def __init__(self, L):
        n = len(L)
        Li = [[0.0] * n for _ in range(n)]
        for j in range(n):
            Li[j][j] = 1.0 / L[j][j]
            for i in range(j + 1, n):
                Li[i][j] = -sum(L[i][k] * Li[k][j] for k in range(j, i)) / L[i][i]
        self.Li, self.n = Li, n

    def __call__(self, i: int, j: int) -> float:
        Li = self.Li
        return sum(Li[k][i] * Li[k][j] for k in range(max(i, j), self.n))


def _gauge(layout, by_run: dict) -> str | None:
    """The run whose bulb spacing is the layout's unit: the first drawn, non-zigzag run
    (the roofline), else the first run with landmarks."""
    for r in layout.runs:
        ls = by_run.get(r.mac)
        if ls and not r.guess and not any(lm["row"] is not None for lm in ls) and not r.extends:
            return r.mac
    for r in layout.runs:
        if by_run.get(r.mac):
            return r.mac
    return None


def _unit(dx: float, dy: float) -> tuple[float, float]:
    L = math.hypot(dx, dy)
    return (dx / L, dy / L) if L > 1e-9 else (1.0, 0.0)


def _evidence(layout, by_run: dict, mk: dict, cam: dict, taken: dict, meas: dict, lid: dict, photos) -> set[str]:
    """The runs something measured: their own marks, tape, photo taps or camera points. A
    run that carries another one on (the Tip on the Peak) counts with it. The others stay
    exactly as they are."""
    ev = {mac for mac in by_run if mk.get(mac) or cam.get(mac)}
    for k in taken:
        for e in ("a", "b"):
            if meas[k][e] in lid:
                ev.add(lid[meas[k][e]]["mac"])
    for ph in photos:
        for t in ph.get("taps") or []:
            if t and t[0] in by_run:
                ev.add(t[0])
    for _ in range(3):
        for r in layout.runs:
            h = layout.run(r.extends) if r.extends else None
            if h is not None and r.mac in by_run and h.mac in by_run and (r.mac in ev) != (h.mac in ev):
                ev |= {r.mac, h.mac}
    return ev


def fit(cfg, layout) -> dict:
    """Combine the drawing, the marks, the tape, the photos and the camera into new
    positions. Returns {"points": {id: (x, y)}, "bulbs": {id: bulb}, "knots": {mac: knots}
    (runs something measured), "sections": [...], "problems": [...], "notes": [...],
    "spacing_ft", "scale", "aspect": {...} or None, "measured": [mac...],
    "used": {"marks", "measures", "taps", "camera"}}. Changes nothing."""
    lms = landmarks(cfg, layout)
    sm = state(cfg)
    mk = sm["marks"]
    bulbs = estimate_bulbs(lms, mk)
    by_run: dict[str, list[dict]] = {}
    for lm in lms:
        by_run.setdefault(lm["mac"], []).append(lm)
    lid = {lm["id"]: lm for lm in lms}
    S = _Solver()
    P = {lm["id"]: (S.var(), S.var()) for lm in lms}
    gauge = _gauge(layout, by_run)
    meas = {m["id"]: m for m in measures(cfg, layout, lms)}
    taken = {k: v for k, v in sm["measures"].items() if k in meas and isinstance(v, dict) and v.get("ft")}

    # ---- each run: its spacing in layout units, from the drawing
    pitch0, pv, cam, cur = {}, {}, {}, {}
    for mac, ls in by_run.items():
        r = layout.run(mac)
        d = cfg.devices.get(mac, {})
        steps = []
        for a, b in zip(ls, ls[1:]):
            n = b["bulb0"] - a["bulb0"]
            if n >= 3:
                steps.append((math.hypot(b["x0"] - a["x0"], b["y0"] - a["y0"]) / n, n))
        if steps:
            steps.sort()
            half, acc = sum(n for _, n in steps) / 2, 0
            for p, n in steps:                       # the bulb-weighted median
                acc += n
                if acc >= half:
                    pitch0[mac] = p
                    break
        else:
            pitch0[mac] = 1.0
        pv[mac] = S.var()
        sig = 1e-3 if mac == gauge else 0.25
        S.row({pv[mac]: 1.0}, pitch0[mac], sig * pitch0[mac], "pitch-prior", mac)
        cam[mac] = camera_ranges(d, r)
        cur[mac] = r.positions()
    measured = _evidence(layout, by_run, mk, cam, taken, meas, lid, sm["photos"])
    sized = _evidence(layout, by_run, {}, {}, taken, meas, lid, sm["photos"])   # tape or photo on it

    # ---- the drawing as an elastic sketch
    def link(a, b, along_s, perp_s, kind="drawing", along=True):
        ax, ay = a["x0"], a["y0"]
        bx, by = b["x0"], b["y0"]
        L0 = math.hypot(bx - ax, by - ay)
        ux, uy = _unit(bx - ax, by - ay)
        pa, pb = P[a["id"]], P[b["id"]]
        # a level stretch (an eave, a zigzag row) stays level: houses are built that way
        ps = 0.05 + 0.005 * L0 if abs(uy) < 0.05 and L0 >= 2 else perp_s(L0) if L0 >= 4 else 0.6
        S.row({pb[0]: -uy, pb[1]: ux, pa[0]: uy, pa[1]: -ux}, 0.0, ps, kind, (a["id"], b["id"]))
        if along:
            S.row({pb[0]: ux, pb[1]: uy, pa[0]: -ux, pa[1]: -uy}, L0, along_s(L0), kind, (a["id"], b["id"]))
        return ux, uy

    for mac, ls in by_run.items():
        m = mk.get(mac) or {}
        known = _fixed(ls, m)
        for lm in ls:
            pa = P[lm["id"]]
            S.row({pa[0]: 1.0}, lm["x0"], 30.0, "anchor")
            S.row({pa[1]: 1.0}, lm["y0"], 30.0, "anchor")
        for a, b in zip(ls, ls[1:]):
            n = bulbs[b["id"]] - bulbs[a["id"]]
            # bulbs hang at one spacing along a run: between known bulbs a stretch is its bulbs
            # x that spacing; on a run the tape or a photo measured, so is every other stretch
            # (loosely: its bulb count is the drawing's guess), so they must all agree
            sure = a["bulb0"] in known and b["bulb0"] in known and (a["id"] in m or b["id"] in m)
            use_count = n >= 3 and (sure or mac in sized)
            ux, uy = link(a, b, lambda L: 0.5 + 0.25 * L, lambda L: 0.15 + 0.25 * L, along=not (use_count and sure))
            if use_count:
                p0 = pitch0[mac]

                def build(row, x, a=a, b=b, n=n, mac=mac):
                    pa, pb = P[a["id"]], P[b["id"]]
                    vx, vy = _unit(x[pb[0]] - x[pa[0]], x[pb[1]] - x[pa[1]])
                    row["c"] = {pb[0]: vx, pb[1]: vy, pa[0]: -vx, pa[1]: -vy, pv[mac]: -n}
                pa, pb = P[a["id"]], P[b["id"]]
                S.row({pb[0]: ux, pb[1]: uy, pa[0]: -ux, pa[1]: -uy, pv[mac]: -n}, 0.0,
                      p0 * ((0.3 if sure else 1.5) + 0.005 * n), "count", (a["id"], b["id"], n, sure), build=build)
        for a, b in zip(ls, ls[2:]):                 # second neighbours keep the shape's angles
            link(a, b, None, lambda L: 0.3 + 0.25 * L, along=False)
        # eaves on either side of a gable are at one height: corners drawn level stay level
        level = {}
        for i, lm in enumerate(ls):
            level.setdefault(round(lm["y0"], 1), []).append((i, lm))
        for grp in level.values():
            for (i, a), (j, b) in zip(grp, grp[1:]):
                if j > i + 1:
                    S.row({P[b["id"]][1]: 1.0, P[a["id"]][1]: -1.0}, 0.0, 0.15 + 0.01 * abs(b["x0"] - a["x0"]),
                          "drawing", (a["id"], b["id"], "level"))
        # a zigzag squashed or stretched by the tape keeps its rows' drawn proportions
        at = {lm["bulb0"]: lm for lm in ls}
        rows = _zigzag_rows(sorted(at), {k: (lm["x0"], lm["y0"]) for k, lm in at.items()})
        ys = [(at[a], at[b]) for a, b in rows]
        for r0, r1, r2 in zip(ys, ys[1:], ys[2:]):
            g0 = (r1[0]["y0"] + r1[1]["y0"] - r0[0]["y0"] - r0[1]["y0"]) / 2
            g1 = (r2[0]["y0"] + r2[1]["y0"] - r1[0]["y0"] - r1[1]["y0"]) / 2
            if g0 <= 0 or g1 <= 0:
                continue
            c = {}
            for lm, w in ((r0[0], -g1), (r0[1], -g1), (r1[0], g1 + g0), (r1[1], g1 + g0), (r2[0], -g0), (r2[1], -g0)):
                c[P[lm["id"]][1]] = c.get(P[lm["id"]][1], 0.0) + w / 2
            S.row(c, 0.0, 0.25 * (g0 + g1) / 2, "drawing", ("rows", r1[0]["id"]))
    # neighbouring runs stay together (the Peak inside its gable, the Tip on the Peak)
    seen = set()
    for lm in lms:
        best = {}
        for o in lms:
            if o["mac"] == lm["mac"]:
                continue
            d = math.hypot(o["x0"] - lm["x0"], o["y0"] - lm["y0"])
            if d <= 8.0 and (o["mac"] not in best or d < best[o["mac"]][0]):
                best[o["mac"]] = (d, o)
        for d, o in best.values():
            key = tuple(sorted((lm["id"], o["id"])))
            if key in seen:
                continue
            seen.add(key)
            pa, pb = P[lm["id"]], P[o["id"]]
            s = 0.8 + 0.2 * d
            S.row({pb[0]: 1.0, pa[0]: -1.0}, o["x0"] - lm["x0"], s, "join", key)
            S.row({pb[1]: 1.0, pa[1]: -1.0}, o["y0"] - lm["y0"], s, "join", key)

    # ---- the camera: landmarks on camera-mapped bulbs stay where it saw them
    n_cam = 0
    for lm in lms:
        b = bulbs[lm["id"]]
        if _in(b, cam[lm["mac"]]):
            x, y = cur[lm["mac"]][b]
            pa = P[lm["id"]]
            S.row({pa[0]: 1.0}, x, 0.25, "camera", lm["id"], robust=True)
            S.row({pa[1]: 1.0}, y, 0.25, "camera", lm["id"], robust=True)
            n_cam += 1

    # ---- the tape
    U = None
    if taken:
        U = S.var()
        u0s = []
        for k, v in taken.items():
            m = meas[k]
            a, b = lid[m["a"]], lid[m["b"]]
            if m["kind"] == "pitch":
                u0s.append(pitch0[m["mac"]] / v["ft"])
            else:
                L0 = {"dist": math.hypot(b["x0"] - a["x0"], b["y0"] - a["y0"]), "dx": abs(b["x0"] - a["x0"]),
                      "dy": abs(b["y0"] - a["y0"])}[m["kind"]]
                if L0 > 1e-6:
                    u0s.append(L0 / v["ft"])
        u0s.sort()
        u0 = u0s[len(u0s) // 2] if u0s else 1.0
        S.row({U: 1.0}, u0, 10 * u0, "scale-prior")
        for k, v in taken.items():
            m = meas[k]
            ft = v["ft"]
            a, b = lid[m["a"]], lid[m["b"]]
            pa, pb = P[a["id"]], P[b["id"]]
            sig = (0.01 * ft + 0.5 / 12) * u0          # a tape reads to about half an inch
            if m["kind"] == "pitch":                   # the spacing is the same all along the string: strong
                S.row({pv[m["mac"]]: 1.0, U: -ft}, 0.0, (0.005 * ft + 0.1 / 12) * u0, "measure", k)
            elif m["kind"] == "dist":
                ux, uy = _unit(b["x0"] - a["x0"], b["y0"] - a["y0"])

                def build(row, x, pa=pa, pb=pb, ft=ft):
                    vx, vy = _unit(x[pb[0]] - x[pa[0]], x[pb[1]] - x[pa[1]])
                    row["c"] = {pb[0]: vx, pb[1]: vy, pa[0]: -vx, pa[1]: -vy, U: -ft}
                S.row({pb[0]: ux, pb[1]: uy, pa[0]: -ux, pa[1]: -uy, U: -ft}, 0.0, sig, "measure", k, build=build)
            else:
                ax = 0 if m["kind"] == "dx" else 1
                sgn = 1.0 if (b["x0"] - a["x0"] if ax == 0 else b["y0"] - a["y0"]) >= 0 else -1.0
                S.row({pb[ax]: sgn, pa[ax]: -sgn, U: -ft}, 0.0, sig, "measure", k)

    # ---- photos: each has its own perspective (a plane-to-plane projective map)
    n_taps = 0
    photos = []
    for ph in sm["photos"]:
        taps = []
        for mac, k, tx, ty in ph.get("taps") or []:
            ls = by_run.get(mac)
            if not ls:
                continue
            seg = _segment(ls, bulbs, int(k))
            if seg is None:
                continue
            taps.append((seg, float(tx), float(ty), (mac, int(k))))
        if len({(t[0][0]["id"], round(t[0][2], 2)) for t in taps}) < 3:
            continue
        # photo pixels to a unit-sized frame (y up), so the maths is well conditioned
        um = sum(t[1] for t in taps) / len(taps)
        vm = sum(t[2] for t in taps) / len(taps)
        sc = math.sqrt(sum((t[1] - um) ** 2 + (t[2] - vm) ** 2 for t in taps) / len(taps)) or 1.0
        hv = [S.var() for _ in range(8)]             # X = (a u + b v + c) / (g u + h v + 1), Y = (d u + e v + f) / ...
        hold = [S.row({v: 1.0}, 0.0, 1e4, "photo-prior") for v in hv]   # set on placing
        P_ = {"h": hv, "hold": hold, "taps": []}
        for (a, b, f), tu, tv, ref in taps:
            pa, pb = P[a["id"]], P[b["id"]]
            qx, qy = (tu - um) / sc, -(tv - vm) / sc
            rx = S.row({}, 0.0, 0.25, "photo", (ph.get("id"), ref), robust=True)
            ry = S.row({}, 0.0, 0.25, "photo", (ph.get("id"), ref), robust=True)
            rx["w"] = ry["w"] = 0.0                  # until the photo is placed on the drawing
            P_["taps"].append({"q": (qx, qy), "rx": rx, "ry": ry, "pa": pa, "pb": pb, "f": f})
            n_taps += 1
        photos.append(P_)

    # ---- solve: re-straighten lengths and re-weight disagreeing evidence a few times
    x, L = S.solve()
    for k in range(6):
        for ph in photos:                            # place each photo (wild taps left out), then follow the map
            if k == 0:
                _place_photo(ph, x)
            else:
                _photo_rows(ph, x)
        for r in S.rows:
            if r["build"]:
                r["build"](r, x)
            if r["robust"] and r["kind"] == "camera":
                z = abs(S.value(r, x)) / HUBER       # in bulb spacings
                r["w"] = 0.0 if z > 3 else 1.0 / (1.0 + z * z)   # a far-off point fades out, a wild one is dropped
        if k:
            for ph in photos:                        # a tap is one point: judge it by its whole miss
                for t in ph["taps"]:
                    z = _tap_miss(t, x) / HUBER
                    t["rx"]["w"] = t["ry"]["w"] = 0.0 if z > 3 else 1.0 / (1.0 + z * z)
        x, L = S.solve()

    pts = {i: (x[v[0]], x[v[1]]) for i, v in P.items()}
    cov = _Cov(L)
    for mac, ls in by_run.items():                   # a run nothing measured stays where it is
        if mac not in measured:
            for lm in ls:
                pts[lm["id"]] = tuple(cur[mac][bulbs[lm["id"]]])

    # ---- the knots each measured run would get
    knots = {}
    for mac, ls in by_run.items():
        if mac not in measured:
            continue
        kn = {}
        for a, b in cam[mac]:
            for k in range(a, b + 1):
                kn[k] = cur[mac][k]
        for lm in ls:
            b = bulbs[lm["id"]]
            if not _in(b, cam[mac]):
                kn[b] = pts[lm["id"]]
        knots[mac] = [[k, round(kn[k][0], 3), round(kn[k][1], 3)] for k in sorted(kn)]

    # ---- how good each section is
    sections = []
    taps_at = {}
    for ph in sm["photos"]:
        for mac, k, *_ in ph.get("taps") or []:
            taps_at.setdefault(mac, []).append(int(k))
    meas_at = {}
    for k in taken:
        meas_at.setdefault(meas[k]["a"], set()).add(k)
        meas_at.setdefault(meas[k]["b"], set()).add(k)
    for mac, ls in by_run.items():
        r = layout.run(mac)
        m = mk.get(mac) or {}
        known = _fixed(ls, m) if m else {}
        p_now = x[pv[mac]]
        # sections run between the corners you can mark (a drawing's other bends are inside
        # them); a stretch of a bulb or two (a zigzag's bend between rows) is not graded
        marks_ = [lm for lm in ls if lm["offer"]]
        for a, b in zip(marks_, marks_[1:]):
            ba, bb = bulbs[a["id"]], bulbs[b["id"]]
            if bb - ba < 3:
                continue
            vis = [k for k in range(ba, bb + 1) if k not in r.hidden]
            share = sum(1 for k in vis if _in(k, cam[mac])) / max(1, len(vis))
            ia, ib = P[a["id"]], P[b["id"]]
            var = 0.0
            for ax in (0, 1):
                var += cov(ia[ax], ia[ax]) + cov(ib[ax], ib[ax]) - 2 * cov(ia[ax], ib[ax])
            err = math.sqrt(max(0.0, var / 2)) / max(1e-6, p_now)
            src = []
            if share >= 0.6:
                src.append("camera")
                err = min(err, 0.3)
            nm = sum(1 for lm in (a, b) if lm["bulb0"] in known)
            if nm == 2:
                src.append("landmarks")
            elif nm == 1:
                src.append("one landmark")
            if meas_at.get(a["id"]) or meas_at.get(b["id"]):
                src.append("tape")
            if any(ba <= k <= bb for k in taps_at.get(mac, ())):
                src.append("photo")
            if not src or mac not in measured:
                src = ["drawing only"]
                err = max(err, 2.0)                  # nothing measured it: the drawing may be off
            if src == ["photo"]:
                err = max(err, 0.8)                  # one photo alone: parts at other depths (a porch under
                                                     # its roof) can't be told apart from a wrong shape
            grade = "good" if err <= 0.75 else "fair" if err <= 1.6 else "rough"
            sections.append({"mac": mac, "run": r.name, "from": ba, "to": bb, "a": a["id"], "b": b["id"],
                             "name": _section_name(layout, r, ba, bb, a, b), "source": src,
                             "err": round(err, 2), "grade": grade})

    # ---- evidence that doesn't add up
    problems = []
    u_now = x[U] if U is not None else None
    by = " and ".join(w for w, on in (("the tape", taken), ("photo", n_taps)) if on)
    by = by if by.startswith("the") else "the " + (by or "tape")
    for r in S.rows:
        if r["kind"] not in ("count", "measure", "photo", "camera") or not r["w"]:
            continue
        z = abs(S.value(r, x)) / r["s"]
        if r["kind"] == "count" and not r["ref"][3] and z >= 1.0:
            # a stretch whose bulb count is the drawing's guess: when the tape or a photo
            # makes it a bulb and a half longer or shorter, its corners are likely elsewhere
            a, b, n, _ = r["ref"]
            pa, pb = P[a], P[b]
            est = math.hypot(x[pb[0]] - x[pa[0]], x[pb[1]] - x[pa[1]]) / max(1e-6, x[pv[lid[a]["mac"]]])
            if abs(est - n) >= 1.5:
                z = max(z, 3.0)
        if z < 3.0:
            continue
        problems.append(_problem(r, z, x, P, lid, pv, meas, taken, u_now, layout, by))
    seen_p, uniq = set(), []
    for p in sorted(problems, key=lambda p: -p["z"]):
        if p["say"] not in seen_p:
            seen_p.add(p["say"])
            uniq.append(p)
    for ph in photos:                                # a dropped tap is named too
        for t in ph["taps"]:
            if not t["rx"]["w"]:
                p = _problem(t["rx"], 9.9, x, P, lid, pv, meas, taken, u_now, layout)
                if p["say"] not in seen_p:
                    seen_p.add(p["say"])
                    uniq.append(p)

    spacing_ft = None
    if U is not None and gauge and u_now and u_now > 0:
        spacing_ft = x[pv[gauge]] / u_now

    # ---- a zigzag's row gap, when something measured its height
    aspect = _aspect(layout, by_run, bulbs, pts, taken, meas, sm["photos"], cam)
    notes = tail_notes(lms, mk, layout)
    notes += [f"The marks on {nm} were cleared because its bulbs changed (bulb count or hidden bulbs). "
              f"Mark its corners again." for nm in sm["cleared"].values()]
    return {"points": pts, "bulbs": bulbs, "knots": knots, "sections": sections, "problems": uniq[:8],
            "notes": notes, "spacing_ft": spacing_ft, "scale": u_now, "aspect": aspect, "gauge": gauge,
            "measured": sorted(measured), "pitch": {mac: x[v] for mac, v in pv.items()},
            "used": {"marks": sum(len(v) for v in mk.values() if isinstance(v, dict)), "measures": len(taken),
                     "taps": n_taps, "camera": n_cam}}


def _photo_rows(ph: dict, x: list[float]):
    """A tap's two rows, linearised at the current map and perspective (Gauss-Newton):
    X (1 + g u + h v) = a u + b v + c, and the same for Y with d, e, f."""
    a, b, c, d, e, f, g, h = ph["h"]
    g0, h0 = x[g], x[h]
    for t in ph["taps"]:
        (qx, qy), pa, pb, fr = t["q"], t["pa"], t["pb"], t["f"]
        w = max(0.2, 1.0 + g0 * qx + h0 * qy)
        X0, Y0 = _tap_world(t, x)
        for row, ax, v0, (k1, k2, k3) in ((t["rx"], 0, X0, (a, b, c)), (t["ry"], 1, Y0, (d, e, f))):
            cc = {pa[ax]: w * (1 - fr)}
            cc[pb[ax]] = cc.get(pb[ax], 0.0) + w * fr
            cc.update({k1: -qx, k2: -qy, k3: -1.0, g: qx * v0, h: qy * v0})
            row["c"], row["rhs"] = cc, v0 * (w - 1.0)
            row["s"] = 0.25 * w                      # a row is w times a miss in layout units
        t["w"] = w


def _tap_world(t, x) -> tuple[float, float]:
    pa, pb, f = t["pa"], t["pb"], t["f"]
    return (1 - f) * x[pa[0]] + f * x[pb[0]], (1 - f) * x[pa[1]] + f * x[pb[1]]


def _tap_miss(t, x) -> float:
    """How far (layout units) the photo puts a tap from where the map has its bulb."""
    return math.hypot(_Solver.value(t["rx"], x), _Solver.value(t["ry"], x)) / t["w"]


def _homography(pts, sim, wts) -> list[float]:
    """Least-squares [a, b, c, d, e, f, g, h] mapping photo points q to layout points z
    (X = (a u + b v + c) / (g u + h v + 1), the same for Y with d, e, f), each pair
    weighted. Gently held to square pixels and a perspective no stronger than a photo
    taken well off to one side (and faintly to the plain scale-and-turn `sim`), so a few
    taps on one line can't tilt it anyhow."""
    s = math.hypot(sim[0], sim[3]) or 1.0
    rows = []
    for ((u, v), (X, Y)), w in zip(pts, wts):
        if w <= 0:
            continue
        sw = math.sqrt(w) / 0.25
        rows.append(([u * sw, v * sw, sw, 0, 0, 0, -u * X * sw, -v * X * sw], X * sw))
        rows.append(([0, 0, 0, u * sw, v * sw, sw, -u * Y * sw, -v * Y * sw], Y * sw))
    # square pixels (a = e, b = -d) and a plausible perspective, gently; plus a faint pull
    # to the plain fit so the sums never come out undecided
    prior = [({0: 1, 4: -1}, 0.0, SQUARE * s), ({1: 1, 3: 1}, 0.0, SQUARE * s), ({6: 1}, 0.0, TILT),
             ({7: 1}, 0.0, TILT)] + [({i: 1}, v, 100 * s) for i, v in enumerate(sim)]
    for cs, v, sd in prior:
        c = [0.0] * 8
        for i, a in cs.items():
            c[i] = a / sd
        rows.append((c, v / sd))
    N = [[0.0] * 8 for _ in range(8)]
    rhs = [0.0] * 8
    for c, y in rows:
        for i in range(8):
            if c[i]:
                rhs[i] += c[i] * y
                for j in range(8):
                    N[i][j] += c[i] * c[j]
    return _chol_solve(_cholesky(N), rhs)


def _place_photo(ph: dict, x: list[float]):
    """Place one photo on the map as it stands, robustly: start from the pair of taps
    most others agree with (a plain scale and turn, with room for the perspective of a
    photo taken off to one side), then narrow down with the full perspective, so a tap
    in the wrong place gets no say before it can pull anything. Sets the taps' weights,
    the photo's starting numbers and a gentle hold on them (square pixels, a plausible
    perspective); the solve then moves them together with the map."""
    taps = ph["taps"]
    pts = [(t["q"], _tap_world(t, x)) for t in taps]
    zs = [complex(*z) for _, z in pts]
    qs = [complex(*q) for q, _ in pts]
    spread = max((abs(a - b) for a in zs for b in zs), default=0.0)
    T1 = max(3 * HUBER, 0.25 * spread)
    n = len(pts)
    cand = list(range(n)) if n <= 24 else [round(i * (n - 1) / 23) for i in range(24)]
    best = None
    for i in cand:                               # a photo holds a few dozen taps: try pairs
        for j in cand:
            if j <= i:
                continue
            dq = qs[j] - qs[i]
            if abs(dq) < 1e-9:
                continue
            cc = (zs[j] - zs[i]) / dq
            tt = zs[i] - cc * qs[i]
            errs = sorted(abs(cc * q + tt - z) for q, z in zip(qs, zs))
            score = (sum(e < T1 for e in errs), -sum(errs[:len(errs) // 2 + 1]))
            if best is None or score > best[0]:
                best = (score, cc, tt)
    if best is None:
        cc, tt = 1.0, 0j
    else:
        _, cc, tt = best
    sim = [cc.real, -cc.imag, tt.real, cc.imag, cc.real, tt.imag]
    wts = [1.0 if abs(cc * q + tt - z) < T1 else 0.0 for q, z in zip(qs, zs)]
    T = T1 / 3
    H = None
    for _ in range(10):                          # narrow down: perspective in, far-off taps out
        H = _homography(pts, sim, wts)
        errs = [_hmiss(H, q, z) for q, z in pts]
        wts = [0.0 if e > 3 * T else 1.0 / (1.0 + (e / T) ** 2) for e in errs]
        T = max(HUBER, T * 0.6)
    ph["sim"] = sim
    for t, e in zip(taps, errs):
        t["rx"]["w"] = t["ry"]["w"] = 0.0 if e > 3 * HUBER else 1.0 / (1.0 + (e / HUBER) ** 2)
    # in the solve the photo's numbers are all but free (only kept from running off when
    # its taps can't decide them): any bend a camera can make is the camera's, so only
    # what no camera could do (a gable taller than drawn) moves the house
    s = math.hypot(sim[0], sim[3]) or 1.0
    a, b, c, d, e, f, g, h = ph["h"]
    for r, cs, sd in zip(ph["hold"], ({a: 1.0, e: -1.0}, {b: 1.0, d: 1.0}, {g: 1.0}, {h: 1.0}),
                         (FREE * s, FREE * s, FREE, FREE)):
        r["c"], r["rhs"], r["s"] = cs, 0.0, sd
    for r, i, v in zip(ph["hold"][4:], (a, c, d, f), (sim[0], sim[2], sim[3], sim[5])):
        r["c"], r["rhs"], r["s"] = {i: 1.0}, v, 100 * s
    for i, v in zip(ph["h"], H):                     # start from the placement
        x[i] = v
    _photo_rows(ph, x)


def _hmiss(H, q, z) -> float:
    a, b, c, d, e, f, g, h = H
    w = max(0.2, 1.0 + g * q[0] + h * q[1])
    return math.hypot((a * q[0] + b * q[1] + c) / w - z[0], (d * q[0] + e * q[1] + f) / w - z[1])


def _segment(ls: list[dict], bulbs: dict, k: int):
    """(landmark a, landmark b, fraction) of the stretch that bulb k is on."""
    for a, b in zip(ls, ls[1:]):
        ba, bb = bulbs[a["id"]], bulbs[b["id"]]
        if ba <= k <= bb and bb > ba:
            return a, b, (k - ba) / (bb - ba)
    return None


def _section_name(layout, r, ba: int, bb: int, a: dict, b: dict) -> str:
    """A zone of this run that covers about the same bulbs (North wall, Porch...), else
    'from landmark to landmark'."""
    best, score = None, 0.0
    for z in layout.zone_specs:
        parts = [pt for pt in z.get("parts") or [] if isinstance(pt, dict) and pt.get("run") in (r.name, r.mac)]
        if len(parts) != 1 or not z.get("name"):
            continue
        try:
            lo, hi = int(parts[0].get("from", 0)), int(parts[0].get("to", r.count - 1))
        except (TypeError, ValueError):
            continue
        inter = max(0, min(hi, bb) - max(lo, ba))
        union = max(hi, bb) - min(lo, ba)
        s = inter / union if union > 0 else 0.0
        if s > score:
            best, score = z["name"], s
    if best and score >= 0.7:
        return best
    return f"{_short(a, r.name)} to {_short(b, r.name)}"


def _problem(row, z, x, P, lid, pv, meas, taken, u, layout, by: str = "the tape") -> dict:
    kind, ref = row["kind"], row["ref"]
    if kind == "count":
        a, b, n, sure = ref
        pa, pb = P[a], P[b]
        L = math.hypot(x[pb[0]] - x[pa[0]], x[pb[1]] - x[pa[1]])
        mac = lid[a]["mac"]
        est = L / max(1e-6, x[pv[mac]])
        la, lb = lid[a], lid[b]
        offered = [lm for lm in lid.values() if lm["mac"] == mac and lm["offer"]]
        la = max((lm for lm in offered if lm["bulb0"] <= la["bulb0"]), key=lambda lm: lm["bulb0"], default=la)
        lb = min((lm for lm in offered if lm["bulb0"] >= lb["bulb0"]), key=lambda lm: lm["bulb0"], default=lb)
        where = f"{la['name']} to {_short(lb, la['run'])}"
        extra = (lid[a]["bulb0"] - la["bulb0"]) + (lb["bulb0"] - lid[b]["bulb0"])   # the bends either side
        n, est = n + extra, est + extra
        if sure:
            say = f"{where}: the marks make it {n} bulbs, the rest of the map about {est:.0f}. Check both marks."
        else:
            say = (f"{where}: the drawing has {n} bulbs there, but {by} make{'s' if by != 'the tape and photo' else ''} "
                   f"it about {est:.0f}. "
                   f"Mark both corners to settle it, or check the tape.")
    elif kind == "measure":
        m, v = meas[ref], taken[ref]
        model = v["ft"] + _ft_off(row, x, u) if u else None
        say = (f"{m['name']}: you measured {v['text']}" +
               (f", the bulbs make it about {say_length(model)}" if model and model > 0 else "") +
               ". Check the tape and the marks.")
    elif kind == "photo":
        pid, (mac, k) = ref
        r = layout.run(mac)
        say = (f"Photo: the tap for {r.name if r else mac} bulb {k + 1} doesn't line up with the other taps. "
               f"Tap it again or remove it.")
    else:
        lm = lid[ref]
        say = f"{lm['name']}: the camera saw it somewhere else. Check that mark."
    return {"kind": kind, "z": round(z, 1), "say": say}


def _ft_off(row, x, u) -> float:
    """A tape row's mismatch in feet (model minus measured)."""
    return (sum(a * x[i] for i, a in row["c"].items()) - row["rhs"]) / u if u else 0.0


def _aspect(layout, by_run, bulbs, pts, taken, meas, photos, cam) -> dict | None:
    """The zigzag's row gap / bulb spacing from the fitted positions, when a tape reading
    or photo taps reach across its rows (otherwise the fit only repeats the drawing, and
    the run's own aspect stays). Camera-mapped zigzags are measured by hexcanvas itself."""
    for mac, ls in by_run.items():
        rows = sorted({lm["row"] for lm in ls if lm["row"] is not None})
        if len(rows) < 3:
            continue
        r = layout.run(mac)
        if cam.get(mac) and sum(b - a + 1 for a, b in cam[mac]) >= 0.6 * (r.count - len(r.hidden)):
            continue
        ids = {lm["id"]: lm["row"] for lm in ls}
        spans = [ids[m["a"]] != ids[m["b"]] for k, m in meas.items() if k in taken
                 if m["a"] in ids and m["b"] in ids and ids[m["a"]] is not None and ids[m["b"]] is not None]
        tapped_rows = set()
        for ph in photos:
            for tm, k, *_ in ph.get("taps") or []:
                if tm == mac:
                    seg = _segment(ls, bulbs, int(k))
                    if seg and seg[0]["row"] is not None and seg[0]["row"] == seg[1]["row"]:
                        tapped_rows.add(seg[0]["row"])
        if not any(spans) and len(tapped_rows) < 2:
            continue
        # rows whose length something measured (a tape reading along one row, photo taps on
        # it): their spacing is known; the others only follow the drawing
        sure = {ids[m["a"]] for k, m in meas.items() if k in taken and m["kind"] in ("dist", "dx")
                and ids.get(m["a"]) is not None and ids.get(m["a"]) == ids.get(m["b"])} | tapped_rows
        ys, pitches, known = [], [], []
        for j in rows:
            a, b = [lm for lm in ls if lm["row"] == j][:2]
            (ax, ay), (bx, by) = pts[a["id"]], pts[b["id"]]
            ys.append((ay + by) / 2)
            n = abs(bulbs[b["id"]] - bulbs[a["id"]])
            if n:
                pitches.append(abs(bx - ax) / n)
                if j in sure:
                    known.append(abs(bx - ax) / n)
        pitches = sorted(known or pitches)
        if len(ys) < 2 or not pitches or pitches[len(pitches) // 2] <= 0:
            continue
        gap = abs(ys[-1] - ys[0]) / (len(ys) - 1)      # the rows hang evenly: the average gap
        a = gap / pitches[len(pitches) // 2]
        if not ASPECT_RANGE[0] <= a <= ASPECT_RANGE[1]:
            continue
        return {"mac": mac, "run": r.name, "new": round(a, 3), "old": r.aspect}
    return None


# ======================================================================= apply
def plan(cfg, layout, f: dict | None = None) -> dict:
    """What 'Use this map' would write: {mac: knots} for measured runs whose bulbs move,
    the aspect, and zone edges that follow a moved landmark. A run nothing measured is
    never rewritten."""
    f = f or fit(cfg, layout)
    geo = {}
    for mac, kn in f["knots"].items():
        r = layout.run(mac)
        if r is None:
            continue
        new = _positions(kn, r.count)
        old = r.positions()
        if any(abs(new[k][0] - old[k][0]) > MOVE or abs(new[k][1] - old[k][1]) > MOVE
               for k in range(r.count) if k not in r.hidden):
            geo[mac] = kn
    zones = zone_moves(cfg, layout, f)
    return {"geometry": geo, "aspect": f["aspect"], "zones": zones}


def zone_moves(cfg, layout, f: dict) -> list[dict]:
    """Zone edges that sit on a corner (on the drawing's bulb, or where the last map put
    it) whose bulb moves, marked or worked out from the marks either side; an edge that
    touches a moved one (the Porch ends on 23, the Garage starts on 24) goes with it.
    [{"zone", "run", "part" (index), "edge" (from / to), "old", "new"}], never turning
    a part inside out."""
    sm = state(cfg)
    lms = landmarks(cfg, layout)
    edges = []                                       # [zone name, part index, run, edge, value]
    for z in cfg.data.get("zones") or []:
        if not isinstance(z, dict):
            continue
        for i, pt in enumerate(z.get("parts") or []):
            if not isinstance(pt, dict):
                continue
            r = layout.run(str(pt.get("run", "")))
            if r is None:
                continue
            for edge in ("from", "to"):
                try:
                    v = int(pt.get(edge, 0 if edge == "from" else r.count - 1))
                except (TypeError, ValueError):
                    continue
                edges.append([z.get("name"), i, r, edge, v, pt])
    moved = {}                                       # (run mac, old bulb) -> new bulb
    for lm in lms:
        was = int(sm["applied"].get(lm["id"], lm["bulb0"]))
        new = f["bulbs"].get(lm["id"], was)
        if new != was:
            moved[(lm["mac"], was)] = new
    for zn, i, r, edge, v, pt in edges:              # an edge next to a moved one keeps touching it
        if (r.mac, v) in moved:
            continue
        if edge == "from" and (r.mac, v - 1) in moved and any(
                e[2].mac == r.mac and e[3] == "to" and e[4] == v - 1 for e in edges):
            moved.setdefault((r.mac, v, "from"), moved[(r.mac, v - 1)] + 1)
        if edge == "to" and (r.mac, v + 1) in moved and any(
                e[2].mac == r.mac and e[3] == "from" and e[4] == v + 1 for e in edges):
            moved.setdefault((r.mac, v, "to"), moved[(r.mac, v + 1)] - 1)
    out = []
    for zn, i, r, edge, v, pt in edges:
        new = moved.get((r.mac, v), moved.get((r.mac, v, edge)))
        if new is None or new == v:
            continue
        lo = int(pt.get("from", 0)) if edge == "to" else None
        hi = int(pt.get("to", r.count - 1)) if edge == "from" else None
        if (lo is not None and new < moved.get((r.mac, lo), lo)) or (hi is not None and new > moved.get((r.mac, hi), hi)):
            continue
        out.append({"zone": zn, "run": r.name, "part": i, "edge": edge, "old": v, "new": new})
    return out


# ======================================================================= the app's view
def grade_say(s: dict) -> str:
    e = s["err"]
    if "camera" in s["source"]:
        return "spot on (camera)"
    if s["grade"] == "good":
        return "spot on (about ±½ bulb)"
    if s["grade"] == "fair":
        return f"close (about ±{max(1, round(e))} bulb{'s' if round(e) > 1 else ''})"
    return f"a guess (could be off by {max(2, round(e))} bulbs)"


def view(cfg, layout, f: dict | None = None) -> dict:
    """Everything the app's card needs: runs with their landmarks and marks, the
    measurements, photos, the fit's sections, problems and a before / after drawing."""
    lms = landmarks(cfg, layout)
    f = f or fit(cfg, layout)
    sm = state(cfg)
    runs = []
    by_run: dict[str, list[dict]] = {}
    for lm in lms:
        by_run.setdefault(lm["mac"], []).append(lm)
    for r in layout.runs:
        d = cfg.devices.get(r.mac, {})
        ls = by_run.get(r.mac, [])
        m = sm["marks"].get(r.mac) or {}
        notes = []
        for n in d.get("landmarks") or []:                  # diagnostics' own notes (Phase 1 walker)
            if isinstance(n, dict) and "index" in n:
                try:
                    notes.append([int(n["index"]), str(n.get("label", ""))[:60]])
                except (TypeError, ValueError):
                    pass
        vis = [k for k in range(r.count) if k not in r.hidden]
        runs.append({
            "mac": r.mac, "name": r.name, "count": r.count, "first": vis[0] if vis else 0,
            "last": vis[-1] if vis else 0, "nodrawing": not ls, "camera": camera_ranges(d, r),
            "dead": sorted(r.dead), "notes": notes,
            "landmarks": [{"id": lm["id"], "name": lm["name"], "bulb0": lm["bulb0"], "guess": f["bulbs"][lm["id"]],
                           "bulb": m.get(lm["id"]), "offer": lm["offer"]} for lm in ls]})
    meas = []
    for ms in measures(cfg, layout, lms):
        v = sm["measures"].get(ms["id"]) if isinstance(sm["measures"].get(ms["id"]), dict) else None
        model = None
        if f["scale"]:
            a, b = f["points"].get(ms["a"]), f["points"].get(ms["b"])
            if ms["kind"] == "pitch":
                model = f["pitch"][ms["mac"]] / f["scale"]
            elif a and b:
                model = {"dist": math.hypot(b[0] - a[0], b[1] - a[1]), "dx": abs(b[0] - a[0]),
                         "dy": abs(b[1] - a[1])}[ms["kind"]] / f["scale"]
        meas.append({"id": ms["id"], "name": ms["name"], "kind": ms["kind"], "top": ms["top"],
                     "text": v["text"] if v else "", "model": say_length(model) if model else None})
    p = plan(cfg, layout, f)
    secs = [dict(s, say=grade_say(s)) for s in f["sections"]]
    return {"runs": runs, "measures": meas, "photos": sm["photos"], "sections": secs,
            "problems": f.get("notes", []) + [pr["say"] for pr in f["problems"]], "summary": summary(layout, secs, f),
            "spacing": say_length(f["spacing_ft"]) if f["spacing_ft"] else None,
            "aspect": f["aspect"], "used": f["used"],
            "changes": {"runs": [layout.run(m).name for m in p["geometry"]], "zones": p["zones"],
                        "aspect": bool(p["aspect"] and p["aspect"]["new"] != p["aspect"]["old"])},
            "preview": preview(layout, f)}


def summary(layout, secs: list[dict], f: dict) -> list[str]:
    """A few plain lines: how much of each run is pinned down, and by what."""
    out = []
    for r in layout.runs:
        ss = [s for s in secs if s["mac"] == r.mac]
        if not ss:
            out.append(f"{r.name}: no drawing yet. Map it with the camera, or add it with Fourth run.")
            continue
        n = sum(s["to"] - s["from"] for s in ss) or 1
        good = sum(s["to"] - s["from"] for s in ss if s["grade"] == "good")
        fair = sum(s["to"] - s["from"] for s in ss if s["grade"] == "fair")
        by = sorted({src for s in ss if s["grade"] != "rough" for src in s["source"] if src != "drawing only"})
        if good == n:
            q = "all spot on"
        elif good + fair == n:
            q = f"{round(100 * good / n)}% spot on, the rest close"
        elif good + fair:
            q = f"{round(100 * (good + fair) / n)}% pinned down"
        else:
            q = "still the drawing's guess"
        out.append(f"{r.name}: {q}" + (f" (by {', '.join(by)})" if by else "") + ".")
    if f["spacing_ft"]:
        out.append(f"Bulb spacing works out to {say_length(f['spacing_ft'])}.")
    a = f["aspect"]
    if a:
        out.append(f"{a['run']} rows: {a['new']:.2f} bulb spacings apart"
                   + ("" if not a["old"] else " (as drawn)" if round(a["old"], 2) == round(a["new"], 2)
                      else f" (was {a['old']:.2f})") + ".")
    return out


def preview(layout, f: dict) -> dict:
    """Before / after positions of every visible bulb, per run, for the app's drawing:
    {"runs": [{"name", "mac", "bulbs", "old": [[x, y]...], "new": [[x, y]...]}],
    "landmarks": {id: [x, y]}}. A run with no drawing keeps its placeholder line."""
    out = []
    for r in layout.runs:
        kn = f["knots"].get(r.mac)
        if r.geometry:
            vis = [k for k in range(r.count) if k not in r.hidden]
            old = r.positions()
            new = _positions(kn, r.count) if kn else old
        else:
            vis = [p.local for p in r.pixels]
            old = new = {p.local: (p.x, p.y) for p in r.pixels}
        out.append({"name": r.name, "mac": r.mac, "bulbs": vis,
                    "old": [[round(old[k][0], 2), round(old[k][1], 2)] for k in vis],
                    "new": [[round(new[k][0], 2), round(new[k][1], 2)] for k in vis]})
    return {"runs": out, "landmarks": {i: [round(p[0], 2), round(p[1], 2)] for i, p in f["points"].items()}}


class Snapshot:
    """A copy of the config to work the map out on without holding its lock (the fit
    takes a moment; the config is saved from other threads meanwhile)."""

    def __init__(self, cfg):
        self.data = json.loads(json.dumps(cfg.data))
        self.key = hash(json.dumps(self.data, sort_keys=True, default=str))

    @property
    def devices(self) -> dict:
        return self.data["devices"]

    def save(self):
        pass


__all__ = ["Snapshot", "parse_length", "say_length", "state", "camera_ranges", "ranges_of", "merge_ranges", "landmarks",
           "estimate_bulbs", "set_mark", "measures", "set_measures", "set_photo", "fit", "plan",
           "zone_moves", "view", "summary", "preview", "outline_of", "house_specs"]
