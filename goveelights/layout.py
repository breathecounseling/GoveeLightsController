"""Virtual pixel strip: every visible bulb of every run, in roofline order,
with 1D and 2D coordinates for effects and the preview.

Per-device layout lives in the device's config entry:
  order     position of this run in the virtual strip
  reverse   traverse the run from its last bulb to its first
  hidden    physical bulb indexes that are not visible (kept dark, skipped)
  dead      physical bulb indexes the owner marked as broken in the Bulb check (dark,
            stuck or the wrong colour). They are kept dark and left out of the virtual
            strip like hidden ones, so a chase or the sleigh runs straight past them, but
            they still count for the house's outline (2D effects and pictures keep their
            shape and scale: a letter or picture never shifts because a bulb died).
  geometry  [[index, x, y], ...] polyline knots in bulb-spacing units, as seen
            from outside with the house "unrolled"; bulbs between knots are
            interpolated. Missing -> a straight horizontal line.
  enabled   include in the virtual strip (default true)
  extends   the id (or name) of another run this one continues, e.g. the Tip box that
            carries the Peak's zigzag up to the gable apex. Its bulbs then count as part
            of that run for drawing (pixel.run is the host's name, so zigzag pictures,
            the tree and text treat the two as one triangle) and a layer aimed at the
            host's name lights them too; the run keeps its own name for its own layers,
            the Bulb check and the camera. Without such a run nothing changes.
  aspect    (a zigzag run, the Peak) its rows' true spacing in bulb spacings, as the house
            hangs (row gap / bulb pitch, e.g. 0.64): the shape pictures are drawn in until
            camera mapping measures it. See effects_ext/hexcanvas.py (HexCanvas.aspect).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import calibrate


class Pixel:
    __slots__ = ("i", "n", "u", "run", "mac", "local", "ri", "rn", "ru", "si",
                 "x", "y", "sx", "sy", "spanx", "spany", "nx", "ny", "rny", "rnx", "ext", "seq",
                 "role")

    def __repr__(self):
        return f"Pixel(i={self.i}, run={self.run!r}, local={self.local}, x={self.x:.1f}, y={self.y:.1f})"


@dataclass
class Run:
    mac: str
    name: str
    count: int
    reverse: bool = False
    hidden: set[int] = field(default_factory=set)
    geometry: list[list[float]] = field(default_factory=list)
    trim: tuple | None = None            # per-run colour gains (r, g, b), e.g. to warm up a bluish run
    bright: float = 1.0                  # per-run brightness scale (calibrate.py)
    rgamma: float = 1.0                  # per-run extra gamma (1 = off)
    fade: float = 0.0                    # far-end fade compensation (0 = off)
    floor: int = 0                       # dimmest steady output level, 0..16 (0 = off; calibrate.py)
    role: str | None = None              # a run added later says what it is (peak, roofline, porch, accent)
    guess: bool = False                  # geometry is a placeholder until camera mapping measures it
    follows: str | None = None           # opt-in: a run or zone it copies when a scene leaves it dark
    dead: set[int] = field(default_factory=set)   # marked broken in the Bulb check: dark, skipped
    extends: str | None = None           # another run (id or name) this one continues (the Tip -> the Peak)
    aspect: float | None = None          # a zigzag's row gap / bulb pitch as hung (None: not given)
    pixels: list[Pixel] = field(default_factory=list)   # visible, virtual order

    def positions(self) -> list[tuple[float, float]]:
        """(x, y) for every physical bulb index, interpolated from knots."""
        knots = {}
        for k in self.geometry:                    # one knot per index (a hand-edited file may repeat one)
            knots[int(k[0])] = (int(k[0]), float(k[1]), float(k[2]))
        knots = sorted(knots.values())
        if not knots:
            return [(float(i), 0.0) for i in range(self.count)]
        out = []
        for i in range(self.count):
            if i <= knots[0][0]:
                a = b = knots[0]
            elif i >= knots[-1][0]:
                a = b = knots[-1]
            else:
                a = max((k for k in knots if k[0] <= i), key=lambda k: k[0])
                b = min((k for k in knots if k[0] > i), key=lambda k: k[0])
            if a is b or b[0] == a[0]:
                # extrapolate along the nearest segment so ends keep spacing
                if len(knots) >= 2 and i < knots[0][0]:
                    a, b = knots[0], knots[1]
                elif len(knots) >= 2 and i > knots[-1][0]:
                    a, b = knots[-2], knots[-1]
                else:
                    out.append((a[1] + (i - a[0]), a[2]))
                    continue
            f = (i - a[0]) / (b[0] - a[0])
            out.append((a[1] + f * (b[1] - a[1]), a[2] + f * (b[2] - a[2])))
        return out


# Generic roles for layer targets, so presets written for one house play sensibly on
# another. A layer target the layout has no run or zone for is looked up as:
#   1. target_aliases[name] from the config ({"Peak": "Gable"}; a name or a list of names)
#   2. its role (ROLE_OF, or the name itself when it is a role): target_aliases[role],
#      then the first run/zone whose name contains one of that role's ROLE_WORDS
#   3. nothing; if the whole target then lights nothing: target_aliases["*"], else "all"
# Targets the layout does have are never looked up, so a house that has every name a
# preset uses renders exactly as before.
ROLES = ("peak", "roofline", "porch", "accent")
ROLE_OF = {
    "peak": "peak", "both peaks": "peak", "whole front gable": "peak", "front gable outline": "peak",
    "south gable": "peak", "garage peak": "peak", "zigzag top half": "peak", "zigzag bottom half": "peak",
    "tree": "peak", "gable": "peak", "apex": "peak",
    "eaves": "roofline", "lower roofline": "roofline", "front eave": "roofline", "flat eaves": "roofline",
    "north wall": "roofline", "south wall": "roofline", "whole front": "roofline", "roof": "roofline",
    "porch": "porch", "garage": "porch", "door": "porch",
    "accent": "accent",
}
ROLE_WORDS = {
    "peak": ("peak", "gable", "apex", "tree", "zigzag"),
    "roofline": ("roof", "eave", "gutter", "front"),
    "porch": ("porch", "garage", "door", "entry"),
    "accent": ("accent", "window", "trim"),
}


def role_of(name) -> str | None:
    return ROLE_OF.get(str(name).strip().lower()) if isinstance(name, str) else None


def _house_names(cfg) -> list[str]:
    """Run and zone names of the house layout file (layouts/house.json, which only the
    original house has) when it is this config's house: those names were always meant to
    stay dark when missing, never to play on a stand-in."""
    try:
        from .config import HOUSE_LAYOUT
        if not HOUSE_LAYOUT.exists():
            return []
        import json
        data = json.loads(HOUSE_LAYOUT.read_text(encoding="utf-8-sig"))
        devs = data.get("devices") or {}
        if not isinstance(devs, dict) or not set(devs) & set(cfg.devices):
            return []
        out = [str(e.get("name")) for e in devs.values() if isinstance(e, dict) and e.get("name")]
        out += [str(z.get("name")) for z in data.get("zones") or [] if isinstance(z, dict) and z.get("name")]
        return out
    except (OSError, ValueError, AttributeError, TypeError):
        return []


ASPECT_RANGE = (0.2, 2.0)                # a believable row gap / bulb pitch


def run_aspect(d: dict) -> float | None:
    """A device entry's "aspect" (its zigzag rows' gap in bulb spacings) when it is a
    believable number, else None (a hand-edited file must not stop the show)."""
    v = d.get("aspect") if isinstance(d, dict) else None
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if ASPECT_RANGE[0] <= v <= ASPECT_RANGE[1] else None


def dead_bulbs(d: dict) -> set[int]:
    """The bulbs a device entry marks as broken ("dead": [physical indexes]), within its
    bulb count; anything unreadable is ignored (a hand-edited file must not stop the show)."""
    out = set()
    n = d.get("pixel_count")
    v = d.get("dead")
    if isinstance(v, (int, str)) and not isinstance(v, bool):
        v = [v]                                  # "dead": 12 or "12" means bulb 12
    for k in v if isinstance(v, (list, tuple)) else ():
        if isinstance(k, bool) or isinstance(k, float) and not k.is_integer():
            continue
        try:
            k = int(k)
        except (TypeError, ValueError, OverflowError):
            continue
        if k >= 0 and (not n or k < int(n)):
            out.add(k)
    return out


class Layout:
    def __init__(self, runs: list[Run], zones: list[dict] | None = None, aliases: dict | None = None,
                 dark=()):
        self.runs = runs
        self.zone_specs = zones or []
        self.aliases = {str(k): v for k, v in aliases.items()} if isinstance(aliases, dict) else {}
        # names the config knows but that light nothing right now: boxes that are switched
        # off or have no bulb count yet, every configured zone and every run a zone names
        # (even after that box was renamed). A layer aimed at one of these stays dark, as
        # it always did; only names this house has never heard of play on a stand-in.
        self.dark = {str(n) for n in dark or () if n}
        for z in self.zone_specs:
            if isinstance(z, dict):
                self.dark |= {str(z["name"])} if z.get("name") else set()
                self.dark |= {str(pt["run"]) for pt in z.get("parts") or [] if isinstance(pt, dict) and pt.get("run")}
        self._targets: dict = {}
        self._layer_targets: dict = {}
        self.pixels: list[Pixel] = []
        pos_all = {r.mac: r.positions() for r in runs}
        # runs without a mapped shape (e.g. a new WLED strip) go on their own line below
        # the house in the preview until camera mapping places them
        shaped = [pos_all[r.mac][k] for r in runs if r.geometry
                  for k in range(r.count) if k not in r.hidden]     # visible bulbs only (a dead one is still there)
        if shaped:
            bx = min(x for x, _ in shaped)
            by = min(y for _, y in shaped)
            wide = max(x for x, _ in shaped) - bx
            k = 0
            for r in runs:
                if not r.geometry:
                    k += 1
                    step = min(0.5, wide / max(1, r.count - 1)) if wide > 0 else 0.5   # no wider than the house
                    pos_all[r.mac] = [(bx + i * step, by - 3.0 * k) for i in range(r.count)]
        si = 0      # the bulb's place in the strip as if no bulb were marked dead (a stable seed)
        for r in runs:
            order = range(r.count - 1, -1, -1) if r.reverse else range(r.count)
            shown = [k for k in order if k not in r.hidden]
            stable = {k: si + j for j, k in enumerate(shown)}
            si += len(shown)
            vis = [k for k in shown if k not in r.dead]
            for ri, local in enumerate(vis):
                p = Pixel()
                p.ext, p.role = False, r.role
                p.run, p.mac, p.local, p.ri, p.rn = r.name, r.mac, local, ri, len(vis)
                p.si = stable[local]
                p.ru = ri / max(1, len(vis) - 1)
                p.x, p.y = pos_all[r.mac][local]
                r.pixels.append(p)
                self.pixels.append(p)
        n = len(self.pixels)
        # the house's frame for 2D effects: the mapped runs only, so an unmapped run on its
        # placeholder line below the house doesn't squash the house's effects (its bulbs
        # are clamped onto the frame's edge instead)
        framed = [p for r in runs if r.geometry or not shaped for p in r.pixels] or self.pixels
        xs = [p.x for p in framed] or [0.0]
        ys = [p.y for p in framed] or [0.0]
        # a dead bulb still marks the house's outline: the frame (and so every 2D effect's
        # scale) is the same as with that bulb working
        gone = {r.mac: self._dead_pos(r, pos_all[r.mac]) for r in runs if r.dead}
        # per run (mac): {physical index: (x, y)} of its dead bulbs, so a picture drawn on a
        # run can keep its outline round them
        self.dead_at = {r.mac: {k: pos_all[r.mac][k] for k in sorted(r.dead) if 0 <= k < r.count
                                and k not in r.hidden} for r in runs if r.dead}
        for r in runs:
            if r.mac in gone and (r.geometry or not shaped):
                xs += [x for x, _ in gone[r.mac]]
                ys += [y for _, y in gone[r.mac]]
        self.minx, self.maxx, self.miny, self.maxy = min(xs), max(xs), min(ys), max(ys)
        spanx, spany = max(1e-6, self.maxx - self.minx), max(1e-6, self.maxy - self.miny)
        for i, p in enumerate(self.pixels):
            p.i, p.n, p.u = i, n, i / max(1, n - 1)
            p.sx = min(max(p.x - self.minx, 0.0), spanx)
            p.sy = min(max(p.y - self.miny, 0.0), spany)
            p.spanx, p.spany = spanx, spany
            p.nx, p.ny = p.sx / spanx, p.sy / spany
        for r in runs:                       # strip index of each bulb of the run, in run order
            seq = tuple(p.i for p in r.pixels)
            for p in r.pixels:
                p.seq = seq
        for r in runs:
            ys = [p.y for p in r.pixels] + [y for _, y in gone.get(r.mac, ())] or [0.0]
            xs = [p.x for p in r.pixels] + [x for x, _ in gone.get(r.mac, ())] or [0.0]
            lo, hi = min(ys), max(ys)
            xlo, xhi = min(xs), max(xs)
            for p in r.pixels:
                p.rny = (p.y - lo) / (hi - lo) if hi > lo else 0.0
                p.rnx = (p.x - xlo) / (xhi - xlo) if xhi > xlo else 0.5

        # a run that continues another (the Tip on top of the Peak): its bulbs draw as part
        # of the host, and the host's per-run heights/widths span both
        self._ext_of: dict[str, list[Run]] = {}
        for r in runs:
            if not r.extends or not r.pixels:
                continue
            host = next((h for h in runs if h is not r and not h.extends and h.pixels
                         and r.extends in (h.mac, h.name)), None)
            if host is None:
                continue
            self._ext_of.setdefault(host.mac, []).append(r)
            for p in r.pixels:
                p.run, p.ext = host.name, True
        for hm, exts in self._ext_of.items():
            host = next(h for h in runs if h.mac == hm)
            group = host.pixels + [p for e in exts for p in e.pixels]
            extra = [q for e in [host] + exts for q in gone.get(e.mac, ())]
            ys = [p.y for p in group] + [y for _, y in extra]
            xs = [p.x for p in group] + [x for x, _ in extra]
            lo, hi, xlo, xhi = min(ys), max(ys), min(xs), max(xs)
            for p in group:
                p.rny = (p.y - lo) / (hi - lo) if hi > lo else 0.0
                p.rnx = (p.x - xlo) / (xhi - xlo) if xhi > xlo else 0.5
            # bulb order along the run carries on from the host's last bulb into the extension,
            # so comets, scanners and mirrors run up the Tip instead of restarting on it
            seq = tuple(p.i for p in group)
            for k, p in enumerate(group):
                p.ri, p.rn, p.seq = k, len(group), seq
                p.ru = k / max(1, len(group) - 1)

        # zones: named groups of bulbs, e.g. {"name": "North wall",
        #   "parts": [{"run": "Eaves", "from": 0, "to": 30}]}   (physical indexes, inclusive)
        self.zones: dict[str, list[int]] = {}
        for z in self.zone_specs:
            members = set()
            for part in z.get("parts", []):
                r = self.run(part.get("run", ""))
                if not r:
                    continue
                lo, hi = int(part.get("from", 0)), int(part.get("to", r.count - 1))
                members |= {p.i for p in r.pixels if lo <= p.local <= hi}
            if members and z.get("name"):
                self.zones[z["name"]] = sorted(members)

    @staticmethod
    def _dead_pos(r: Run, pos) -> list[tuple[float, float]]:
        return [pos[k] for k in sorted(r.dead) if 0 <= k < r.count and k not in r.hidden]

    def extensions(self, host) -> list[Run]:
        """The runs that continue `host` (a Run, name or id), e.g. [Tip] for the Peak."""
        r = host if isinstance(host, Run) else self.run(host)
        return list(self._ext_of.get(r.mac, ())) if r else []

    @property
    def n(self) -> int:
        return len(self.pixels)

    def target_names(self) -> list[str]:
        return [r.name for r in self.runs] + [z for z in self.zones if z not in {r.name for r in self.runs}]

    def indices(self, target) -> list[int]:
        """Virtual indexes for a layer target: "all", a run name, a zone name, or a list of those."""
        key = tuple(target) if isinstance(target, list) else target
        hit = self._targets.get(key)
        if hit is not None:
            return hit
        names = target if isinstance(target, list) else [target]
        if not names or "all" in names or "" in names or None in names:
            out = list(range(self.n))
        else:
            s = set()
            for nm in names:
                if nm in self.zones:
                    s.update(self.zones[nm])
                else:
                    r = self.run(nm)
                    if r:
                        s.update(p.i for p in r.pixels)
                        for e in self._ext_of.get(r.mac, ()):     # the run that continues it
                            s.update(p.i for p in e.pixels)
            out = sorted(s)
        self._targets[key] = out
        return out

    def has(self, name) -> bool:
        """A run or zone of this name exists ("all" always does)."""
        if name in ("all", "", None):
            return True
        return isinstance(name, str) and (name in self.zones or self.run(name) is not None)

    def known(self, name) -> bool:
        """has(), or the config knows the name although it lights nothing right now (a
        switched-off box, a zone whose box was renamed): such a layer stays dark."""
        return self.has(name) or (isinstance(name, str) and name in self.dark)

    def missing(self, target) -> list[str]:
        """The names in a layer target that this layout has no run or zone for."""
        names = target if isinstance(target, list) else [target]
        return [str(n) for n in names if not self.has(n)]

    def _alias(self, key, depth=0) -> list[str]:
        """Names this layout has for an alias entry (a name or a list; aliases may chain)."""
        v = self.aliases.get(key)
        out = []
        for nm in (v if isinstance(v, list) else [v] if v else []):
            if self.has(nm):
                out.append(nm)
            elif depth < 3 and isinstance(nm, str):
                out += self._alias(nm, depth + 1) or self._by_role(nm, depth + 1)
        return out

    def _by_role(self, name, depth=0) -> list[str]:
        role = name.strip().lower() if isinstance(name, str) and name.strip().lower() in ROLES else role_of(name)
        if not role:
            return []
        if role in self.aliases and depth < 3:
            hit = self._alias(role, depth + 1)
            if hit:
                return hit
        hit = []
        for nm in [r.name for r in self.runs] + list(self.zones):
            low = nm.lower()
            if any(w in low for w in ROLE_WORDS[role]):
                hit = [nm]
                break
        # a run added for this role (Add a run: "at the porch") plays there too
        return hit + [r.name for r in self.runs if r.role == role and r.pixels and r.name not in hit]

    def substitute(self, name) -> list[str]:
        """What plays for a target name this layout doesn't have (see ROLES above); []
        when nothing fits (the layer then falls back to "*" or the whole house)."""
        if self.known(name):
            return [name]
        return self._alias(name) or self._by_role(name)

    def fallback(self) -> list[str]:
        hit = self._alias("*")
        return hit or ["all"]

    def layer_indices(self, target) -> list[int]:
        """Indexes for a scene layer's target: like indices(), but a name this layout
        doesn't have plays on its stand-in (an alias, a run or zone of the same role),
        and a target that would light nothing at all plays on the fallback (normally the
        whole house) instead of staying dark."""
        key = tuple(target) if isinstance(target, list) else target
        hit = self._layer_targets.get(key)
        if hit is not None:
            return hit
        out = self.indices(target)
        names = target if isinstance(target, list) else [target]
        if any(not self.known(nm) for nm in names):
            sub = [s for nm in names for s in self.substitute(nm)]
            out = self.indices(sub) if sub else []
            if not out and not any(isinstance(nm, str) and nm in self.dark for nm in names):
                out = self.indices(self.fallback())     # a known-but-dark name keeps it dark
        self._layer_targets[key] = out
        return out

    def plays_on(self, name) -> str:
        """Human-readable: where a missing target name plays instead."""
        if not self.has(name) and self.known(name):
            return "nothing (that box is switched off, renamed or not counted yet)"
        sub = self.substitute(name)
        return ", ".join(sub) if sub else "the " + ("whole house" if self.fallback() == ["all"] else
                                                   ", ".join(self.fallback()))

    def run(self, name_or_mac: str) -> Run | None:
        for r in self.runs:
            if name_or_mac in (r.name, r.mac):
                return r
        return None

    @classmethod
    def from_config(cls, cfg) -> "Layout":
        runs, dark = [], []
        for mac, d in sorted(cfg.devices.items(), key=lambda kv: kv[1].get("order", 0)):
            if d.get("enabled", True) is False:
                dark += [mac, d.get("name")]
                continue
            count = d.get("pixel_count")
            if not count:
                dark += [mac, d.get("name")]
                continue   # count not confirmed yet: not part of the strip
            cal = calibrate.read(d)
            runs.append(Run(mac=mac, name=d.get("name") or mac, count=int(count),
                            reverse=bool(d.get("reversed")), hidden=set(d.get("hidden") or []),
                            geometry=d.get("geometry") or [],
                            trim=tuple(cal["gain"]) if cal["gain"] != [1.0, 1.0, 1.0] else None,
                            bright=cal["brightness"], rgamma=cal["gamma"], fade=cal["fade"], floor=cal["floor"],
                            role=d.get("role") if d.get("role") in ROLES else None,
                            guess=bool(d.get("geometry_guess")),
                            follows=str(d["follows"]) if d.get("follows") else None,
                            dead=dead_bulbs(d),
                            extends=str(d["extends"]) if d.get("extends") else None,
                            aspect=run_aspect(d)))
        return cls(runs, cfg.data.get("zones", []), cfg.data.get("target_aliases"), dark + _house_names(cfg))

    def summary(self) -> str:
        lines = [f"virtual strip: {self.n} visible bulbs, x {self.minx:.1f}..{self.maxx:.1f}, y {self.miny:.1f}..{self.maxy:.1f}"]
        for r in self.runs:
            if r.pixels:
                lines.append(f"  {r.name:<12} {r.mac}  bulbs {r.count}, visible {len(r.pixels)}, hidden {sorted(r.hidden)}"
                             + (f", dead {sorted(r.dead)}" if r.dead else "")
                             + f", reverse={r.reverse}, virtual {r.pixels[0].i}..{r.pixels[-1].i}")
        for z, idx in self.zones.items():
            lines.append(f"  zone {z!r}: {len(idx)} bulbs")
        return "\n".join(lines)
