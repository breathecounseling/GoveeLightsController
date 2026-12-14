"""Music from the phone's microphone ("Listen" on the Play tab).

The phone does the listening (Web Audio: onsets, tempo, loudness) and POSTs small
updates to /api/beat. This module keeps the latest one and turns it into what effects
see as ``ctx.audio`` each frame:

    {"level": 0..1, "bass": 0..1,      smoothed loudness and low-band energy
     "beat_age": s,                    seconds since the last beat (grid or onset)
     "phase": 0..1 | None,             where we are inside the current beat
     "bpm": float | None, "presence": 0..1}

An update counts fully for HOLD seconds, then fades out over FADE seconds and is gone,
so nothing sticks if the phone locks or the page is closed. Presence is also scaled by
the phone's own confidence that music is playing, so a quiet room between songs falls
back to the master tempo even while the phone keeps posting.

The beat grid is phase-locked to the phone's updates (a small gain per update), so the
jitter of the phone's phase estimate and of the round trip doesn't reach the lights, and
it runs ``offset`` seconds ahead of the music to make up for the delays nobody measures
(microphone input, a frame of rendering, UDP and the Govee controller).

Effects that should also look good without music use ``pulse()``: it crossfades from
the music's beats to the master tempo as the music fades away.

Newer phones and the PC send more of the music (all optional, so older phones keep
working): the loudness in eight frequency bands, kick / snare / hi-hat hits, how much
singing, sustained (strings, pads, keys) and drum sound there is, the pitch classes
(chroma) and the key, the brightness, a slow loudness for song sections, and drops.
snapshot() then also gives

    "bands": 8 floats (sub, bass, low-mid, mid, high-mid, presence, brilliance, air),
    "kick_age", "snare_age", "hat_age": s since that hit (NO_BEAT: none), rendered ahead,
    "kick", "snare", "hat": the last hit's strength,
    "vocal", "harmonic", "percussive", "bright", "energy": 0..1,
    "chroma": 12 floats (C..B), "key": 0..11 | None,
    "section_age", "drop_age": s since the last new section / drop,
    "drop_next": s until the next drop when it is known (a song map), else NO_BEAT,
    "source": "mic" | "pc" | "song"

(from a phone that sends only level and bass, the bands and the kick are worked out from
those two, and vocal and harmonic are 0: it can't tell singing or strings; basic() is True).

Song mode (the way light shows are made for concerts): the browser analyses a whole
audio file ahead of time into a *song map* (SongStore: user_songs/<id>.json), plays it,
and tells us where it is in the song (song_play). We then run the song's clock ourselves
and read every feature straight out of the map at the position the lights show, so the
lights are exactly on time with no microphone in the way. A playing song wins over the
listening phones and hands back to them 2 s after its last update.

The lights run ahead of the sound by an offset per kind of source ("Lights early /
late"): offsets["mic"] (also ``offset``, the older single setting), ["pc"], ["song"].

The radio station (station.py) plays the songs on the PC itself and feeds the true
position of its sound output here (station_feed), many times a second: the lights read
the song map at that position plus offsets["station"], with source "station". A station
song wins over a song playing in a browser and over the listening phones.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
from bisect import bisect_right
from pathlib import Path

HOLD = 2.0
FADE = 1.0
NO_BEAT = 99.0                       # beat_age when there has never been a beat
OFFSET_MS = 70.0                     # default output latency: render this far ahead of the music
GAIN = 0.2                           # how much of each update's phase error the beat grid takes
MAX_STEP = 0.25                      # ...after clamping the error to this fraction of a beat
RELOCK_GAP = 1.0                     # s without updates after which a new phase is taken outright
RELOCK_BPM = 0.04                    # and after a tempo change bigger than this (fraction)
MAX_RATE = 30.0                      # updates a second taken from one phone (the rest are dropped)

PRETEND_S = 600.0                    # Create's "Pretend music" stops by itself after 10 minutes
KINDS = ("mic", "pc", "song")        # where the music comes from (each has its own offset)
BANDS = ("sub", "bass", "lowmid", "mid", "highmid", "presence", "brilliance", "air")
BAND_HZ = ((20, 60), (60, 150), (150, 400), (400, 1000), (1000, 2500), (2500, 5000), (5000, 10000),
           (10000, 16000))
HITS = ("kick", "snare", "hat")
LEVELS = ("vocal", "harmonic", "percussive", "bright", "energy")
OFFSET_MIN_MS, OFFSET_MAX_MS = -400.0, 400.0     # "Lights early / late" range (a Bluetooth speaker lags ~250 ms)
ZERO12 = (0.0,) * 12


def _num(v, what: str, lo: float, hi: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what} must be a number")
    if not lo <= v <= hi:
        raise ValueError(f"{what} must be between {lo:g} and {hi:g}")
    return float(v)


def _wrap(x: float) -> float:
    """x folded into -0.5..0.5 (a phase difference in beats)."""
    return (x + 0.5) % 1.0 - 0.5


def _floats(v, what: str, n: int) -> tuple:
    """Exactly n numbers, each clamped to 0..1 (a list from the phone)."""
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise ValueError(f"{what} must be a list of {n} numbers")
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ValueError(f"{what} must be a list of {n} numbers")
        out.append(min(1.0, max(0.0, float(x))))
    return tuple(out)


def _key(v):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 11:
        raise ValueError("key must be a whole number from 0 (C) to 11 (B), or null")
    return v


def _extras(d: dict) -> dict:
    """The optional fields of a newer phone's update, checked (ValueError on anything
    malformed). Levels are clamped to 0..1; only the fields sent are returned."""
    x: dict = {}
    if "source" in d:
        if d["source"] not in KINDS:
            raise ValueError("source must be mic, pc or song")
        x["source"] = d["source"]
    if "bands" in d:
        x["bands"] = _floats(d["bands"], "bands", len(BANDS))
    for h in HITS:
        if h in d:
            x[h] = min(1.0, max(0.0, _num(d[h], h, -1e9, 1e9)))
            x[h + "_ago"] = _num(d.get(h + "_ago", 0), h + "_ago", 0.0, 3000.0) / 1000.0
    for k in LEVELS:
        if k in d:
            x[k] = min(1.0, max(0.0, _num(d[k], k, -1e9, 1e9)))
    if "chroma" in d:
        x["chroma"] = _floats(d["chroma"], "chroma", 12)
    if "key" in d:
        x["key"] = _key(d["key"])
    if "section" in d:
        v = d["section"]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10 ** 9:
            raise ValueError("section must be a whole number")
        x["section"] = v
    if "drop" in d:
        if not isinstance(d["drop"], bool):
            raise ValueError("drop must be true or false")
        x["drop"] = d["drop"]
    return x


class _Source:
    """One listening phone."""

    def __init__(self):
        self.last: float | None = None        # when its last update arrived
        self.level = self.bass = 0.0
        self.music = 1.0                      # the phone's confidence that music is playing
        self.bpm: float | None = None
        self.anchor: float | None = None      # a time on the (smoothed) beat grid: a beat starts there
        self.onset: float | None = None       # the last detected onset
        self.kind = "mic"
        # the newer fields: None until the phone sends them (then derived from level / bass)
        self.bands: tuple | None = None
        self.hits: dict = {}                  # "kick" -> (time of the hit, strength)
        self.recent: dict = {}                # "kick" / "snare" -> the last few hit times (for the flywheel)
        self.lv: dict = {}                    # "vocal", "harmonic", ... -> 0..1
        self.chroma: tuple | None = None
        self.key: int | None = None
        self.section: int | None = None
        self.section_t: float | None = None
        self.drop_t: float | None = None
        self.quiet_t: float | None = None     # the last update saying music wasn't sure (music < 0.5)


DROP_QUIET_MUSIC = 0.5                 # a drop within DROP_QUIET_S of the phone being unsure that music
DROP_QUIET_S = 2.0                     # played (music < DROP_QUIET_MUSIC) is the next song starting

FLYWHEEL = ("kick", "snare")           # hits that keep to the beat grid (see _flywheel)
FLY_TOL = 0.07                         # s: a hit this close to a grid beat was on it
FLY_KEEP = 24
BAR = 4                                # beats in a bar


def _flywheel(recent: list | None, beat: float, per: float) -> float | None:
    """The beat `beat` (a time on the locked beat grid) when the drum is due on it, from
    the drum's pattern: it was heard on each of the last four beats (a kick on every beat),
    or on this beat of the last two bars (a kick on 1 and 3, a snare on 2 and 4, a kick on 1
    and 2...) while the rest of the last bar kept to the bar before (so a drum that stops
    or changes its pattern isn't "due" for a bar more). A heard hit only reaches us about a
    tenth of a second after it sounds (the analysis, the update rate and the network), so
    the lights would flash late; the grid, rendered ahead like the beat itself, puts the
    flash on the beat. A drum that stops is only "due" once more."""
    if not recent:
        return None

    def heard(t):
        return any(abs(k - t) <= FLY_TOL for k in recent)
    if all(heard(beat - k * per) for k in range(1, BAR + 1)):
        return beat
    if not (heard(beat - BAR * per) and heard(beat - 2 * BAR * per)):
        return None
    for k in range(1, BAR):
        p = beat - k * per
        if heard(p - BAR * per) and not heard(p):
            return None                         # the pattern broke off in the last bar
    return beat


def _derived_bands(level: float, bass: float) -> tuple:
    """Eight bands from an older phone's loudness and bass (a plausible spread)."""
    return (bass * 0.9, bass, 0.5 * (bass + level) * 0.85, level * 0.8, level * 0.7, level * 0.6,
            level * 0.5, level * 0.4)


def _age(now: float, t: float | None) -> float:
    return NO_BEAT if t is None else min(NO_BEAT, max(0.0, now - t))


# ------------------------------------------------------------ song maps
SONG_FPS = 50
SONG_MAX_BYTES = 8_000_000           # one song map, as kept (about the size the browser sent: whole
                                     # numbers stay ints): 17-20 minutes at 50 frames a second, the
                                     # page checks its JSON against the same number before sending
SONG_MAX_S = 3600.0
SONG_MAX_COUNT = 300                 # songs kept in user_songs/
SONG_PAUSE_HOLD = 60.0               # s a paused song holds the house still before the look plays again
SONG_HOLD = 2.0                      # s after the browser's last word that a song stops driving the lights
SONG_JUMP = 0.25                     # a position error bigger than this is a seek: jump to it
SONG_SLEW = 0.1                      # smaller errors are taken up by running up to 10 % fast or slow
                                     # (a 40 ms start-up lag of the audio in 0.4 s: not seen, nor a jump)
SONG_SETTLE = 1.0                    # s after a start or a seek while errors over SONG_SETTLE_ERR are
SONG_SETTLE_ERR = 0.015              # taken at once: the player's clock is unsure while it starts up
STATION_HOLD = 2.0                   # s after the station's last word that its song stops driving
STATION_RUN = 0.5                    # s the station's position is run on between its words, at most
FRAME_KEYS = ("bands", "vocal", "harmonic", "percussive", "bright", "energy", "chroma")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _times(v, what: str, top: float, cap: int) -> list:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > cap:
        raise ValueError(f"{what} must be a list of at most {cap} times")
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not -1.0 <= x <= top:
            raise ValueError(f"{what} must hold times in seconds within the song")
        out.append(round(float(x), 4))
    out.sort()
    return out


def _lvl(x: float):
    """A 0..1 level as kept in a song map: 4 decimals, whole numbers as ints (0, not 0.0:
    the map stays the size the browser sent)."""
    r = round(min(1.0, max(0.0, float(x))), 4)
    return int(r) if r.is_integer() else r


def _col(v, what: str, n: int, width: int | None) -> list:
    """One column of the song's frames: n numbers (width None) or n rows of `width`."""
    if not isinstance(v, list) or len(v) != n:
        raise ValueError(f"frames.{what} must have one entry per frame ({n})")
    out = []
    if width is None:
        for x in v:
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
                raise ValueError(f"frames.{what} must hold numbers")
            out.append(_lvl(x))
        return out
    for row in v:
        if not isinstance(row, list) or len(row) != width:
            raise ValueError(f"frames.{what} must hold lists of {width} numbers")
        r = []
        for x in row:
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
                raise ValueError(f"frames.{what} must hold numbers")
            r.append(_lvl(x))
        out.append(r)
    return out


def check_song(d) -> dict:
    """A song map from the browser, checked and tidied (ValueError with a plain message):
    {name, duration, fps, frames: {bands: [[8]...], vocal: [...], harmonic, percussive,
    bright, energy, chroma: [[12]...]}, beats, downbeats, bpm, hits: {kick, snare, hat:
    [[t, strength]...]}, sections: [{start, energy}], drops, key}. Every frame column must
    have duration x fps entries (within 1 %)."""
    if not isinstance(d, dict):
        raise ValueError("the song map must be an object")
    name = d.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("the song needs a name")
    name = " ".join(name.split())[:80]
    dur = _num(d.get("duration"), "duration", 1.0, SONG_MAX_S)
    fps = d.get("fps", SONG_FPS)
    if isinstance(fps, bool) or not isinstance(fps, int) or not 10 <= fps <= 100:
        raise ValueError("fps must be a whole number from 10 to 100")
    fr = d.get("frames")
    if not isinstance(fr, dict):
        raise ValueError("the song map has no frames")
    n = len(fr.get("energy") or [])
    want = dur * fps
    if not n or abs(n - want) > max(2.0, 0.01 * want):
        raise ValueError(f"the song's frames don't match its length ({n} frames for {dur:.1f} s at {fps} a second)")
    frames = {}
    for k in FRAME_KEYS:
        frames[k] = _col(fr.get(k), k, n, 8 if k == "bands" else 12 if k == "chroma" else None)
    top = dur + 1.0
    beats = _times(d.get("beats"), "beats", top, int(dur * 6) + 16)
    downbeats = _times(d.get("downbeats"), "downbeats", top, int(dur * 6) + 16)
    bpm = d.get("bpm")
    bpm = None if bpm is None else round(_num(bpm, "bpm", 30.0, 300.0), 2)
    hits = {}
    hv = d.get("hits") or {}
    if not isinstance(hv, dict):
        raise ValueError("hits must be {kick, snare, hat}")
    for h in HITS:
        lst = hv.get(h) or []
        if not isinstance(lst, list) or len(lst) > int(dur * 25) + 16:
            raise ValueError(f"hits.{h} must be a list of [time, strength]")
        out = []
        for e in lst:
            if not isinstance(e, (list, tuple)) or len(e) != 2:
                raise ValueError(f"hits.{h} must be a list of [time, strength]")
            t, st = (_num(e[0], f"hits.{h} time", -1.0, top), _num(e[1], f"hits.{h} strength", -1e9, 1e9))
            out.append([round(t, 4), round(min(1.0, max(0.0, st)), 3)])
        out.sort()
        hits[h] = out
    secs = d.get("sections") or []
    if not isinstance(secs, list) or len(secs) > 500:
        raise ValueError("sections must be a list of {start, energy}")
    sections = []
    for sc in secs:
        if not isinstance(sc, dict):
            raise ValueError("sections must be a list of {start, energy}")
        sections.append({"start": round(_num(sc.get("start"), "section start", -1.0, top), 3),
                         "energy": round(min(1.0, max(0.0, _num(sc.get("energy", 0.5), "section energy", -1e9, 1e9))), 3)})
    sections.sort(key=lambda x: x["start"])
    drops = _times(d.get("drops"), "drops", top, 200)
    return {"name": name, "duration": round(dur, 3), "fps": fps, "frames": frames, "beats": beats,
            "downbeats": downbeats, "bpm": bpm, "hits": hits, "sections": sections, "drops": drops,
            "key": _key(d.get("key"))}


class SongMap:
    """A checked song map, ready for lookups at any position (O(1) a frame: the frame is
    int(pos x fps); each event list has, per frame, the index of the first event after
    that frame's start, so the last event before a position is a step or two away)."""

    def __init__(self, d: dict, sid: str = ""):
        self.id, self.name, self.duration, self.fps = sid, d["name"], d["duration"], d["fps"]
        fr = d["frames"]
        self.n = len(fr["energy"])
        self.bands = [tuple(r) for r in fr["bands"]]
        self.chroma = [tuple(r) for r in fr["chroma"]]
        self.lv = {k: fr[k] for k in LEVELS}
        self.bpm, self.key = d.get("bpm"), d.get("key")
        self.beats, self.downbeats, self.drops = d["beats"], d["downbeats"], d["drops"]
        self.hit_t = {h: [e[0] for e in d["hits"][h]] for h in HITS}
        self.hit_s = {h: [e[1] for e in d["hits"][h]] for h in HITS}
        self.section_t = [s["start"] for s in d["sections"]]
        self._idx = {}
        for name, ts in (("beats", self.beats), ("drops", self.drops), ("sections", self.section_t),
                         *((h, self.hit_t[h]) for h in HITS)):
            self._idx[name] = [bisect_right(ts, f / self.fps) for f in range(self.n + 2)]

    def last(self, name: str, ts: list, pos: float) -> int:
        """Index of the last event at or before pos (-1: none yet)."""
        if not ts:
            return -1
        f = int(pos * self.fps) if pos > 0 else 0
        idx = self._idx[name]
        k = idx[f] if f < len(idx) else len(ts)
        while k < len(ts) and ts[k] <= pos:
            k += 1
        while k > 0 and ts[k - 1] > pos:
            k -= 1
        return k - 1

    def frame(self, pos: float) -> tuple[int, int, float]:
        x = max(0.0, min(self.n - 1.0, pos * self.fps))
        i = int(x)
        return i, min(self.n - 1, i + 1), x - i

    def features(self, pos: float) -> dict:
        """Everything snapshot() gives, at song position pos (s), presence 1."""
        i, j, f = self.frame(pos)
        g = 1.0 - f
        ba, bb = self.bands[i], self.bands[j]
        bands = tuple(ba[k] * g + bb[k] * f for k in range(8))
        out = {"bands": bands, "chroma": self.chroma[i if f < 0.5 else j], "key": self.key, "source": "song"}
        for k, col in self.lv.items():
            out[k] = col[i] * g + col[j] * f
        out["level"] = min(1.0, 0.5 * max(bands) + 0.5 * sum(bands) / 8.0 + 0.25 * out["percussive"])
        out["bass"] = max(bands[0], bands[1])
        for h in HITS:
            k = self.last(h, self.hit_t[h], pos)
            out[h + "_age"] = NO_BEAT if k < 0 else min(NO_BEAT, pos - self.hit_t[h][k])
            out[h] = 0.0 if k < 0 else self.hit_s[h][k]
        k = self.last("beats", self.beats, pos)
        bpm = self.bpm
        if k >= 0:
            b0 = self.beats[k]
            per = (self.beats[k + 1] - b0) if k + 1 < len(self.beats) else (60.0 / bpm if bpm else 0.5)
            if k + 1 < len(self.beats) and per > 0.15:
                bpm = 60.0 / per
            per = max(0.15, per)
            out["beat_age"] = pos - b0
            out["phase"] = min(0.999999, (pos - b0) / per)
        else:
            out["beat_age"], out["phase"] = NO_BEAT, None
        out["bpm"] = bpm
        k = self.last("sections", self.section_t, pos)
        out["section_age"] = NO_BEAT if k < 0 else min(NO_BEAT, pos - self.section_t[k])
        k = self.last("drops", self.drops, pos)
        out["drop_age"] = NO_BEAT if k < 0 else min(NO_BEAT, pos - self.drops[k])
        out["drop_next"] = (self.drops[k + 1] - pos) if k + 1 < len(self.drops) else NO_BEAT
        out["presence"] = 1.0
        return out


# what effects see while a song is paused: music is "there" (presence 1) but silent, so the
# looks hold a quiet glow instead of dancing to the made-up song on the tempo
HUSH = {"level": 0.0, "bass": 0.0, "beat_age": NO_BEAT, "phase": None, "bpm": None, "presence": 1.0,
        "bands": (0.0,) * 8, "kick_age": NO_BEAT, "kick": 0.0, "snare_age": NO_BEAT, "snare": 0.0,
        "hat_age": NO_BEAT, "hat": 0.0, "vocal": 0.0, "harmonic": 0.0, "percussive": 0.0, "bright": 0.0,
        "energy": 0.0, "chroma": ZERO12, "key": None, "section_age": NO_BEAT, "drop_age": NO_BEAT,
        "drop_next": NO_BEAT, "source": "song"}


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s[:40].strip("-") or "song")


class SongStore:
    """Song maps in a folder of their own (user_songs/, never in git): one JSON file each,
    written atomically. The list keeps each file's name, length and tempo in memory (the
    files can be a few MB); the last couple of maps played stay loaded."""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.lock = threading.Lock()
        self._meta: dict = {}                 # id -> ((mtime_ns, size), {id, name, duration, bpm})
        self._maps: dict = {}                 # id -> ((mtime_ns, size), SongMap), most recent last

    def _path(self, sid: str) -> Path:
        if not isinstance(sid, str) or not _ID_RE.match(sid):
            raise ValueError("unknown song")
        return self.dir / f"{sid}.json"

    def save(self, d) -> dict:
        """Check and keep a song map; returns {id, name, duration, bpm}. The id is the
        name's slug and a short hash of the map, so the same song saved twice is one file."""
        song = check_song(d)
        body = json.dumps(song, separators=(",", ":")).encode()
        if len(body) > SONG_MAX_BYTES:
            raise ValueError("that song map is too big (over 8 MB): try a shorter song")
        sid = f"{_slug(song['name'])}-{hashlib.sha1(body).hexdigest()[:6]}"
        with self.lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            p = self.dir / f"{sid}.json"
            if not p.exists() and sum(1 for _ in self.dir.glob("*.json")) >= SONG_MAX_COUNT:
                raise ValueError(f"there are already {SONG_MAX_COUNT} songs: delete some you don't use first")
            fd, tmp = tempfile.mkstemp(prefix=".song-", suffix=".tmp", dir=self.dir)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(body)
                os.replace(tmp, p)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        return {"id": sid, "name": song["name"], "duration": song["duration"], "bpm": song["bpm"]}

    def list(self) -> list:
        out = []
        with self.lock:
            if not self.dir.is_dir():
                return []
            seen = set()
            for p in sorted(self.dir.glob("*.json")):
                sid = p.stem
                if not _ID_RE.match(sid):
                    continue
                seen.add(sid)
                st = p.stat()
                stamp = (st.st_mtime_ns, st.st_size)
                hit = self._meta.get(sid)
                if hit is None or hit[0] != stamp:
                    try:
                        d = json.loads(p.read_text(encoding="utf-8"))
                        hit = (stamp, {"id": sid, "name": str(d.get("name", sid))[:80],
                                       "duration": float(d.get("duration", 0)), "bpm": d.get("bpm")})
                    except (OSError, ValueError, TypeError):
                        continue                  # a half-written or damaged file is skipped
                    self._meta[sid] = hit
                out.append({**hit[1], "audio": (self.dir / f"{sid}.wav").is_file()})
            for k in list(self._meta):
                if k not in seen:
                    del self._meta[k]
        out.sort(key=lambda m: m["name"].lower())
        return out

    def audio_path(self, sid: str) -> Path:
        """Where a song's own sound (a 16-bit WAV, for the radio station) is kept."""
        return self._path(sid).with_suffix(".wav")

    def exists(self, sid: str) -> bool:
        try:
            return self._path(sid).is_file()
        except ValueError:
            return False

    def name(self, sid: str) -> str:
        """A song's name (its id when the list doesn't know it)."""
        for m in self.list():
            if m["id"] == sid:
                return m["name"]
        return sid

    def get(self, sid: str) -> SongMap:
        p = self._path(sid)
        with self.lock:
            try:
                st = p.stat()
            except OSError:
                raise ValueError("that song isn't saved here any more") from None
            stamp = (st.st_mtime_ns, st.st_size)
            hit = self._maps.pop(sid, None)
            if hit is None or hit[0] != stamp:
                try:
                    hit = (stamp, SongMap(check_song(json.loads(p.read_text(encoding="utf-8"))), sid))
                except (OSError, ValueError, TypeError):
                    raise ValueError("that song's map is damaged: analyse the song again") from None
            self._maps[sid] = hit
            while len(self._maps) > 2:
                self._maps.pop(next(iter(self._maps)))
            return hit[1]

    def delete(self, sid: str) -> bool:
        p = self._path(sid)
        with self.lock:
            self._maps.pop(sid, None)
            self._meta.pop(sid, None)
            try:
                p.unlink()
            except FileNotFoundError:
                return False
            try:
                p.with_suffix(".wav").unlink()    # its sound goes with it (the song is gone)
            except OSError:
                pass                              # none, or still open (Windows): a stray file, harmless
        return True


class _SongClock:
    """Where the song is: the browser's position, run on our own clock between its updates."""

    def __init__(self, song: SongMap):
        self.song = song
        self.playing = False
        self.rate = 1.0
        self.ref_pos = 0.0                    # song position at ref_t ...
        self.ref_t = 0.0
        self.pending = 0.0                    # ... plus an error still being slewed away
        self.last = 0.0                       # when the browser last said where it is
        self.since = 0.0                      # when it last started or jumped (a seek)
        self.paused_t = None                  # when it was paused (None while it plays)

    def pos(self, now: float) -> float:
        if not self.playing:
            return self.ref_pos
        dt = max(0.0, now - self.ref_t)
        p = self.ref_pos + dt * self.rate
        if self.pending:
            step = min(abs(self.pending), SONG_SLEW * dt * abs(self.rate))
            p += step if self.pending > 0 else -step
        return p


class _StationClock:
    """Where the radio station's song is: the true position of the PC's sound output at
    the moment the station said so (station_feed), run on from there between its words."""

    def __init__(self, song: SongMap):
        self.song = song
        self.pos = 0.0
        self.t = 0.0
        self.playing = False
        self.paused_t: float | None = None

    def at(self, now: float) -> float:
        if not self.playing:
            return self.pos
        return self.pos + min(STATION_RUN, max(0.0, now - self.t))


class AudioState:
    """The music from the listening phones (thread-safe).

    Each phone (``client``) is kept apart. Effects follow one of them, the *active* one,
    until it stops or goes quiet for HOLD + FADE seconds; then the most recent other one
    takes over. So two phones listening at once don't fight over the beat, and one
    phone's stop doesn't cut the other off. A song playing in the browser (song_play)
    wins over all of them while it plays, and the radio station's song (station_feed)
    wins over everything while it is on."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.offsets = {k: OFFSET_MS / 1000.0 for k in KINDS}   # s the lights run ahead, per kind of source
        self.offsets["station"] = OFFSET_MS / 1000.0             # (the station's own setting adds to this)
        self.sources: dict[str, _Source] = {}
        self.active: str | None = None
        self.updates = 0
        self.song: _SongClock | None = None
        self.station: _StationClock | None = None
        self.pretend_at: float | None = None      # Create -> "Pretend music": when it started
        self.pretend_bpm = 120.0

    @property
    def offset(self) -> float:
        """The microphone's offset (the older single "Sync offset")."""
        return self.offsets["mic"]

    @offset.setter
    def offset(self, v: float):
        self.offsets["mic"] = float(v)

    def clear(self, client: str | None = None):
        """Forget every phone (client None), or just that one."""
        with self.lock:
            if client is None:
                self.sources.clear()
            else:
                self.sources.pop(client, None)
            if self.active not in self.sources:
                self.active = None

    def _live(self, now: float) -> str | None:
        """The phone effects follow now (call with the lock held)."""
        def alive(k):
            s = self.sources.get(k)
            return s is not None and s.last is not None and -5 < now - s.last < HOLD + FADE
        if self.active is not None and alive(self.active):
            return self.active
        live = [k for k in self.sources if alive(k)]
        self.active = max(live, key=lambda k: self.sources[k].last) if live else None
        return self.active

    def is_active(self, client: str, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        with self.lock:
            return self._live(now) == client

    def update(self, d: dict, now: float | None = None, client: str = "") -> dict:
        """Validate and take one update from a phone:
            level, bass   0..1 (required)
            bpm           30..300 or null (no confident tempo yet)
            phase         0..1, position inside the beat when the phone sent this
            beat          true if an onset was detected since the last update
            ago           ms from that onset to the moment of sending (0..3000)
            rtt           the phone's measured round trip to us in ms (0..5000); half
                          of it is taken as the network delay
            music         0..1, optional (default 1): how sure the phone is that music
                          is playing (recent onsets, tempo confidence); scales presence
        and, optionally (newer phones and the PC; see the module docstring): source,
        bands, kick / snare / hat with kick_ago / snare_ago / hat_ago, vocal, harmonic,
        percussive, bright, energy, chroma, key, section, drop.
        The beat grid is phase-locked, not replaced: each update moves it by GAIN of its
        (clamped, wrapped) phase error. A new phase is taken outright on the first update,
        after a tempo change of more than RELOCK_BPM or after a gap of RELOCK_GAP.
        Returns {"bpm", "active": effects follow this phone, "dropped": it came too soon
        after the last one (more than MAX_RATE a second) and was ignored}.
        Raises ValueError for anything malformed (nothing is changed then)."""
        if not isinstance(d, dict):
            raise ValueError("beat update must be an object")
        level = _num(d.get("level"), "level", 0.0, 1.0)
        bass = _num(d.get("bass"), "bass", 0.0, 1.0)
        bpm = d.get("bpm")
        bpm = None if bpm is None else _num(bpm, "bpm", 30.0, 300.0)
        phase = d.get("phase")
        phase = None if phase is None else _num(phase, "phase", 0.0, 1.0)
        beat = d.get("beat", False)
        if not isinstance(beat, bool):
            raise ValueError("beat must be true or false")
        ago = _num(d.get("ago", 0), "ago", 0.0, 3000.0) / 1000.0
        lag = _num(d.get("rtt", 0), "rtt", 0.0, 5000.0) / 2000.0
        lag = min(lag, 0.5)                     # a very slow link: don't shift the beat by more
        music = _num(d.get("music", 1.0), "music", 0.0, 1.0)
        x = _extras(d)
        now = self.clock() if now is None else now
        with self.lock:
            s = self.sources.get(client)
            if s is None:
                s = self.sources[client] = _Source()
            elif s.last is not None and 0 <= now - s.last < 1.0 / MAX_RATE:
                return {"bpm": s.bpm, "active": self._live(now) == client, "dropped": True}
            gap = None if s.last is None else now - s.last
            s.last = now
            self.pretend_at = None                      # real music: Pretend music is over for good
            s.level, s.bass, s.music = level, bass, music
            if music < DROP_QUIET_MUSIC:
                s.quiet_t = now
            if beat:
                s.onset = now - lag - ago
            if bpm is not None and phase is not None:
                per = 60.0 / bpm
                target = now - lag - phase * per          # where the phone says this beat started
                if (s.anchor is None or s.bpm is None or gap is None or gap > RELOCK_GAP
                        or abs(bpm - s.bpm) > RELOCK_BPM * s.bpm):
                    s.anchor = target
                else:
                    old = 60.0 / s.bpm
                    s.anchor += math.floor((now - s.anchor) / old) * old   # keep it within a beat of now
                    err = _wrap((target - s.anchor) / per)
                    s.anchor += max(-MAX_STEP, min(MAX_STEP, err)) * GAIN * per
                s.bpm = bpm
            elif bpm is None:
                s.bpm = s.anchor = None                 # the phone lost the tempo
            if x:
                self._take(s, x, now - lag)
            self.updates += 1
            return {"bpm": bpm, "active": self._live(now) == client, "dropped": False}

    @staticmethod
    def _take(s: _Source, x: dict, at: float):
        """A newer phone's extra fields into its source (lock held). at: when it sent them."""
        s.kind = x.get("source", s.kind)
        if "bands" in x:
            s.bands = x["bands"]
        for h in HITS:
            if x.get(h, 0.0) > 0.0:
                t = at - x[h + "_ago"]
                s.hits[h] = (t, x[h])
                if h in FLYWHEEL:
                    r = s.recent.setdefault(h, [])
                    r.append(t)
                    del r[:-FLY_KEEP]
        for k in LEVELS:
            if k in x:
                s.lv[k] = x[k]
        if "chroma" in x:
            s.chroma = x["chroma"]
        if "key" in x:
            s.key = x["key"]
        if "section" in x:
            if s.section is not None and x["section"] != s.section:
                s.section_t = at
            s.section = x["section"]
        if x.get("drop") and (s.quiet_t is None or at - s.quiet_t > DROP_QUIET_S):
            s.drop_t = at                       # (not just after a gap with no music: a new song)

    # ------------------------------------------------------------ songs
    def song_play(self, song: SongMap, pos: float, playing: bool, rate: float = 1.0,
                  now: float | None = None, lag: float = 0.0):
        """The browser playing a song map's song says where it is: pos (s) at the moment it
        sent this (lag: the network delay, s), playing, rate (playback speed). Small errors
        against our own running of the song's clock are slewed away (at most SONG_SLEW
        faster or slower), bigger ones (a seek) and pauses are taken at once. For SONG_SETTLE
        after a start or a seek, an error over SONG_SETTLE_ERR is taken at once too: a
        browser's audio clock reads a few tens of ms off while the player starts up (Chrome
        right after a seek), and the next update says where it really is."""
        pos = _num(pos, "pos", -5.0, SONG_MAX_S + 60.0)
        rate = _num(rate, "rate", 0.25, 4.0)
        if not isinstance(playing, bool):
            raise ValueError("playing must be true or false")
        now = self.clock() if now is None else now
        with self.lock:
            c = self.song
            if c is None or c.song is not song and c.song.id != song.id:
                c = self.song = _SongClock(song)
            pos += lag * rate if playing else 0.0
            going = playing and c.playing and rate == c.rate and now - c.last < SONG_HOLD
            if going:
                err = pos - c.pos(now)
                if abs(err) <= SONG_JUMP:
                    c.last = now
                    if now - c.since < SONG_SETTLE and abs(err) > SONG_SETTLE_ERR:
                        c.ref_pos, c.ref_t, c.pending = pos, now, 0.0     # still starting up: take it
                    else:                                                  # drift: slew, don't jump
                        c.ref_pos, c.ref_t, c.pending = c.pos(now), now, err
                    return
            c.ref_pos, c.ref_t, c.pending = pos, now, 0.0
            if playing:
                c.since = now                   # a start or a seek
                c.paused_t = None
            elif c.playing or c.paused_t is None:
                c.paused_t = now                # (a seek while paused keeps the pause's start)
            c.playing, c.rate, c.last = playing, rate, now

    def song_stop(self):
        with self.lock:
            self.song = None

    def song_state(self, now: float | None = None) -> dict | None:
        """{id, name, pos, playing, driving} of the song the browser plays, or None."""
        now = self.clock() if now is None else now
        with self.lock:
            c = self.song
            if c is None or now - c.last > SONG_HOLD:
                return None
            return {"id": c.song.id, "name": c.song.name, "pos": round(c.pos(now), 3), "playing": c.playing,
                    "duration": c.song.duration, "driving": c.playing, "holding": self._holding(c, now)}

    @staticmethod
    def _holding(c: _SongClock, now: float) -> bool:
        """A paused song holds the house still, for SONG_PAUSE_HOLD at most: a song paused
        and forgotten (the phone left on the Lights page) lets the look play again."""
        return not c.playing and c.paused_t is not None and now - c.paused_t <= SONG_PAUSE_HOLD

    def _song_now(self, now: float) -> dict | None:
        """The song map's music at the lights' position, HUSH while the song is paused (the
        house holds still for it, for SONG_PAUSE_HOLD at most), None when no song is driving."""
        c = self.song
        if c is None or not -5 < now - c.last <= SONG_HOLD:
            return None
        if not c.playing:
            return dict(HUSH, bpm=c.song.bpm) if self._holding(c, now) else None
        pos = c.pos(now) + self.offsets["song"]
        if pos > c.song.duration + 0.5:
            return None                         # the song has ended
        return c.song.features(pos)

    # ------------------------------------------------------------ the radio station
    def station_feed(self, song: SongMap, pos: float, playing: bool, now: float | None = None):
        """The radio station's sound output is at pos (s) of song now (playing or paused).
        Taken as it is: it is the sound card's own count of the samples played."""
        if not isinstance(pos, (int, float)) or isinstance(pos, bool) or not math.isfinite(pos):
            raise ValueError("pos must be a number")
        now = self.clock() if now is None else now
        with self.lock:
            c = self.station
            if c is None or c.song is not song and c.song.id != song.id:
                c = self.station = _StationClock(song)
            if playing:
                c.paused_t = None
            elif c.playing or c.paused_t is None:
                c.paused_t = now
            c.pos, c.t, c.playing = float(pos), now, bool(playing)

    def station_stop(self):
        """Between songs and off air: the station's song no longer drives the lights."""
        with self.lock:
            self.station = None

    def station_state(self, now: float | None = None) -> dict | None:
        """{id, name, pos, playing, lights} of the station's song, or None. lights: the
        position the lights show now (the sound's position plus the station's offset)."""
        now = self.clock() if now is None else now
        with self.lock:
            c = self.station
            if c is None or not -5 < now - c.t <= STATION_HOLD:
                return None
            p = c.at(now)
            return {"id": c.song.id, "name": c.song.name, "pos": round(p, 3), "playing": c.playing,
                    "duration": c.song.duration, "lights": round(p + (self.offsets["station"] if c.playing else 0.0), 3)}

    def _station_now(self, now: float) -> dict | None:
        """The station song's music at the lights' position, HUSH while it is paused (for
        SONG_PAUSE_HOLD at most), None when the station isn't driving (call with the lock)."""
        c = self.station
        if c is None or not -5 < now - c.t <= STATION_HOLD:
            return None
        if not c.playing:
            if c.paused_t is not None and now - c.paused_t <= SONG_PAUSE_HOLD:
                return dict(HUSH, bpm=c.song.bpm, source="station")
            return None
        pos = c.at(now) + self.offsets["station"]
        if pos > c.song.duration + 0.5:
            return None
        out = c.song.features(pos)
        out["source"] = "station"
        return out

    def basic(self, now: float | None = None) -> bool:
        """True when the music comes from an older phone's page (loudness and bass only, no
        bands): the music map can't hear singing, strings or the drums apart."""
        now = self.clock() if now is None else now
        with self.lock:
            if self._station_now(now) is not None:
                return False
            sg = self._song_now(now)
            if sg is not None and self.song.playing:
                return False
            k = self._live(now)
            return k is not None and self.sources[k].bands is None

    # ------------------------------------------------------------ the tap-along calibration
    def calibrate(self, kind: str, taps: list, now: float | None = None, lag: float = 0.0) -> dict:
        """"Tap along" to the beat you hear: how far the beats heard are from the beats we
        think are there, and the offset that puts the lights on them. taps: when each tap
        was, in ms before this request (lag: the network delay, s). kind "song": compared
        with the song map's beats at the song's position then; "mic" / "pc": with the
        listening phone's (or PC's) beat grid; "station": with the radio station's song
        (its offset_ms is the station's own "Lights early / late", 0 = the usual lead).
        Returns {"offset_ms", "error_ms" (how late the beat is heard), "spread_ms", "taps"}.
        Raises ValueError (in plain words) without enough steady taps or without a beat."""
        if kind not in KINDS and kind != "station":
            raise ValueError("source must be mic, pc, song or station")
        if not isinstance(taps, list) or not 6 <= len(taps) <= 64:
            raise ValueError("tap along at least 6 times")
        vals = [_num(v, "tap", 0.0, 120000.0) for v in taps]
        now = self.clock() if now is None else now
        errs = []
        with self.lock:
            if kind == "station":
                c = self.station
                if c is None or not c.playing or not c.song.beats or now - c.t > STATION_HOLD:
                    raise ValueError("start the radio station first, then tap along with it")
                bt = c.song.beats
                for ms in vals:
                    p = c.pos + (now - lag - ms / 1000.0 - c.t)
                    k = c.song.last("beats", bt, p)
                    cand = [bt[j] for j in (k, k + 1) if 0 <= j < len(bt)]
                    errs.append(min((p - b for b in cand), key=abs))
            elif kind == "song":
                c = self.song
                if c is None or not c.playing or not c.song.beats or now - c.last > SONG_HOLD:
                    raise ValueError("play a song first, then tap along with it")
                bt = c.song.beats
                for ms in vals:
                    p = c.ref_pos + (now - lag - ms / 1000.0 - c.ref_t) * c.rate
                    k = c.song.last("beats", bt, p)
                    cand = [bt[j] for j in (k, k + 1) if 0 <= j < len(bt)]
                    errs.append(min((p - b for b in cand), key=abs) / c.rate)
            else:
                k = self._live(now)
                s = self.sources.get(k) if k is not None else None
                if s is None or s.kind != kind:
                    raise ValueError("start listening first, then tap along with the music")
                if not s.bpm or s.anchor is None:
                    raise ValueError("wait until the tempo shows, then tap along")
                per = 60.0 / s.bpm
                for ms in vals:
                    t = now - lag - ms / 1000.0
                    errs.append(_wrap((t - s.anchor) / per) * per)
        errs.sort()
        med = errs[len(errs) // 2] if len(errs) % 2 else 0.5 * (errs[len(errs) // 2 - 1] + errs[len(errs) // 2])
        spread = sorted(abs(e - med) for e in errs)[len(errs) // 2]
        if spread > 0.06:
            raise ValueError("the taps were too uneven to tell: try again, tapping right on the beat")
        base = 0.0 if kind == "station" else OFFSET_MS          # the station's slider is on top of the usual lead
        off = max(OFFSET_MIN_MS, min(OFFSET_MAX_MS, 5 * round((base - med * 1000.0) / 5)))   # the slider's steps
        return {"offset_ms": off, "error_ms": round(med * 1000.0), "spread_ms": round(spread * 1000.0),
                "taps": len(errs)}

    # ------------------------------------------------------------ pretend music
    def pretend(self, on: bool, bpm: float = 120.0, now: float | None = None) -> bool:
        """Create -> "Pretend music": a made-up song (synthetic()) at `bpm` for effects to
        follow while no phone is listening and no song or station plays, so music-following
        settings can be tried without music. It stops by itself after PRETEND_S, and for
        good as soon as a phone (or the PC) sends music (update())."""
        now = self.clock() if now is None else now
        with self.lock:
            if on:
                self.pretend_at, self.pretend_bpm = now, float(_num(bpm, "bpm", 30.0, 300.0))
            else:
                self.pretend_at = None
        return on

    def pretending(self, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        at = self.pretend_at
        return at is not None and 0 <= now - at < PRETEND_S

    # ------------------------------------------------------------ what effects see
    def snapshot(self, now: float | None = None) -> dict | None:
        """What effects see this frame, or None when no music is coming in."""
        now = self.clock() if now is None else now
        with self.lock:
            st = self._station_now(now)
            if st is not None:
                return st                       # the radio station wins over everything
            sg = self._song_now(now)
            if sg is not None and self.song.playing:
                return sg                       # a playing song wins over the listening phones
            k = self._live(now)
            if k is None:
                if self.pretending(now):       # Create's "Pretend music", when nothing real plays
                    out = synthetic(now - self.pretend_at, self.pretend_bpm)
                    out["source"] = "pretend"
                    return out
                return sg                       # a paused song holds the house still (else None)
            s = self.sources[k]
            age = now - s.last
            presence = 1.0 if age <= HOLD else max(0.0, 1.0 - (age - HOLD) / FADE)
            presence *= s.music
            ahead = now + self.offsets.get(s.kind, self.offsets["mic"])   # the lights trail the sound: render ahead
            phase = None
            if s.bpm and s.anchor is not None:
                per = 60.0 / s.bpm
                beat_age = (ahead - s.anchor) % per
                phase = beat_age / per
            elif s.onset is not None:
                beat_age = max(0.0, ahead - s.onset)
            else:
                beat_age = NO_BEAT
            out = {"level": s.level * presence, "bass": s.bass * presence, "beat_age": beat_age,
                   "phase": phase, "bpm": s.bpm, "presence": presence}
            p = presence
            bands = s.bands if s.bands is not None else _derived_bands(s.level, s.bass)
            out["bands"] = tuple(v * p for v in bands)
            if s.hits or s.bands is not None:
                grid = ahead - beat_age if phase is not None else None    # the beat the grid is on
                for h in HITS:
                    hit = s.hits.get(h)
                    t = hit[0] if hit else None
                    if grid is not None and h in FLYWHEEL:
                        b = _flywheel(s.recent.get(h), grid, 60.0 / s.bpm)
                        if b is not None and (t is None or t < b + FLY_TOL):
                            t = b                       # due now on the grid: don't wait to hear it
                    out[h + "_age"] = _age(ahead, t)
                    out[h] = hit[1] * p if hit else 0.0
            else:                                   # an older phone: its beats are the kicks
                out["kick_age"], out["kick"] = beat_age, s.bass * p
                out["snare_age"] = out["hat_age"] = NO_BEAT
                out["snare"] = out["hat"] = 0.0
            lv = s.lv
            # an older phone sends only loudness and bass: it can't tell singing or strings,
            # so those stay dark rather than following the loudness (basic() says so)
            out["vocal"] = lv.get("vocal", 0.0) * p
            out["harmonic"] = lv.get("harmonic", 0.0) * p
            out["percussive"] = lv.get("percussive", s.bass) * p
            out["bright"] = lv.get("bright", 0.35 + 0.3 * bands[6])
            out["energy"] = lv.get("energy", s.level) * p
            out["chroma"] = s.chroma if s.chroma is not None else ZERO12
            out["key"] = s.key
            out["section_age"] = _age(ahead, s.section_t)
            out["drop_age"] = _age(ahead, s.drop_t)
            out["drop_next"] = NO_BEAT
            out["source"] = s.kind
            return out


def synthetic(t: float, bpm: float = 120.0) -> dict:
    """A made-up song for previews and tests: a kick on every beat (the first of each bar
    hardest), loudness that swells over 8 bars. Shaped like AudioState.snapshot()."""
    per = 60.0 / bpm
    beat_age = t % per
    n = int(t // per)
    accent = 1.0 if n % 4 == 0 else 0.7
    kick = math.exp(-beat_age / 0.12) * accent
    swell = 0.55 + 0.35 * math.sin(2 * math.pi * t / (32 * per))
    out = {"level": min(1.0, swell * (0.75 + 0.25 * kick)), "bass": min(1.0, 0.15 + 0.85 * kick),
           "beat_age": beat_age, "phase": beat_age / per, "bpm": bpm, "presence": 1.0}
    out.update(_synthetic_more(t, per, n, beat_age, accent, kick))
    return out


# the made-up song's chords, a bar each: C, G, A minor, F (pitch classes, root first)
SYN_CHORDS = ((0, 4, 7), (7, 11, 2), (9, 0, 4), (5, 9, 0))
SYN_PHRASE = 64                      # beats from one drop to the next


def _synthetic_more(t: float, per: float, n: int, beat_age: float, accent: float, kick: float) -> dict:
    """The newer keys of synthetic(): snare on beats 2 and 4, hi-hats on the eighths, a
    singer in four-bar phrases (three bars sung, one rest, with vibrato), a pad that swells,
    the chords going round, and a drop every SYN_PHRASE beats (full, breakdown, build)."""
    if t < 0:
        t = 0.0
    beats = t / per
    # snare: the last even-numbered beat (2 and 4 of the bar)
    sn = n if n % 2 == 1 else n - 1
    snare_age = t - sn * per if sn >= 0 else NO_BEAT
    half = per / 2
    hat_age = t % half
    hat_n = int(t // half)
    hat = 0.7 if hat_n % 2 else 0.45
    bar = int(beats // 4)
    pb = beats % 16                                  # position in a four-bar phrase, beats
    sing = 0.0
    if pb < 12:
        sing = min(1.0, pb / 0.5) * min(1.0, (12 - pb) / 1.0)
    vib = 0.5 + 0.5 * math.sin(2 * math.pi * 5.5 * t)
    vocal = sing * (0.78 + 0.12 * vib)
    pad = 0.45 + 0.3 * math.sin(2 * math.pi * beats / 32 - 1.2)
    ph = beats % SYN_PHRASE
    if ph < 32:
        energy = 0.85
    elif ph < 48:
        energy = 0.35
    else:
        energy = 0.35 + 0.5 * (ph - 48) / 16
    sne = math.exp(-snare_age / 0.1) if snare_age < NO_BEAT else 0.0
    hte = math.exp(-hat_age / 0.04) * hat
    chord = SYN_CHORDS[bar % 4]
    chroma = [0.08] * 12
    for k, pc in enumerate(chord):
        chroma[pc] = (1.0, 0.75, 0.6)[k]
    if vocal > 0.2:                                  # the melody adds the chord's third a little more
        chroma[chord[1]] = min(1.0, chroma[chord[1]] + 0.1)
    bands = (min(1.0, 0.9 * kick), min(1.0, 0.2 + 0.75 * kick), min(1.0, 0.25 + 0.5 * pad),
             min(1.0, 0.15 + 0.6 * vocal), min(1.0, 0.1 + 0.4 * vocal + 0.5 * sne),
             min(1.0, 0.1 + 0.6 * sne + 0.3 * hte), min(1.0, 0.05 + 0.8 * hte), min(1.0, 0.03 + 0.5 * hte))
    drop_n = math.floor(beats / SYN_PHRASE)
    drop_age = t - drop_n * SYN_PHRASE * per if drop_n >= 1 else NO_BEAT
    return {"bands": bands, "kick_age": beat_age, "kick": accent, "snare_age": snare_age,
            "snare": 0.85 if snare_age < NO_BEAT else 0.0, "hat_age": hat_age, "hat": hat,
            "vocal": vocal, "harmonic": pad, "percussive": min(1.0, max(kick, 0.8 * sne, 0.4 * hte)),
            "bright": min(1.0, 0.3 + 0.4 * hte + 0.2 * vocal * vib), "energy": energy,
            "chroma": tuple(chroma), "key": 0, "section_age": t % (32 * per),
            "drop_age": min(NO_BEAT, drop_age), "drop_next": (drop_n + 1) * SYN_PHRASE * per - t,
            "source": "preview"}


# ------------------------------------------------------------ for effects
def tempo_beat(clock: float, bpm: float, beats: float | None = None) -> tuple[float, float]:
    """(phase, beat_age) on the master tempo alone: the beat grid when no music plays."""
    bpm = max(20.0, float(bpm or 120.0))
    b = clock * bpm / 60.0 if beats is None else beats
    ph = b % 1.0
    return ph, ph * 60.0 / bpm


def env(beat_age: float, decay: float) -> float:
    """A beat's flash: 1 on the beat, falling away exponentially."""
    if beat_age >= NO_BEAT:
        return 0.0
    return math.exp(-max(0.0, beat_age) / max(0.01, decay))


def pulse(ctx, decay: float = 0.25, idle: bool = True, beats: float | None = None) -> dict:
    """Beat, level and bass for this frame, from the music when it's there.

    beats: the layer's beat count (ctx.beats). The scene already glides it onto the
    music's grid, so when it's given the beat and phase come from it (smooth: it never
    steps back or skips a beat), and ``count`` is the whole beat number; effects that
    step on each beat should count changes of ``count``. Without it they come straight
    from the music (and ``count`` is None).
    idle=True: without music the beat keeps time with the master tempo (and level/bass
    follow a gentle kick-drum envelope), crossfading as the music comes and goes.
    idle=False: without music everything is 0 and ``music`` is 0.
    Returns {"beat": 0..1 flash, "level", "bass", "beat_age", "phase", "music": 0..1,
    "count": int | None}."""
    a = getattr(ctx, "audio", None)
    p = a["presence"] if a else 0.0
    out = {"beat": 0.0, "level": 0.0, "bass": 0.0, "beat_age": NO_BEAT, "phase": 0.0, "music": p,
           "count": None}
    grid = False
    if a:
        age, ph = a["beat_age"], a["phase"]
        if ph is not None and beats is not None and a.get("bpm"):
            ph = beats % 1.0
            age = ph * 60.0 / a["bpm"]
            grid = True
        out["beat"] = env(age, decay) * p
        out["level"], out["bass"] = a["level"], a["bass"]
        out["beat_age"] = age
        out["phase"] = ph if ph is not None else 0.0
    if idle and p < 1.0:
        ph, age = tempo_beat(ctx.clock, getattr(ctx, "bpm", 120.0), beats)
        k = 1.0 - p
        e = env(age, decay)
        out["beat"] += e * k
        kick = env(age, 0.35)
        out["level"] += (0.45 + 0.35 * kick) * k
        out["bass"] += (0.25 + 0.7 * kick) * k
        if not a or a["beat_age"] >= NO_BEAT or p < 0.5:
            out["beat_age"] = age
            out["phase"] = ph
            grid = beats is not None
    if grid:
        out["count"] = math.floor(beats)
    return out


def signal(source: str, audio: dict | None, decay: float = 0.25, idle: bool = False,
           clock: float = 0.0, bpm: float = 120.0, beats: float | None = None) -> float | None:
    """A modulation source in 0..1: "level", "bass" or "beat", or one of FEATURE_SOURCES
    (the bands, hits and the rest; without music and idle on, from the made-up song on the
    tempo). None means "no signal" (no music and idle off): the parameter keeps its own value."""
    if not audio and not idle:
        return None
    if source in FEATURE_SOURCES:
        if audio:
            return feature(source, full(audio), decay)
        t = (clock * bpm / 60.0 if beats is None else beats) * 60.0 / max(20.0, bpm or 120.0)
        return feature(source, synthetic(t, max(20.0, bpm or 120.0)), decay)

    class _C:                       # pulse() wants a ctx
        pass
    c = _C()
    c.audio, c.clock, c.bpm = audio, clock, bpm
    p = pulse(c, decay, idle, beats)
    return max(0.0, min(1.0, p.get(source, p["beat"])))


# the modulation sources that read the newer features (modulation.SOURCES)
FEATURE_SOURCES = ("sub", "kick", "snare", "hat", "vocal", "harmonic", "percussive", "bright", "energy",
                   "mid", "high")


def full(a: dict | None) -> dict | None:
    """The music with every newer key there: a dict from an older caller (only level,
    bass, beat_age...) gets them worked out like snapshot() does for an older phone."""
    if not a or "bands" in a:
        return a
    out = dict(a)
    lv, bs, p = a.get("level", 0.0), a.get("bass", 0.0), a.get("presence", 1.0) or 1.0
    bands = _derived_bands(lv, bs)
    out["bands"] = bands
    out["kick_age"], out["kick"] = a.get("beat_age", NO_BEAT), bs
    out["snare_age"] = out["hat_age"] = NO_BEAT
    out["snare"] = out["hat"] = 0.0
    out["vocal"], out["harmonic"], out["percussive"] = 0.0, 0.0, bs
    out["bright"], out["energy"] = 0.35 + 0.3 * bands[6] / p, lv
    out["chroma"], out["key"] = ZERO12, None
    out["section_age"] = out["drop_age"] = out["drop_next"] = NO_BEAT
    out.setdefault("source", "mic")
    return out


def feature(source: str, a: dict, decay: float = 0.25) -> float:
    """One of FEATURE_SOURCES from a full() music dict, 0..1. Hits (kick, snare, hat)
    flash and fall away over `decay` seconds like the beat."""
    if source in HITS:
        return env(a[source + "_age"], decay) * min(1.0, max(0.0, a[source]))
    b = a["bands"]
    if source == "sub":
        v = b[0]
    elif source == "mid":
        v = 0.5 * (b[2] + b[3])
    elif source == "high":
        v = 0.5 * (b[6] + b[7])
    else:
        v = a[source]
    return min(1.0, max(0.0, v))
