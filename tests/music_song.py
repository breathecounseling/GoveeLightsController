"""A 35 s test track for the end-to-end music tests (tests/test_music_e2e.py), made with the
standard library only (wave + math): a 30 s song, 3 s of silence, then 2 s of the next song.

120 BPM, 4/4, 15 bars of 2 s, then the gap and one bar:

    kick         on every beat, except the breakdown (20-24 s); the drop kick at 24 s is
                 the hardest, with a sub-bass boom under it
    snare        on beats 2 and 4, except the breakdown
    hi-hats      on the eighths, except the breakdown
    pad          a sustained detuned-saw chord progression C - G - Am - F (one chord a bar),
                 left out in bars 3-4 (4-8 s) so the drums play alone there
    voice        a sung "ah" (a pulse train through three formant resonators, 5.5 Hz
                 vibrato) in phrases over bars 5-8 (8-16 s) and 13-15 (24-30 s)
    breakdown    20-24 s: only the pad and a rising noise sweep (the build)
    drop         24 s: the kick, the snare, the hats and a sub-bass boom come back at once
    bass line    16-20 s: a plucked bass on the eighths (41-55 Hz, in the kick's range, half
                 of its notes between the kicks): it must not flash the kicks' lights
    gap          30-33 s: silence (one song ended), then 33-35 s the next one starts with
                 the drums and the pad at once: that is not a drop

SECTIONS describes it for the checks. make_song(path) writes a 16-bit mono WAV."""
from __future__ import annotations

import math
import random
import struct
import wave

SR = 44100
BPM = 120.0
BEAT = 60.0 / BPM
LENGTH = 35.0
BREAK = (20.0, 24.0)
GAP = (30.0, 33.0)
BASS = (16.0, 20.0)
BASS_NOTES = (41.2, 41.2, 55.0, 49.0)
DROP = 24.0
NO_PAD = (4.0, 8.0)
VOCALS = ((8.0, 16.0), (24.0, 30.0))
CHORDS = ((261.63, 329.63, 392.00), (196.00, 246.94, 293.66), (220.00, 261.63, 329.63), (174.61, 220.00, 261.63))
MELODY = (392.0, 440.0, 392.0, 329.63, 293.66, 329.63, 392.0, 349.23)   # one note a beat, round and round


def in_break(t: float) -> bool:
    return BREAK[0] <= t < BREAK[1]


def in_gap(t: float) -> bool:
    return GAP[0] <= t < GAP[1]


def kicks() -> list[float]:
    return [round(n * BEAT, 4) for n in range(int(LENGTH / BEAT)) if not in_break(n * BEAT) and not in_gap(n * BEAT)]


def snares() -> list[float]:
    return [round(n * BEAT, 4) for n in range(int(LENGTH / BEAT)) if n % 4 in (1, 3) and not in_break(n * BEAT) and not in_gap(n * BEAT)]


def hats() -> list[float]:
    return [round(n * BEAT / 2, 4) for n in range(int(LENGTH / BEAT * 2)) if not in_break(n * BEAT / 2) and not in_gap(n * BEAT / 2)]


def _add(x: list, i0: int, seg: list, amp: float):
    n = min(len(seg), len(x) - i0)
    for k in range(max(0, -i0), n):
        x[i0 + k] += amp * seg[k]


def _kick_seg(sr: int) -> list:
    out, ph = [], 0.0
    for k in range(int(0.45 * sr)):
        t = k / sr
        f = 50.0 + 70.0 * math.exp(-t / 0.03)           # the beater's click sweeps down to 50 Hz
        ph += 2 * math.pi * f / sr
        out.append(min(1.0, t / 0.002) * math.exp(-t / 0.13) * math.sin(ph))
    return out


def _noise_seg(sr: int, secs: float, tau: float, seed: int, order: int) -> list:
    r = random.Random(seed)
    out, p1, p2 = [], 0.0, 0.0
    for k in range(int(secs * sr)):
        t = k / sr
        w = r.random() * 2 - 1
        d1, d2 = w - p1, (w - p1) - p2
        p1, p2 = w, d1
        v = (w, d1, d2)[order] * (0.5 if order else 1.0)
        out.append(min(1.0, t / 0.0007) * math.exp(-t / tau) * v)
    return out


def _snare_seg(sr: int) -> list:
    nz = _noise_seg(sr, 0.25, 0.09, 3, 1)
    return [0.6 * math.exp(-(k / sr) / 0.06) * math.sin(2 * math.pi * 190 * k / sr) + 0.7 * nz[k] for k in range(len(nz))]


def _pad(x: list, sr: int):
    """The chord bed: per chord note two saws 7 cents apart, softened by a one-pole low-pass,
    a 0.3 s fade at each edge of the bars it plays in."""
    lp = 0.0
    a = math.exp(-2 * math.pi * 2500 / sr)
    phs = [0.0] * 6
    for i in range(len(x)):
        t = i / sr
        if NO_PAD[0] - 0.3 < t < NO_PAD[1]:
            g = max(0.0, min(1.0, (NO_PAD[0] - t) / 0.3, (t - NO_PAD[1] + 0.3) / 0.3))
        else:
            g = 1.0
        g *= min(1.0, t / 0.3, (LENGTH - t) / 0.3)
        if GAP[0] - 0.3 < t < GAP[1]:                     # the first song ends, the next starts
            g *= max(0.0, min(1.0, (GAP[0] - t) / 0.3, (t - GAP[1] + 0.05) / 0.05))
        chord = CHORDS[int(t / (4 * BEAT)) % 4]
        s = 0.0
        for v in range(6):
            f = chord[v >> 1] * (1.004 if v & 1 else 0.996)
            p = phs[v] + f / sr
            p -= int(p)
            phs[v] = p
            s += 2 * p - 1
        lp = (1 - a) * s + a * lp
        x[i] += 0.05 * g * lp


def _voice(x: list, sr: int):
    """A sung "ah": a glottal pulse train (a decaying saw) on the melody with 5.5 Hz vibrato
    (+-35 cents), through formant resonators at 700, 1220 and 2600 Hz."""
    res = []
    for fc, bw, g in ((700, 110, 1.0), (1220, 120, 0.55), (2600, 170, 0.35)):
        r = math.exp(-math.pi * bw / sr)
        res.append([2 * r * math.cos(2 * math.pi * fc / sr), -r * r, g * (1 - r), 0.0, 0.0])
    for t0, t1 in VOCALS:
        ph = 0.0
        for i in range(int(t0 * sr), min(len(x), int(t1 * sr))):
            t = i / sr
            f0 = MELODY[int((t - t0) / BEAT) % len(MELODY)] / 2 * 2 ** (35 / 1200 * math.sin(2 * math.pi * 5.5 * t))
            ph += f0 / sr
            if ph >= 1.0:
                ph -= 1.0
            src = (1.0 - 2 * ph) ** 3                       # a pulse rich in harmonics
            y = 0.0
            for q in res:
                v = q[2] * src + q[0] * q[3] + q[1] * q[4]
                q[4], q[3] = q[3], v
                y += v
            # each note sung: a soft onset per beat, phrase fades at both ends
            nb = ((t - t0) % BEAT) / BEAT
            fade = min(1.0, (t - t0) / 0.08, (t1 - t) / 0.08) * (0.75 + 0.25 * min(1.0, nb * 8))
            x[i] += 0.55 * fade * y


def _bass(x: list, sr: int):
    """The plucked bass: a sine with some saw on the eighths, each note dying away (0.25 s)."""
    p = BEAT / 2
    for n in range(int((BASS[1] - BASS[0]) / p)):
        f, i0, ph = BASS_NOTES[n % 4], int((BASS[0] + n * p) * sr), 0.0
        for i in range(int(p * sr * 0.95)):
            t = i / sr
            ph += f / sr
            ph -= int(ph)
            x[i0 + i] += 0.3 * min(1.0, t / 0.004) * math.exp(-t / 0.25) * (0.7 * math.sin(2 * math.pi * f * t) + 0.3 * (2 * ph - 1))


def _build_and_drop(x: list, sr: int):
    """The breakdown's rising noise sweep (22-24 s), then the sub-bass boom of the drop."""
    r = random.Random(11)
    lp = 0.0
    for i in range(int(22.0 * sr), int(DROP * sr)):
        t = i / sr
        k = (t - 22.0) / 2.0
        a = math.exp(-2 * math.pi * (300 + 6000 * k * k) / sr)
        lp = (1 - a) * (r.random() * 2 - 1) + a * lp
        x[i] += 0.12 * k * lp
    for i in range(int(DROP * sr), int((DROP + 1.6) * sr)):
        t = i / sr - DROP
        x[i] += 0.45 * min(1.0, t / 0.004) * math.exp(-t / 0.6) * math.sin(2 * math.pi * 43.65 * t)


def make_song(path, sr: int = SR) -> str:
    x = [0.0] * int(LENGTH * sr)
    _pad(x, sr)
    _voice(x, sr)
    _build_and_drop(x, sr)
    _bass(x, sr)
    k, s, hs = _kick_seg(sr), _snare_seg(sr), _noise_seg(sr, 0.07, 0.022, 7, 2)
    for t in kicks():
        _add(x, int(t * sr), k, 0.9 if abs(t - DROP) < 1e-6 else 0.65)
    for t in snares():
        _add(x, int(t * sr), s, 0.32)
    for n, t in enumerate(hats()):
        _add(x, int(t * sr), hs, 0.16 if n % 2 == 0 else 0.11)
    peak = max(1e-9, max(abs(v) for v in x))
    g = 0.89 / peak
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(struct.pack(f"<{len(x)}h", *(int(max(-1.0, min(1.0, v * g)) * 32767) for v in x)))
    return str(path)


if __name__ == "__main__":
    import sys
    make_song(sys.argv[1] if len(sys.argv) > 1 else "test-song.wav")
