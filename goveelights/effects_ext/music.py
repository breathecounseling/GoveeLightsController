"""Effects that dance to the music the phone hears (Play -> Listen; see goveelights/audio.py).

    music_rows  the front gable's zigzag as a bass meter: rows light from the bottom up
                with every kick, the whole thing flashes on the beat and changes colour
                with each beat; the rest of the house glows with the loudness and the
                apex flashes white on the beat.
    beat_chase  dots that drift, then jump ahead on every beat (and turn round every few
                beats), colours stepping on each beat, brightness riding the loudness.
    house_hit   a whole-house hit: every run goes black for a moment, then flashes white
                together. Two layers of it frame the others (Blackout with Multiply below
                what should go dark, Flash with Add on top); it follows a timer, the
                fireworks' grand finales, or the music's drops.
    beat (FX)   any layer's brightness follows the beat, the loudness or the bass, with an
                optional white flash on the beat.

Drops (off unless a layer turns them on): music_rows and beat_chase hush the house when
the music breaks down (the loudness steps down to under half of what it just was and stays
there) and hit every run with a white flash on the first strong kick that brings the song
back to full loudness. Without music they stage one every
`phrase` beats on the tempo: the rows climb for four beats, the house goes black
for the last beat, then the hit.

Without music the generators keep time with the master tempo (tap tempo), so they look
right in previews and with the phone locked; the FX does nothing without music unless
its "without music" option says to keep the tempo.
"""
from __future__ import annotations

import math

from ..audio import NO_BEAT, env, pulse
from ..color import BLACK
from ..effects import EFFECTS, Param, coord, frame_effect
from ..effects import Tone
from ..fx import fx
from .occasions import field

GROUP = "Music"
PARTY = ["#ff0060", "#ff7a00", "#ffd400", "#00ff7a", "#00b4ff", "#8a2cff"]
MAX_DT = 0.6


def _new_beat(st: dict, m: dict) -> bool:
    """True on the frame a new beat starts. With the layer's beat count (pulse()'s
    ``count``) that is when the count passes the highest one seen, so a grid that glides
    back a little never counts a beat twice. Without it: when the time since the beat
    wraps round (falls back by more than half), not on a small backward correction."""
    age, cnt = m["beat_age"], m.get("count")
    prev = st.get("age")
    st["age"] = age
    if cnt is not None:
        top = st.get("cnt")
        if top is None or cnt < top - 4:        # first frame, or a new grid (scene rebuilt)
            st["cnt"] = cnt
            return False
        if cnt > top:
            st["cnt"] = cnt
            return True
        return False
    st.pop("cnt", None)
    return prev is not None and age < prev - 0.03 and age < prev * 0.5


# drops (live music). A breakdown is the loudness falling, within a couple of seconds, under
# QUIET x the loudest it was just before (ONSET_S): a sudden step down, not a song's slow
# swell. That loudness is then held as the song's reference while the breakdown lasts
# (an average that kept adapting would call the breakdown's own soft kicks a return). After
# ARM s of it the house hushes; the drop is the first kick (bass over HIT_BASS) with the
# loudness back up to BACK x the reference and at least JUMP x the breakdown's own quietest,
# within LATE s of the breakdown ending. A breakdown that ends without a drop eases the
# house back up; one that lasts longer than LONG s is a quiet verse: the house eases back
# up but the drop still waits for the song to return.
FAST_S, ONSET_S, BUCKET_S = 0.3, 1.5, 0.25
QUIET, ARM, HIT_BASS, BACK, JUMP = 0.5, 1.5, 0.5, 0.75, 1.6
LATE, LONG, GIVE_UP = 1.5, 10.0, 60.0
HUSH = 0.85                         # how dark the house gets in a breakdown (live music)
WHITE = (1.0, 1.0, 1.0)


def _live_drops(d: dict, m: dict, dt: float) -> tuple[float, bool]:
    """One frame of the live drop detector (state ``d``): (how dark the house should be
    0..1 before easing, True on the frame of the drop)."""
    lv = m["level"]
    d["fast"] = lv if d.get("fast") is None else d["fast"] + (lv - d["fast"]) * _ease(dt, FAST_S)
    fast = d["fast"]
    # the loudest the song was in the last ONSET_S (maxima of BUCKET_S slices)
    ring = d.setdefault("ring", [])
    d["bt"] = d.get("bt", 0.0) + dt
    if not ring or d["bt"] >= BUCKET_S:
        ring.append(fast)
        d["bt"] = 0.0
        del ring[:-int(ONSET_S / BUCKET_S)]
    else:
        ring[-1] = max(ring[-1], fast)
    ref = d.get("ref")
    if ref is None:                                # listening for a breakdown
        top = max(ring)
        if top > 0.08 and fast < QUIET * top:
            d["ref"], d["quiet"], d["qmin"], d["late"] = top, 0.0, fast, 0.0
        return 0.0, False
    hit = (m["bass"] >= HIT_BASS and lv >= BACK * ref and lv >= JUMP * d["qmin"]
           and d["quiet"] >= ARM)
    if fast < QUIET * ref:                         # still in the breakdown
        d["quiet"] += dt
        d["qmin"] = min(d["qmin"], fast)
        d["late"] = 0.0
    else:
        d["late"] += dt
    if hit or d["quiet"] > GIVE_UP or (d["late"] > 0 and (d["quiet"] < ARM or d["late"] > LATE)):
        d["ref"] = None                            # the drop, or the breakdown is over
        ring[:] = [fast]
        return 0.0, hit
    if d["late"] > 0 or d["quiet"] > LONG:
        return 0.0, False                          # coming back up (or a long quiet verse)
    return HUSH * min(1.0, max(0.0, d["quiet"] - 0.5) / 1.5), False


def _drops(st: dict, m: dict, dt: float, beats: float | None, phrase: int) -> dict:
    """The drop machinery for one layer: {"dark": 0..1 (blackout before the hit),
    "hit": 0..1 (the whole-house flash), "build": 0..1 (the last beats before a staged
    drop)}. With music (m["music"] >= 0.5) it listens for breakdowns and drops; without it
    (the tempo) it stages one every `phrase` beats; phrase 0: never."""
    d = st.get("drops")
    if d is None:
        d = st["drops"] = {"age": NO_BEAT, "dk": 0.0}
    d["age"] = min(NO_BEAT, d["age"] + dt)
    out = {"dark": 0.0, "hit": 0.0, "build": 0.0}
    if phrase <= 0:
        return out
    if m["music"] >= 0.5:
        want, hit = _live_drops(d, m, dt)
        if hit:
            d["age"], d["dk"] = 0.0, 0.0           # the flash takes over from the dark at once
        elif want >= d["dk"]:
            d["dk"] = want
        else:                                      # no drop came: ease the house back up
            d["dk"] += (want - d["dk"]) * _ease(dt, 0.4)
        out["dark"] = d["dk"]
        out["hit"] = env(d["age"], 0.4)
        return out
    if beats is None:
        return out
    pos = beats % phrase                           # staged on the tempo
    if beats >= phrase and pos < 1.0:
        out["hit"] = env(m["beat_age"], 0.4)       # beat_age: seconds since this (the drop's) beat
    if pos >= phrase - 5:
        out["build"] = min(1.0, (pos - (phrase - 5)) / 3.5)
    if pos >= phrase - 1.25:                       # a quarter beat to fade, then a whole beat of black
        out["dark"] = min(1.0, (pos - (phrase - 1.25)) / 0.25)
    return out


def _ease(dt: float, tau: float) -> float:
    return 1.0 - math.exp(-dt / max(1e-3, tau)) if dt > 0 else 0.0


def _mix(a, b, f):
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)


# ------------------------------------------------------------ music rows
@frame_effect("music_rows", "Music rows (bass meter)", [
    Param("colors", "colors", PARTY, help="each beat moves on to the next colour"),
    Param("height", "number", 1.0, "Bass height", 0.2, 1.6, 0.05, help="how far up the rows a full kick reaches"),
    Param("decay", "number", 0.3, "Beat flash (s)", 0.05, 1.5, 0.05, help="how long each beat's flash lasts"),
    Param("fall", "number", 0.35, "Fall (s)", 0.05, 2, 0.05, help="how fast the lit rows drop back"),
    Param("floor", "number", 0.08, "Unlit rows", 0, 0.5, 0.01, help="glow of the rows above the bass"),
    Param("rest", "number", 0.7, "Rest of the house", 0, 1, 0.05, help="how strongly the other bulbs follow the music"),
    Param("idle", "choice", "tempo", options=["tempo", "still"],
          help="without music: keep time with the tempo, or hold a quiet glow"),
    Param("ripple", "number", 0.0, "Beat ripple", 0, 1, 0.05,
          help="on every beat a bright wave runs out from the gable along the roofline and the porch"),
    Param("accent", "number", 0.0, "Downbeat flash", 0, 1, 0.05,
          help="every fourth beat the whole house flashes white"),
    Param("drops", "choice", "off", "Drops (dark, then a white hit)", options=["on", "off"],
          help="on: the house goes dark in a breakdown and every run hits white on the drop"),
    Param("phrase", "int", 32, "Drop every (beats)", 0, 128, 4,
          help="without music: a staged drop every so many beats (0: none)"),
    Tone("flash_color", "#ffffff", "Flash colour",
         "the leading row's burn, the apex on the beat, the downbeat flash and the hit on the drop"),
], "The gable zigzag as a bass meter: rows light from the bottom up on every kick, flash and change "
   "colour on the beat; a wave runs out along the roofline on each beat, the house flashes white on "
   "the downbeat, goes dark in a breakdown and hits white on the drop.", group=GROUP)
def music_rows(t, ctx, P, st):
    hot = P.get("flash_color", WHITE)
    dt = min(MAX_DT, max(0.0, ctx.dt))
    L = ctx.layout
    F = field(L, ctx.idx)
    rows, n = F["rows"], max(1, F["n"])
    idle = P["idle"] == "tempo"
    m = pulse(ctx, P["decay"], idle, ctx.beats)
    cols = P["colors"] or [(1.0, 0.2, 0.5)]
    new = _new_beat(st, m)
    if new:
        st["k"] = st.get("k", 0) + 1
        st["from"] = st.get("cur", cols[0])
        st["since"] = 0.0
    k = st.get("k", 0)
    st["since"] = st.get("since", 1.0) + dt
    target = cols[k % len(cols)]
    cur = _mix(st.get("from", target), target, min(1.0, st["since"] / 0.12))     # quick colour change
    st["cur"] = cur
    top = cols[(k + 1) % len(cols)]
    phrase = P["phrase"] if P["drops"] == "on" and (idle or m["music"] > 0) else 0
    D = _drops(st, m, dt, ctx.beats, phrase)
    hit, dark, build = D["hit"], D["dark"], D["build"]
    drive = min(1.0, max(m["bass"], m["beat"] * 0.9) * P["height"])
    drive = max(drive, build, hit)                                             # the build climbs to the top
    h = st.get("h", 0.0)
    h += (drive - h) * (_ease(dt, 0.03) if drive > h else _ease(dt, P["fall"]))  # fast attack, slow fall
    st["h"] = h
    frame = [BLACK] * L.n
    fl, beat = P["floor"], m["beat"]
    cnt = m.get("count")
    down = beat * P["accent"] if (cnt if cnt is not None else k) % 4 == 0 else 0.0   # the downbeat
    boost = 0.72 + 0.28 * beat
    lit = h * n
    keep = 1.0 - dark
    for r, row in enumerate(rows):
        fill = max(0.0, min(1.0, lit - r))
        c = _mix(cur, top, r / max(1, n - 1) * 0.6)                                # a little gradient upwards
        if 0.0 < fill < 1.0 or (fill >= 1.0 and lit - r < 2.0):
            c = _mix(c, hot, 0.35 * beat * fill)                                # the leading row burns white
        v = (fl + (1.0 - fl) * fill) * boost
        c = (c[0] * v, c[1] * v, c[2] * v)
        w = max(hit * 0.9, down * 0.6 * fill)
        if w > 0:
            c = _mix(c, hot, w)
        if keep < 1.0:
            c = (c[0] * keep, c[1] * keep, c[2] * keep)
        for i in row:
            frame[i] = c
    rest_k = P["rest"]
    rest = F["rest"]
    if rest and rest_k > 0:
        lvl = max(m["level"] * 0.85, beat)
        v = (0.18 + 0.82 * lvl) * rest_k * (1.0 - 0.6 * build)                  # the rest holds back in the build
        rc = (cur[0] * v, cur[1] * v, cur[2] * v)
        # the beat's wave: a bright band running out from the gable's centre, along every run
        rip = P["ripple"]
        wave = None
        if rip > 0 and m["beat_age"] < 0.6:
            key = ("music-rows-reach", tuple(rest), F["cx"])
            c_ = st.get("reach")
            if c_ is None or c_[0] != key:
                px = L.pixels
                far = max((abs(px[i].x - F["cx"]) for i in rest), default=1.0) or 1.0
                c_ = st["reach"] = (key, [abs(px[i].x - F["cx"]) / far for i in rest])
            front = m["beat_age"] / 0.45                                        # out to the far end in 0.45 s
            fade = rip * (1.0 - m["beat_age"] / 0.6)
            wave = (c_[1], front, fade)
        hw = max(hit, down * 0.8)
        for j, i in enumerate(rest):
            c = rc
            if wave is not None:
                x = (wave[0][j] - wave[1]) * 7.0
                if -2.5 < x < 2.5:
                    e = math.exp(-x * x) * wave[2]
                    c = (c[0] + (cur[0] + (1 - cur[0]) * 0.4 - c[0]) * e,
                         c[1] + (cur[1] + (1 - cur[1]) * 0.4 - c[1]) * e,
                         c[2] + (cur[2] + (1 - cur[2]) * 0.4 - c[2]) * e)
            if hw > 0:
                c = _mix(c, hot, hw * 0.85)
            if keep < 1.0:
                c = (c[0] * keep, c[1] * keep, c[2] * keep)
            frame[i] = c
        for i in F["apex"]:
            frame[i] = _mix(frame[i], hot, max(beat, hit) * keep)
    return frame


# ------------------------------------------------------------ beat chase
@frame_effect("beat_chase", "Beat chase", [
    Param("colors", "colors", PARTY, help="dot colours; they step along on every beat"),
    Param("background", "color", "#000000"),
    Param("spacing", "number", 9, "Spacing (bulbs)", 2, 60, 1),
    Param("width", "number", 2.5, "Dot width (bulbs)", 0.5, 20, 0.5),
    Param("jump", "number", 4.5, "Jump per beat (bulbs)", 0, 30, 0.5),
    Param("speed", "number", 2.0, "Drift (bulbs/s)", 0, 30, 0.5),
    Param("flip", "int", 8, "Turn round every (beats)", 0, 64, 1, help="0: never"),
    Param("decay", "number", 0.25, "Beat flash (s)", 0.05, 1.5, 0.05),
    Param("axis", "choice", "strip", options=["strip", "run", "x"]),
    Param("idle", "choice", "tempo", options=["tempo", "still"], help="without music: keep time with the tempo, or just drift"),
    Param("hits", "number", 0.0, "Whole-house pulse", 0, 1, 0.05,
          help="on every beat the gaps between the dots light up in the beat's colour, on every run at once"),
    Param("drops", "choice", "off", "Drops (dark, then a white hit)", options=["on", "off"],
          help="on: the house goes dark in a breakdown and every run hits white on the drop"),
    Param("phrase", "int", 32, "Drop every (beats)", 0, 128, 4,
          help="without music: a staged drop every so many beats (0: none)"),
    Tone("flash_color", "#ffffff", "Flash colour", "the dots flash towards this on the beat, and every run hits it on the drop"),
], "Dots drift, then jump ahead on every beat and turn round every few beats; colours step on the beat, "
   "the whole house pulses with it and the brightness rides the loudness; dark in a breakdown, white on "
   "the drop.", group=GROUP)
def beat_chase(t, ctx, P, st):
    hot = P.get("flash_color", WHITE)
    dt = min(MAX_DT, max(0.0, ctx.dt))
    idle = P["idle"] == "tempo"
    m = pulse(ctx, P["decay"], idle, ctx.beats)
    d = st.get("dir", 1.0)
    new = _new_beat(st, m)
    if new:
        st["n"] = st.get("n", 0) + 1
        if P["flip"] and st["n"] % P["flip"] == 0:
            d = -d
        st["target"] = st.get("target", 0.0) + P["jump"] * d
    st["dir"] = d
    phrase = P["phrase"] if P["drops"] == "on" and (idle or m["music"] > 0) else 0
    D = _drops(st, m, dt, ctx.beats, phrase)
    hit, keep = D["hit"], 1.0 - D["dark"]
    speed = P["speed"] * (1.0 + 3.0 * D["build"])                     # the dots race in the build
    st["target"] = st.get("target", 0.0) + speed * d * dt
    pos = st.get("pos", st["target"])
    pos += (st["target"] - pos) * _ease(dt, 0.05)                      # the jump glides in ~0.1 s
    st["pos"] = pos
    cnt = st.get("n", 0)
    cols, bg = P["colors"] or [(1.0, 1.0, 1.0)], P["background"]
    sp, w = P["spacing"], P["width"]
    beat = m["beat"]
    bright = 0.5 + 0.5 * max(beat, min(1.0, m["level"] * 1.1))
    white = 0.45 * beat
    pv = P["hits"] * beat * 0.6
    if pv > 0:                                                         # the gaps pulse in the beat's colour
        bc = cols[cnt % len(cols)]
        bg = (bg[0] + (bc[0] - bg[0]) * pv, bg[1] + (bc[1] - bg[1]) * pv, bg[2] + (bc[2] - bg[2]) * pv)
    if hit > 0:
        bg = _mix(bg, hot, hit * 0.9)
    if keep < 1.0:
        bg = (bg[0] * keep, bg[1] * keep, bg[2] * keep)
    frame = [BLACK] * ctx.layout.n
    px, ax = ctx.layout.pixels, P["axis"]
    for i in ctx.idx:
        s, _ = coord(px[i], ax)
        x = s - pos
        best, cov = None, 0.0
        for kk in (math.floor((x - 0.5) / sp), math.floor((x + 0.5) / sp)):
            a = kk * sp
            o = max(0.0, min(x + 0.5, a + w) - max(x - 0.5, a))
            if o > cov:
                best, cov = kk, o
        if best is None or cov <= 0:
            frame[i] = bg
            continue
        c = cols[(best + cnt) % len(cols)]
        c = _mix(c, hot, max(white, hit))
        f = min(1.0, cov / min(1.0, w)) * bright
        c = _mix(bg, c, f)
        if keep < 1.0:
            c = (c[0] * keep, c[1] * keep, c[2] * keep)
        frame[i] = c
    return frame


# ------------------------------------------------------------ whole-house hit
CUES = ["timer", "fireworks finale", "music drops"]
FW_CUES = "fireworks-cues"          # ctx.cache key the fireworks layers publish their finales under


def fireworks_cue(cache: dict, clock: float) -> tuple[float, float]:
    """(dark, flash age) from the fireworks layers of this scene (see fireworks' ``hush``):
    dark 1 from a finale's hush until its first burst, the age (s) of the newest big burst
    (the finale's opening burst and its closing salvo), NO_BEAT if none."""
    cues = cache.get(FW_CUES) or {}
    hush, last = None, None
    for c in cues.values():
        a, b = c.get("hush") or (None, None)
        if a is not None and a <= clock < b and clock - a < 30:
            hush = a if hush is None else max(hush, a)
        for h in c.get("hits", ()):
            if h <= clock and (last is None or h > last):
                last = h
    dark = 0.0
    if hush is not None and (last is None or last < hush):
        dark = min(1.0, (clock - hush) / 0.35)          # the house fades out in a third of a second
    return dark, (clock - last if last is not None and clock - last < 60 else NO_BEAT)


@frame_effect("house_hit", "Whole-house hit (blackout and flash)", [
    Param("part", "choice", "flash", "Which half", options=["flash", "blackout"],
          help="flash: on top, every run flashes at once on the hit (it adds its light) · "
               "blackout: above the layers that should go dark before it (it multiplies them). "
               "With the Normal blend each half picks its own blend"),
    Param("cue", "choice", "timer", "Hit on", options=CUES,
          help="timer: every so many seconds · fireworks finale: the fireworks layers' grand finales "
               "(their 'Quiet before the finale') · music drops: the drops of the music the phone hears"),
    Param("every", "number", 30, "Every (s)", 2, 600, 1, help="timer: seconds between hits"),
    Param("first", "number", 10, "First hit at (s)", 0, 600, 0.5, help="timer: when the first hit lands"),
    Param("dark", "number", 0.6, "Blackout before (s)", 0, 5, 0.05,
          help="timer and music: how long the house is dark before the hit"),
    Param("flash", "number", 0.4, "Flash (s)", 0.05, 3, 0.05, help="how long the flash takes to fade"),
    Param("color", "color", "#ffffff", "Flash colour"),
    Param("phrase", "int", 32, "Drop every (beats)", 0, 128, 4,
          help="music drops without music: a staged drop every so many beats on the tempo (0: none)"),
], "A whole-house hit: every run goes black for a moment, then flashes together. Use two layers: "
   "Blackout above what should go dark, Flash on top (with the Normal blend they multiply and add "
   "by themselves). Times it to a timer, the "
   "fireworks' grand finales or the music's drops.", group=GROUP)
def house_hit(t, ctx, P, st):
    dt = min(MAX_DT, max(0.0, ctx.dt))
    clock, cue = ctx.clock, P["cue"]
    dark, age = 0.0, NO_BEAT
    if cue == "fireworks finale":
        dark, age = fireworks_cue(ctx.cache, clock)
    elif cue == "music drops":
        m = pulse(ctx, 0.25, True, ctx.beats)
        D = _drops(st, m, dt, ctx.beats, P["phrase"])
        dark = D["dark"]
        if D["hit"] > 0:
            age = -math.log(max(1e-9, D["hit"])) * 0.4  # back to seconds since the hit
    else:
        ev, first = max(0.5, P["every"]), P["first"]
        if clock >= first:
            age = (clock - first) % ev
        nxt = first if clock < first else first + (math.floor((clock - first) / ev) + 1) * ev
        lead = P["dark"]
        if lead > 0 and nxt - lead <= clock < nxt:
            dark = min(1.0, (clock - (nxt - lead)) / min(0.25, lead * 0.5))
    n = ctx.layout.n
    frame = [BLACK] * n
    if P["part"] == "blackout":
        v = 1.0 - dark
        c = (v, v, v)
        for i in ctx.idx:
            frame[i] = c
        return frame
    e = env(age, P["flash"]) if age < NO_BEAT else 0.0
    if e > 0.004:
        col = P["color"]
        c = (col[0] * e, col[1] * e, col[2] * e)
        for i in ctx.idx:
            frame[i] = c
    return frame


def _house_hit_blend(P: dict) -> str:
    """The blend a house_hit layer left on Normal gets: Normal would paint the house black
    (flash) or white (blackout) between hits."""
    return "multiply" if P.get("part") == "blackout" else "add"


EFFECTS["house_hit"].normal_blend = _house_hit_blend


# ------------------------------------------------------------ beat FX
@fx("beat", "Beat & loudness (music)", [
    Param("follow", "choice", "beat", options=["beat", "level", "bass"],
          help="beat: flash on each beat · level: follow the loudness · bass: follow the low end"),
    Param("amount", "number", 0.6, "Amount", 0, 1, 0.05, help="how dark the layer gets between beats / in quiet parts"),
    Param("decay", "number", 0.25, "Beat flash (s)", 0.05, 1.5, 0.05, help="how long each beat's flash lasts"),
    Param("flash", "number", 0.0, "White flash", 0, 1, 0.05, help="whiten the layer on each beat"),
    Param("idle", "choice", "still", options=["still", "tempo"],
          help="without music: leave the layer alone, or pulse with the tempo"),
], "Makes the layer's brightness follow the music the phone hears (Play → Listen).")
def beat_fx(frame, ctx, P, st):
    idle = P["idle"] == "tempo"
    if not getattr(ctx, "audio", None) and not idle:
        return frame
    m = pulse(ctx, P["decay"], idle, getattr(ctx, "beats", None))
    s = max(0.0, min(1.0, m[P["follow"]]))
    a = P["amount"]
    k = 1.0 - a + a * s
    wf = P["flash"] * m["beat"]
    out = list(frame)
    for i in ctx.idx:
        c = frame[i]
        r, g, b = c[0] * k, c[1] * k, c[2] * k
        if wf > 0 and (c[0] or c[1] or c[2]):
            r, g, b = r + (1 - r) * wf, g + (1 - g) * wf, b + (1 - b) * wf
        out[i] = (r, g, b)
    return out
