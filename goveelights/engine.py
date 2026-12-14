"""Render loop: one clock drives every run, so effects stay in sync around
the whole roofline."""
from __future__ import annotations

import collections
import logging
import math
import threading
import time

from . import calibrate
from .audio import AudioState
from .color import Color, output_gamma
from .layout import Layout
from .output import Output
from .scene import Scene, blend

log = logging.getLogger(__name__)


def to_device_frames(layout: Layout, colors: list[Color], gamma: float = 1.0,
                     dither: list | None = None) -> dict[str, list[tuple[int, int, int]]]:
    """Virtual-strip colours -> per-run frames in physical bulb order (hidden bulbs dark).
    Applies each run's calibration (colour gain, brightness, gamma, far-end fade
    compensation; see calibrate.py), which is a no-op for an untouched run. With a `dither` error buffer (one [r, g, b] per
    pixel, kept between frames), values between two 8-bit levels alternate over time
    so slow dim fades look smooth instead of stepping (temporal dithering)."""
    frames = {r.mac: [(0, 0, 0)] * r.count for r in layout.runs}
    mult, rgam = calibrate.pixel_gains(layout)
    floors = calibrate.pixel_floors(layout)
    for k, (p, c) in enumerate(zip(layout.pixels, colors)):
        m = mult[k] if mult is not None else None
        vals = (c[0] * m[0], c[1] * m[1], c[2] * m[2]) if m else c
        rg = rgam[k] if rgam is not None else None
        fl = floors[k] if floors is not None else 0
        out = []
        for ch in range(3):
            v = min(1.0, max(0.0, vals[ch]))
            if gamma != 1.0:
                v = v ** gamma
            if rg is not None:
                v = v ** rg
            v *= 255.0
            if fl and v < fl:                              # the run's dim floor: steady, never dithered
                q = fl if v >= fl * 0.5 else 0
                if dither is not None:
                    dither[k][ch] = 0.0
                out.append(q)
                continue
            if dither is not None and v < 0.5:             # truly dark stays dark (no stray blips)
                q = 0
                dither[k][ch] = 0.0
                out.append(q)
                continue
            if dither is not None and v < 48.0:            # only where steps are visible
                v += dither[k][ch]
                q = int(min(255, max(0, round(v))))
                dither[k][ch] = max(-0.5, min(0.5, v - q))
            else:
                q = int(v + 0.5)
                if dither is not None:
                    dither[k][ch] = 0.0
            out.append(q)
        frames[p.mac][p.local] = (out[0], out[1], out[2])
    return frames


def calibrated_preview(layout: Layout, colors: list[Color]) -> list[Color]:
    """The colours with each run's calibration (brightness, gain, far-end fade, run gamma)
    applied as the boxes get them, but still linear (no global gamma), for the preview.
    The same list when no run is calibrated. The dim floor is left out: it only changes
    levels a few steps above off, which the phone's preview can't show anyway."""
    mult, rgam = calibrate.pixel_gains(layout)
    if mult is None and rgam is None:
        return colors
    out = []
    for k, c in enumerate(colors):
        m = mult[k] if mult is not None else None
        if m:
            c = (min(1.0, max(0.0, c[0] * m[0])), min(1.0, max(0.0, c[1] * m[1])), min(1.0, max(0.0, c[2] * m[2])))
        rg = rgam[k] if rgam is not None else None
        if rg is not None:
            c = tuple(min(1.0, max(0.0, v)) ** rg for v in c)
        out.append(c)
    return out


def _px(frame, k: int):
    """One bulb of a physical frame (ints) as a 0..1 colour, for the preview."""
    if not frame or not 0 <= k < len(frame):
        return (0.0, 0.0, 0.0)
    c = frame[k]
    return (c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)


def _thread_cpu() -> float:
    return time.thread_time()


def _cpu_time() -> float:
    """CPU seconds used by this thread (time.thread_time), or perf_counter where a platform
    can't tell (then the governor sees wall time, as it always did)."""
    global _cpu_time
    try:
        _thread_cpu()
        _cpu_time = _thread_cpu
    except (AttributeError, OSError):
        _cpu_time = time.perf_counter
    return _cpu_time()


class _Still:
    """A frozen frame standing in for the outgoing scene when a fade starts mid-fade."""
    def __init__(self, cols):
        self.cols = list(cols)

    def render(self, t, layout, master=None, audio=None):
        return self.cols


class OnlyOn:
    """What is on the house while a show cue plays only on part of it (cue "only": a run
    or zone name): the look that was on carries on everywhere else (`base`), and each part
    shows its own cue's look (`parts`: [name, scene, speed], later ones on top). A new cue on
    a part already covered by an earlier one replaces it; a whole-house cue ends them all
    (the engine then holds a plain scene again). The newest part comes in with the cue's
    transition, over that part only, from what that part showed (`leaving`: the parts it
    replaced, drawn only into the fade's "before").

    Speeds: the base keeps the speed it had when the first part came in, and an earlier
    part keeps the speed it had when a newer one arrived; only the newest part follows the
    engine's master speed (the cue look's own speed, and the Speed slider while it plays)."""

    def __init__(self, base, parts: list, fade: tuple | None = None, base_speed: float | None = None,
                 leaving: list | None = None):
        self.base, self.parts, self.fade = base, parts, fade      # fade: (start t, seconds, mix fn)
        self.base_speed = base_speed
        self.leaving = leaving or []

    @classmethod
    def over(cls, current, scene, name: str, layout, start: float, fade_s: float, mix,
             speed_now: float | None = None) -> "OnlyOn":
        """`scene` on part `name` over `current` (a plain scene, an OnlyOn, or None).
        speed_now: the master speed until now, which the look(s) carrying on keep."""
        new = set(layout.layer_indices(name))
        if isinstance(current, OnlyOn):
            base, base_speed = current.base, current.base_speed
            old = [[pt[0], pt[1], pt[2] if pt[2] is not None else speed_now] for pt in current.parts]
            parts = [pt for pt in old if not set(layout.layer_indices(pt[0])) <= new]
            leaving = [pt for pt in old if set(layout.layer_indices(pt[0])) <= new]
        else:
            base, base_speed, parts, leaving = current, speed_now, [], []
        parts.append([name, scene, None])
        fading = fade_s > 0
        return cls(base, parts, (start, fade_s, mix) if fading else None, base_speed, leaving if fading else None)

    @staticmethod
    def _m(master, speed):
        return master if speed is None or master is None else {**master, "speed": speed}

    def render(self, t, layout, master=None, audio=None):
        out = (list(self.base.render(t, layout, self._m(master, self.base_speed), audio)) if self.base is not None
               else [(0.0, 0.0, 0.0)] * layout.n)
        fade, before = self.fade, None
        for k, (name, sc, speed) in enumerate(self.parts):
            if fade is not None and k == len(self.parts) - 1:
                f = (t - fade[0]) / fade[1]
                if f >= 1:
                    self.fade = fade = None
                    self.leaving = []
                else:
                    before = list(out)
                    for lname, lsc, lspeed in self.leaving:   # what this part showed until now
                        cols = lsc.render(t, layout, self._m(master, lspeed), audio)
                        for i in layout.layer_indices(lname):
                            before[i] = cols[i]
            cols = sc.render(t, layout, self._m(master, speed), audio)
            for i in layout.layer_indices(name):
                out[i] = cols[i]
        if before is not None:
            out = fade[2](before, out, max(0.0, (t - fade[0]) / fade[1]))
        return out


class FrameGovernor:
    """Automatic frame rate for a slow computer (a Raspberry Pi, an old laptop).

    The render loop reports how long each frame took (render + send). While that stays
    well inside the frame budget (1/fps) nothing happens: the configured rate is used and
    the frames are exactly what they would be without it. If the average cost stays above
    `high` x the budget for `down_after` seconds, the rate steps down (20 -> 15 -> 12 fps);
    once the average is below `low` x the budget of the next faster step for `up_after`
    seconds it steps back up. Effects are driven by time, not frame count, so a lower rate
    only means fewer in-between frames, never a different look or a slower show."""

    STEPS = (20.0, 15.0, 12.0)

    def __init__(self, enabled: bool = True, down_after: float = 3.0, up_after: float = 10.0,
                 high: float = 0.9, low: float = 0.6, alpha: float = 0.2):
        self.enabled = enabled
        self.down_after, self.up_after, self.high, self.low, self.alpha = down_after, up_after, high, low, alpha
        self.configured = 0.0
        self.ladder: list[float] = []
        self.level = 0
        self.cost = 0.0                 # smoothed seconds per frame
        self._over_since: float | None = None
        self._cheap_since: float | None = None
        self.changes = 0
        self.last_change = 0.0          # time.time() of the last step
        self.reason = ""

    def _setup(self, fps: float):
        self.configured = fps
        self.ladder = [fps] + [s for s in self.STEPS if s < fps - 1e-9]
        self.level = 0
        self._over_since = self._cheap_since = None
        self.reason = ""

    def fps_for(self, configured: float) -> float:
        """The rate to run at now, for this configured rate."""
        configured = max(1.0, float(configured))
        if configured != self.configured:
            self._setup(configured)
        if not self.enabled:
            return configured
        return self.ladder[min(self.level, len(self.ladder) - 1)]

    def update(self, cost_s: float, now: float, configured: float) -> float:
        """Record one frame's cost (seconds) at monotonic time `now`; returns the rate to use."""
        fps = self.fps_for(configured)
        if not self.enabled:
            return fps
        self.cost = cost_s if self.cost <= 0 else self.cost + self.alpha * (cost_s - self.cost)
        budget = 1.0 / fps
        if self.cost > self.high * budget and self.level < len(self.ladder) - 1:
            self._cheap_since = None
            if self._over_since is None:
                self._over_since = now
            elif now - self._over_since >= self.down_after:
                self._step(+1, f"frames took {self.cost * 1000:.0f} ms, close to the "
                               f"{budget * 1000:.0f} ms a frame has at {fps:g} fps")
        else:
            self._over_since = None
            if self.level > 0 and self.cost < self.low / self.ladder[self.level - 1]:
                if self._cheap_since is None:
                    self._cheap_since = now
                elif now - self._cheap_since >= self.up_after:
                    self._step(-1, "back up: frames are cheap again")
            else:
                self._cheap_since = None
        return self.ladder[min(self.level, len(self.ladder) - 1)]

    def _step(self, d: int, why: str):
        top = len(self.ladder) - 1
        old = self.ladder[min(self.level, top)]
        self.level = max(0, min(self.level + d, top))
        self._over_since = self._cheap_since = None
        self.changes += 1
        self.last_change = time.time()
        self.reason = "" if self.level == 0 else why
        log.warning("frame rate %g -> %g fps (%s)", old, self.ladder[self.level], why)

    def state(self, configured: float | None = None) -> dict:
        """For /api/status: `configured` is the engine's frame-rate setting. Read-only:
        this runs on the web server's thread, and only the engine thread changes the
        ladder (on its next frame), so a settings change can't pull it out from under it."""
        conf = self.configured
        if configured is not None and max(1.0, float(configured)) != conf:
            conf = max(1.0, float(configured))      # not seen by the engine yet: it restarts at the top
            fps = conf
        elif self.ladder and self.enabled:
            fps = self.ladder[min(self.level, len(self.ladder) - 1)]
        else:
            fps = conf
        return {"enabled": self.enabled, "configured_fps": conf, "fps": fps,
                "slowed": bool(self.enabled and self.level > 0), "cost_ms": round(self.cost * 1000, 1),
                "budget_ms": round(1000.0 / fps, 1) if fps else 0.0, "changes": self.changes,
                "last_change": round(self.last_change) if self.last_change else None, "reason": self.reason}


class Engine:
    def __init__(self, layout: Layout, output: Output, fps: float = 20.0, gamma: float = 1.0,
                 brightness: float = 1.0):
        self.layout, self.output = layout, output
        self.fps, self.gamma, self.brightness = fps, gamma, brightness
        self.live = False          # False: render for preview only, lights untouched
        self.master = {"speed": 1.0, "hue": 0.0, "palette": "", "bpm": 120.0}
        self.blackout = False
        self.dither = True                       # smooth dim fades (temporal dithering)
        self._dither_buf = [[0.0, 0.0, 0.0] for _ in layout.pixels]
        self.overlays: dict[str, tuple] = {}   # name -> (scene, blend, opacity[, until, start, decay]): weather, pad hits
        self.dim = 1.0                          # late-night dimming from the schedule
        # Shows -> "Try it now": (level, monotonic end) stands in for `dim` until then, and
        # lapses by itself, so the house comes back even if the phone that asked goes away
        self.dim_try: tuple[float, float] | None = None
        self.dim_clock = time.monotonic
        self.audio = AudioState()               # music from a listening phone (POST /api/beat)
        self.hue_sweep: tuple[float, float] | None = None   # (start, seconds): one trip round the colour wheel
        self.transition = "crossfade"
        # The Bulb check: a callable t -> {mac: physical frame (ints)} that stands in for
        # the scene on the lights (and the preview) while it is set; nothing else changes,
        # so the scene, shows and schedule carry on underneath and are back the moment it
        # is cleared. takeover_live: send its frames even while the engine isn't live.
        self.takeover = None
        self.takeover_live = False
        self.scene: Scene | None = None
        self._prev: Scene | None = None
        self._prev_speed: float | None = None     # the outgoing look's own speed while it fades out
        self._mixed: list[Color] | None = None     # last crossfade frame (before overlays)
        self._fade_start, self._fade_s = 0.0, 0.0
        # perf_counter: before 3.13, Windows' monotonic()/time() tick only every 15.6 ms,
        # which would make the t handed to effects step unevenly at 20-60 fps.
        self.t0 = time.perf_counter()
        self._wall0, self._pc0 = time.time(), self.t0
        self.last_colors: list[Color] = []      # what was rendered (before each run's calibration)
        self.preview_colors: list[Color] = []   # the same with each run's calibration: the phone's preview
        self.stats = {"frames": 0, "render_ms": 0.0, "send_ms": 0.0, "late": 0}
        self.governor = FrameGovernor()          # slows to 15/12 fps only if frames can't keep up
        self.health = None                       # outhealth.OutputHealth: when each frame went out
        self._peak = 0.0                         # the recent slowest frame (s): how early to start drawing
        # For the preview-tile worker (thumbs.py) and the phone's live stream: whether a frame
        # is being drawn or sent right now, when the next one starts (perf_counter), and a
        # condition signalled after every frame (frame_seq counts them).
        self.busy = False
        self.next_wake = 0.0
        self.frame_seq = 0
        self.frame_cond = threading.Condition()
        self._late_at: collections.deque[float] = collections.deque(maxlen=3)   # when the last late frames were
        self._run = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._live_lock = threading.Lock()

    def now(self) -> float:
        return time.perf_counter() - self.t0

    def wall(self) -> float:
        """time.time() with perf_counter resolution, for overlay fades and the hue sweep
        (their start/until are wall-clock times). Re-anchors if the clocks drift apart
        (clock set, NTP step, sleep)."""
        pc = time.perf_counter()
        w = self._wall0 + (pc - self._pc0)
        real = time.time()
        if abs(real - w) > 0.25:
            self._wall0, self._pc0, w = real, pc, real
        return w

    TRANSITIONS = ["cut", "crossfade", "wipe", "wipe-back", "rise", "iris", "flash", "black"]

    def set_scene(self, scene: Scene | None, fade_s: float = 0.0, continuous: bool = False,
                  transition: str = "crossfade", speed: float | None = None, only: str | None = None,
                  under: tuple | None = None):
        """only: a run or zone name: the scene plays there only and what is on carries on
        everywhere else (OnlyOn; a show cue's "only on"); its transition is over that part.
        continuous=True: an edited version of the playing scene (keeps motion state).
        transition: how the old scene gives way to the new one over fade_s seconds.
        speed: the incoming look's own speed (master["speed"] becomes it); during a
        crossfade the outgoing look keeps the speed it had until it has faded out.
        None: the speed is left as it is (and both share it).
        under (with only): (scene, speed) the part goes over instead of what is on now: a
        paused show coming back puts its own base back, not the look that paused it."""
        if transition == "cut":
            fade_s = 0.0
        self.transition = transition if transition in self.TRANSITIONS else "crossfade"
        with self._lock:
            if only and scene is not None:
                kind = self.transition
                mix = lambda a, b, f: self._transition(a, b, f, kind)  # noqa: E731
                if under is not None:
                    # back over what was on before something else took over: the whole house
                    # comes back with the transition, the part with no fade of its own
                    scene = OnlyOn.over(under[0], scene, str(only), self.layout, self.now(), 0.0, mix,
                                        speed_now=under[1])
                else:
                    scene = OnlyOn.over(self.scene, scene, str(only), self.layout, self.now(), fade_s, mix,
                                        speed_now=float(self.master.get("speed", 1.0)))
                    fade_s = 0.0
                continuous = False
            if continuous and scene is not None:
                # copy the effect memory if the old scene keeps rendering in a fade
                scene.adopt_state(self.scene, copy=fade_s > 0 and self.scene is not None)
            now = self.now()
            mid = self._prev is not None and now < self._fade_start + self._fade_s
            if continuous and fade_s <= 0 and mid and scene is not None:
                pass                       # a live edit keeps the running crossfade going
            elif self.scene is not None and scene is not None and fade_s > 0:
                out = self.scene
                if mid and self._mixed is not None and len(self._mixed) == self.layout.n:
                    out = _Still(self._mixed)  # fade from what is on screen, not the incoming scene
                self._prev, self._fade_start, self._fade_s = out, now, fade_s
                self._prev_speed = None
                if speed is not None and not isinstance(out, _Still):
                    self._prev_speed = float(self.master.get("speed", 1.0))
            else:
                self._prev = None
            if speed is not None:
                self.master["speed"] = float(speed)
            self.scene = scene

    def frame_lead(self) -> float:
        """Extra seconds to render the music ahead when the frame-rate governor has slowed
        the frames down. A beat lands on average half a frame before the frame that shows
        it, and the Sync offset (audio.OFFSET_MS) was set at the configured rate; at 15 or
        12 fps that half frame is longer, so the beats would land late by the difference
        (8 ms at 15 fps, 17 ms at 12 fps, from 20)."""
        gov = getattr(self, "governor", None)
        try:
            cfg = max(1.0, float(self.fps))
            now = gov.fps_for(cfg) if gov is not None else cfg
        except Exception:  # noqa: BLE001 - pacing must never stop the lights
            return 0.0
        return max(0.0, 0.5 / max(1.0, now) - 0.5 / cfg)

    def render(self, t: float, wall: float | None = None) -> list[Color]:
        """The colours at show time t. wall: the wall-clock moment the frame is for (the
        render loop draws a frame a few ms before it goes out); now when not given."""
        with self._lock:
            scene, prev = self.scene, self._prev
            fade_start, fade_s = self._fade_start, self._fade_s
            prev_speed = self._prev_speed
        if wall is None:
            wall = self.wall()
        audio = self.audio.snapshot(wall + self.frame_lead()) if self.audio is not None else None
        if scene is None:
            # Only timed overlays (pad hits, visitor moments) play and expire over black;
            # persistent ones (weather) need a scene under them.
            if not any(len(o) > 3 for o in list(self.overlays.values())):
                return [(0.0, 0.0, 0.0)] * self.layout.n
            cols = [(0.0, 0.0, 0.0)] * self.layout.n
        else:
            cols = scene.render(t, self.layout, self.master, audio)
        self._mixed = None
        if prev is not None and scene is not None:
            f = max(0.0, (t - fade_start) / fade_s)    # t is read before a set_scene on another thread
            if f >= 1:
                with self._lock:
                    if self._prev is prev:
                        self._prev = None
            else:
                pm = self.master if prev_speed is None else {**self.master, "speed": prev_speed}
                old = prev.render(t, self.layout, pm, audio)
                cols = self._transition(old, cols, f)
                self._mixed = cols
        now = wall
        for name, ov in list(self.overlays.items()):
            sc, mode, op = ov[0], ov[1], ov[2]
            if len(ov) > 3:
                until, start, decay = ov[3], ov[4], ov[5]
                if now >= until:
                    if self.overlays.get(name) is ov:      # not re-triggered meanwhile
                        self.overlays.pop(name, None)
                    continue
                if decay:
                    op *= math.exp(-(now - start) / decay)
            elif scene is None:
                continue
            # overlays (pad hits, weather) keep their own look but hear the music and the tempo
            oc = sc.render(t, self.layout, {"bpm": self.master.get("bpm", 120.0)}, audio)
            cols = [blend(mode, a, b, op) for a, b in zip(cols, oc)]
        sweep = self.hue_sweep
        if sweep:
            st, dur = sweep
            k = (now - st) / dur
            if k >= 1:
                if self.hue_sweep is sweep:            # not restarted meanwhile by a pad hit
                    self.hue_sweep = None
            else:
                import colorsys
                sh = k
                cols = [colorsys.hsv_to_rgb((colorsys.rgb_to_hsv(*c)[0] + sh) % 1.0, *colorsys.rgb_to_hsv(*c)[1:])
                        if (c[0] or c[1] or c[2]) else c for c in cols]
        if self.overlays or self.hue_sweep:            # overlays can add light above 1.0
            cols = [(min(1.0, max(0.0, c[0])), min(1.0, max(0.0, c[1])), min(1.0, max(0.0, c[2]))) for c in cols]
        return cols

    def _transition(self, old, new, f, kind: str | None = None):
        """Mix old → new at progress f (0..1) in the current transition style (or `kind`)."""
        kind, px = kind or self.transition, self.layout.pixels
        lerp = lambda a, b, k: (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k)  # noqa: E731
        if kind in ("wipe", "wipe-back", "rise", "iris"):
            soft = 0.15
            out = []
            for p, a, b in zip(px, old, new):
                pos = {"wipe": 1 - p.nx, "wipe-back": p.nx, "rise": p.ny,
                       "iris": min(1.0, math.hypot(p.nx - 0.47, (p.ny - 1.0) * 0.5) * 1.6)}[kind]
                k = min(1.0, max(0.0, (f * (1 + soft) - pos) / soft))
                out.append(lerp(a, b, k))
            return out
        if kind == "flash":
            w = (1.0, 1.0, 1.0)
            return [lerp(a, w, f * 2) for a in old] if f < 0.5 else [lerp(w, b, (f - 0.5) * 2) for b in new]
        if kind == "black":
            return [lerp(a, (0, 0, 0), f * 2) for a in old] if f < 0.5 else [lerp((0, 0, 0), b, (f - 0.5) * 2) for b in new]
        return [lerp(a, b, f) for a, b in zip(old, new)]

    def _tick_takeover(self, tk, t0: float, at: float | None = None) -> bool:
        try:
            frames = tk(self.now() if at is None else at - self.t0)
        except Exception:  # noqa: BLE001
            log.exception("bulb check frame failed")
            return False
        if frames is None:
            return False
        if self.blackout:                         # Blackout wins over the check too
            frames = {mac: [(0, 0, 0)] * len(fr) for mac, fr in frames.items()}
        self.last_colors = self.preview_colors = [_px(frames.get(p.mac), p.local) for p in self.layout.pixels]
        self.stats["render_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        if self.live or self.takeover_live:
            self._send(frames, at, takeover=True)
        self.stats["frames"] += 1
        return True

    def _send(self, frames: dict, at: float | None, takeover: bool = False):
        """Hand one tick's frames to the output. at: the perf_counter moment they are for
        (the render loop draws ahead, then waits for it, so frames leave evenly spaced
        whatever each one cost to draw). All the boxes' frames go out back to back."""
        late = False
        if at is not None:
            wait = at - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            else:
                late = wait < -0.002
            if not (self.live or (takeover and self.takeover_live)):
                return                           # the lights were released while this frame waited
        a = time.perf_counter()
        try:
            many = getattr(self.output, "send_frames", None)
            if many is not None:
                many(frames)
            else:
                for mac, frame in frames.items():
                    self.output.send_frame(mac, frame)
        finally:
            b = time.perf_counter()
            self.stats["send_ms"] = round((b - a) * 1000, 2)
            if self.health is not None:
                self.health.send_round(a, (b - a) * 1000, late)

    def tick(self, at: float | None = None):
        """Draw one frame and send it. at (perf_counter time): the moment the frame is
        for; the frame is drawn for that moment and sent when it comes (the render loop).
        None: drawn and sent now (tests, tools)."""
        t0 = time.perf_counter()
        self.stats["send_ms"] = 0.0
        tk = self.takeover
        if tk is not None and self._tick_takeover(tk, t0, at):
            return
        # effects that fade or mix "as light" follow the gamma the boxes get (color.GAMMA)
        with output_gamma(self.gamma):
            if at is None:
                cols = self.render(self.now())
            else:
                cols = self.render(at - self.t0, self.wall() + (at - t0))
        dim = self.dim
        tr = self.dim_try                       # read once: the web thread may set or clear it meanwhile
        if tr is not None:
            if self.dim_clock() < tr[1]:
                dim = tr[0]
            elif self.dim_try is tr:            # ran out (a newer try, or a Stop, is left alone)
                self.dim_try = None
        if self.blackout:
            cols = [(0.0, 0.0, 0.0)] * len(cols)
        elif self.brightness * dim != 1.0:
            b = self.brightness * dim
            cols = [(c[0] * b, c[1] * b, c[2] * b) for c in cols]
        self.last_colors = cols
        self.preview_colors = calibrated_preview(self.layout, cols)
        frames = None
        if self.live:
            frames = to_device_frames(self.layout, cols, self.gamma, self._dither_buf if self.dither else None)
        st = self.stats
        st["frames"] += 1
        st["render_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        if frames is not None:
            self._send(frames, at)

    def set_live(self, on: bool, release: bool = True, force: bool = False):
        """Start/stop sending to the lights. Rendering (preview) continues either way.
        force=True re-takes every box even if we're already live."""
        with self._live_lock:          # schedule and UI can race here
            if on and (force or not self.live):
                try:
                    self.output.start(force=force)
                except TypeError:                  # outputs without a force option
                    self.output.start()
                self.live = True
            elif not on and self.live:
                self.live = False
                if release and not (self.takeover is not None and self.takeover_live):
                    self.output.stop()     # a lights-off bulb check still drives the boxes

    def start(self, live: bool = True):
        """Start the render loop (and, if live, take control of the lights)."""
        if live:
            self.set_live(True)
        if self._run:
            return
        self._run = True
        self._thread = threading.Thread(target=self._loop, name="engine", daemon=True)
        self._thread.start()

    def stop(self, release: bool = True):
        self._run = False
        if self._thread:
            self._thread.join(timeout=2)
        self.set_live(False, release=release)

    def _lead(self, budget: float) -> float:
        """How long before a frame's moment to start drawing it: the recent slowest frame
        plus 3 ms, never more than 60% of the frame's budget (a slow frame then just goes
        out a little late, as before)."""
        return min(0.6 * budget, self._peak + 0.003)

    def _loop(self):
        fps = max(1.0, float(self.fps))
        nxt = time.perf_counter() + self._lead(1.0 / fps)
        while self._run:
            wake = nxt - self._lead(1.0 / max(1.0, fps))
            self.next_wake = wake
            delay = wake - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            self.busy = True
            c0 = _cpu_time()
            try:
                self.tick(at=nxt)
            except Exception:  # noqa: BLE001
                log.exception("render failed")
            cpu = _cpu_time() - c0
            # drawing and sending, not the wait for the frame's moment
            cost = (self.stats.get("render_ms", 0.0) + self.stats.get("send_ms", 0.0)) / 1000.0
            self._peak = max(cost, self._peak * 0.98)
            self.stats["cpu_ms"] = round(cpu * 1000, 2)
            t1 = time.perf_counter()
            try:
                # The governor is fed this thread's own CPU time for the frame, not the wall
                # time: waiting for Python's lock while the web server draws a preview tile
                # (or answers the phone) is not the look being too heavy for this computer,
                # and stepping the house down to 15 fps would not help it. (On Windows the
                # thread clock ticks in 15.6 ms steps; the governor's running average evens
                # that out.) But frames that keep going out late (3 in 3 s) mean the computer
                # itself can't keep up (another program has the CPU, a one-core Pi): then the
                # governor sees the wall time, as it always did, and can step down.
                late = self._late_at
                busy_box = len(late) == late.maxlen and t1 - late[0] <= 3.0
                fps = self.governor.update(max(cpu, cost) if busy_box else cpu, t1, self.fps)   # fps can change while running
            except Exception:  # noqa: BLE001 - pacing must never stop the lights
                if not getattr(self, "_gov_failed", False):
                    self._gov_failed = True
                    log.exception("frame-rate governor failed; using the configured rate")
                fps = self.fps
            nxt += 1.0 / max(1.0, fps)
            if nxt - self._lead(1.0 / max(1.0, fps)) < time.perf_counter():
                self.stats["late"] += 1          # fell behind: a full frame after the late one, no burst to catch up
                self._late_at.append(t1)
                nxt = time.perf_counter() + 1.0 / max(1.0, fps)
            self.next_wake = nxt - self._lead(1.0 / max(1.0, fps))
            self.busy = False
            with self.frame_cond:
                self.frame_seq += 1
                self.frame_cond.notify_all()
