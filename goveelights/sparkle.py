"""Glint engine shared by the sparkle generators and FX.

A glint is a short flash on one bulb: a fast attack (eased in) and an
exponential decay. Every bulb has several independent "voices" whose timing
is hashed from the bulb index, so the pattern never repeats visibly and any
frame can be computed for any time (pure function: no state needed).
"""
from __future__ import annotations

import math
import threading

from .color import hash01, noise2

_memo = threading.local()     # per-thread: the engine and thumbnail renders don't share


def envelope(age: float, attack: float, decay: float) -> float:
    if age < 0:
        return 0.0
    if age < attack:
        x = age / attack
        return x * x
    return math.exp(-(age - attack) / decay)


_PHASE: dict = {}                                   # (bulb, voice, seed) -> phase hash (pure, memoised)


def glint(i: int, t: float, rate: float, attack: float, decay: float, seed: int = 0,
          voices: int = 2) -> tuple[float, int]:
    """Brightest glint on bulb i at time t -> (intensity 0..1, event id).
    rate = average glints per bulb per second."""
    if rate <= 0:
        return 0.0, 0
    L = max(attack + decay * 3.0, 0.05)              # slot long enough to hold a whole glint
    p = min(1.0, rate * L / voices)
    best, key = 0.0, 0
    for v in range(voices):
        pk = (i, v, seed)
        ph = _PHASE.get(pk)
        if ph is None:                               # each bulb's voice phase never changes
            if len(_PHASE) > 50000:
                _PHASE.clear()
            ph = _PHASE[pk] = hash01(i, v, seed, 91)
        ph *= L
        k = math.floor((t + ph) / L)
        for kk in (k, k - 1):
            if hash01(i, kk, v, seed) < p:
                start = kk * L - ph + hash01(i, kk, v, seed, 5) * L * 0.5
                e = envelope(t - start, attack, decay)
                if e > best:
                    best, key = e, kk * 7 + v
    return best, key


def glint_frame(i: int, t: float, rate: float, attack: float, decay: float, seed: int) -> tuple[float, int]:
    """glint() memoised for the current frame, so neighbours reuse each other's work."""
    key = (t, rate, attack, decay, seed)
    if getattr(_memo, "key", None) != key:
        _memo.key, _memo.vals = key, {}
    v = _memo.vals.get(i)
    if v is None:
        v = _memo.vals[i] = glint(i, t, rate, attack, decay, seed)
    return v


def glint_bloom(p, t: float, rate: float, attack: float, decay: float, seed: int,
                bloom: float) -> tuple[float, int]:
    """Glint on a bulb including light spilling from its neighbours in the same run."""
    g, key = glint_frame(p.i, t, rate, attack, decay, seed)
    if bloom > 0:
        if p.ri > 0:
            g = max(g, glint_frame(p.seq[p.ri - 1], t, rate, attack, decay, seed)[0] * bloom)
        if p.ri < p.rn - 1:
            g = max(g, glint_frame(p.seq[p.ri + 1], t, rate, attack, decay, seed)[0] * bloom)
    return g, key


STAR_SHARE = 0.07          # share of glints that blaze white (the "occasional highlight")
STAR_DECAY = 1.8           # a highlight lingers this much longer than an ordinary glint


_phase: dict = {}
_events: dict = {}


def _roll(i: int, kk: int, v: int, seed: int, p: float):
    """A slot's dice: (when in the slot, how bright) if it glints there, else False."""
    if hash01(i, kk, v, seed) < p:
        return hash01(i, kk, v, seed, 5), hash01(i, kk, v, seed, 61)
    return False


def glint_star(i: int, t: float, rate: float, attack: float, decay: float, seed: int = 0,
               voices: int = 2, star: float = STAR_SHARE) -> tuple[float, int, bool]:
    """Like glint(), but glints differ the way real glitter does: most flash at 55-100 %
    of full, and about one in fourteen (star) is a highlight that hits full, goes white
    and lingers STAR_DECAY times longer. -> (intensity 0..1, event id, highlight?)."""
    if rate <= 0:
        return 0.0, 0, False
    L = max(attack + decay * STAR_DECAY * 3.0, 0.05)
    p = min(1.0, rate * L / voices)
    best, key, hot = 0.0, 0, False
    for v in range(voices):
        pk = (i, v, seed)
        h0 = _phase.get(pk)
        if h0 is None:
            if len(_phase) > 50000:
                _phase.clear()
            h0 = _phase[pk] = hash01(i, v, seed, 91)
        ph = h0 * L
        k = math.floor((t + ph) / L)
        # a slot's dice are rolled once and kept while it plays; only the current and the
        # previous slot of each (bulb, voice) are kept, so the store stays one entry a voice
        st = _events.get(pk)
        if st is not None and st[0] == k and st[1] == p:
            pair = st[2]
        else:
            if st is not None and st[0] == k - 1 and st[1] == p:
                pair = (_roll(i, k, v, seed, p), st[2][0])
            else:
                pair = (_roll(i, k, v, seed, p), _roll(i, k - 1, v, seed, p))
            if st is None and len(_events) > 50000:
                _events.clear()
            _events[pk] = (k, p, pair)
        for kk, ev in ((k, pair[0]), (k - 1, pair[1])):
            if ev:
                age = t - (kk * L - ph + ev[0] * L * 0.5)
                if age < 0:
                    continue
                h = ev[1]
                if h < star:
                    e = envelope(age, attack, decay * STAR_DECAY)
                    s = True
                else:
                    e = envelope(age, attack, decay) * (0.55 + 0.45 * (h - star) / (1 - star))
                    s = False
                if e > best:
                    best, key, hot = e, kk * 7 + v, s
    return best, key, hot


def glint_star_frame(i: int, t: float, rate: float, attack: float, decay: float, seed: int):
    """glint_star() memoised for the current frame (neighbours reuse each other's work)."""
    key = ("s", t, rate, attack, decay, seed)
    if getattr(_memo, "skey", None) != key:
        _memo.skey, _memo.svals = key, {}
    v = _memo.svals.get(i)
    if v is None:
        v = _memo.svals[i] = glint_star(i, t, rate, attack, decay, seed)
    return v


def glint_star_bloom(p, t: float, rate: float, attack: float, decay: float, seed: int,
                     bloom: float, keep: float = 1.0) -> tuple[float, bool]:
    """glint_star() on a bulb, with light spilling from its neighbours in the same run: one
    bulb either side at `bloom`, and a highlight's glow two bulbs out. keep (0..1) thins the
    glints out (each glint stays or goes as a whole, so a swell never cuts one short).
    -> (intensity, hot): hot when the brightest light on this bulb is a highlight."""
    g, key, hot = glint_star_frame(p.i, t, rate, attack, decay, seed)
    if keep < 1.0 and g > 0.0 and hash01(key, p.i, seed, 63) >= keep:
        g, hot = 0.0, False
    seq, ri, rn = p.seq, p.ri, p.rn
    for d in (-2, -1, 1, 2):
        q = ri + d
        if q < 0 or q >= rn:
            continue
        j = seq[q]
        ng, nk, nh = glint_star_frame(j, t, rate, attack, decay, seed)
        if ng <= 0.0 or (abs(d) == 2 and not nh):
            continue
        k = (max(bloom, 0.5) if abs(d) == 1 else 0.22) if nh else bloom
        if ng * k > g and (keep >= 1.0 or hash01(nk, j, seed, 63) < keep):
            g, hot = ng * k, nh
    return g, hot


SWELL_MAX = 1.6


def swell(x: float, t: float, seed: int = 0) -> float:
    """Slow travelling swells of sparkle across the house, 0.4..1.6 around 1: patches
    about 30 bulbs wide drift across in about a minute, and the whole house breathes over a
    few minutes (the macro-variation that keeps a long show alive). x in bulb spacings."""
    o = (seed % 97) * 0.731
    a = math.sin(x / 9.0 - t / 9.0 + o) * 0.6 + math.sin(x / 23.0 + t / 31.0 + 2.1 * o) * 0.4
    b = math.sin(t / 41.0 + o) * 0.6 + math.sin(t / 113.0 + 1.7 * o) * 0.4
    return 1.0 + 0.4 * a + 0.2 * b


def wobble(i: int, t: float, rate: float, seed: int = 0) -> float:
    """Smooth per-bulb random brightness 0..1 (each bulb at its own pace)."""
    r = rate * (0.6 + 0.8 * hash01(i, seed, 33))
    return noise2(t * r, i * 1.618 + seed, seed + 3)
