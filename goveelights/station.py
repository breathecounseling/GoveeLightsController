"""The radio station: the PC plays a playlist of songs out of its headphone / line-out
socket (into a small FM transmitter: cars in the street tune to it), and the lights
follow each song's song map at the sound card's own position, so they are exactly on
the music.

The pieces:

* the songs' sound: the browser that analysed a song (Play -> Music) also sends its
  audio as a 16-bit WAV (AudioUploads; PUT /api/song/audio), kept next to its map as
  user_songs/<id>.wav (never in git);
* a Player per computer that plays a WAV and says where it really is:
    - Windows: the waveOut API of winmm.dll through ctypes (no extra installs). It
      plays ~100 ms buffers and waveOutGetPosition gives the sample the sound card
      has played: the lights follow that.
    - Linux (a Raspberry Pi): the PCM is piped to ``aplay`` (or ``paplay``), written
      in step with the clock; the position is the time since the sound started
      (minus a small start-up estimate). Good to a few tens of ms; the station's
      "Lights early / late" takes up the rest.
    - macOS: ``afplay`` for each song, the position from the wall clock since it
      started (less exact than Windows: use "Lights early / late"). A volume change
      reaches the next song, not the one playing.
    - NullPlayer: no sound, a clock only. Used when the computer has no sound output
      (the lights still follow the playlist) and in the tests.
* Station: the playlist (order, shuffle, loop, the gap between songs), when it is on
  air (from sunset or between two times, on chosen days), hand-over of the house to
  the station's look and back to the normal schedule afterwards, and a feed of the
  player's position into AudioState (source "station") many times a second.

Config ("station", saved): see DEFAULTS and validate()."""
from __future__ import annotations

import ctypes
import logging
import math
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

from . import schedule as sched

log = logging.getLogger("goveelights")

# --------------------------------------------------------------------------- settings
DEFAULT_LOOK = "concert-whole-band"          # the Music map's "Concert: whole band"
DEFAULTS = {
    "frequency": "88.1",
    "playlist": [],
    "shuffle": False,
    "loop": True,
    "gap_s": 2.0,
    "schedule": {"mode": "off", "start": "17:00", "end": "22:00", "days": [0, 1, 2, 3, 4, 5, 6]},
    "volume": 1.0,
    "offset_ms": 0,
    "output": "default",
    "look": DEFAULT_LOOK,
}
FREQ_MIN, FREQ_MAX = 87.5, 108.0
GAP_MAX = 10.0
OFFSET_MIN_MS, OFFSET_MAX_MS = -400, 400
PLAYLIST_MAX = 300
MAX_SONG_S = 420.0            # a window over by more than a song (7 min) fades out instead of finishing
FADE_S = 10.0
PREV_RESTART_S = 3.0          # Back after this much of a song starts it again
TICK_S = 0.02                 # the station's loop: the lights get a fresh position this often
STALL_S = 3.0                 # the sound's position hasn't moved for this long: the sound output stopped
END_GRACE_S = 5.0             # after the on-air time: off air by the song's end (or the fade's) plus this, whatever
HAND_MAX_S = 3 * 3600.0       # a station started by hand outside its on-air time plays for at most this long
UPLOAD_CAP = 120 * 1024 * 1024
UPLOAD_STALE_S = 3600.0       # an upload left half-way is forgotten after this
WAV_RATES = (44100, 48000)
HEADER_MAX = 65536
_HM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

NO_OUTPUT = "No sound output found on this computer"
BAD_WAV = ("That sound file isn't one the station can play: it needs a 16-bit WAV at 44.1 or 48 kHz. "
           "Pick the song's file again.")


def _bad(msg: str):
    raise ValueError(msg)


def check_frequency(v) -> str:
    """"88.1" (a string or a number) -> "88.1"; 87.5 to 108.0, one decimal."""
    msg = "The frequency must be an FM channel between 87.5 and 108.0, like 88.1"
    if isinstance(v, bool):
        _bad(msg)
    if isinstance(v, (int, float)):
        if not math.isfinite(v):
            _bad(msg)
        v = f"{float(v):.1f}" if abs(round(v, 1) - v) < 1e-9 else str(v)
    if not isinstance(v, str) or not re.fullmatch(r"\d{2,3}(\.\d)?", v.strip()):
        _bad(msg)
    f = float(v.strip())
    if not FREQ_MIN <= f <= FREQ_MAX:
        _bad(msg)
    return f"{f:.1f}"


def check_hm(v, what: str) -> str:
    if not isinstance(v, str) or not _HM.match(v.strip()):
        _bad(f"{what} must be a time like 18:30")
    h, m = v.strip().split(":")
    return f"{int(h):02d}:{m}"


def _number(v, what: str, lo: float, hi: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        _bad(f"{what} must be a number")
    return max(lo, min(hi, float(v)))


def validate(b, cur: dict, song_exists=lambda sid: True, look_exists=lambda pid: True,
             outputs: list | None = None) -> dict:
    """A partial update of the station's settings, checked against the current ones;
    returns the whole new settings. Plain-words ValueError for anything wrong (nothing
    changes then)."""
    if not isinstance(b, dict):
        _bad("station settings must be an object")
    out = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in cur.items()}
    for k, v in b.items():
        if k == "frequency":
            out[k] = check_frequency(v)
        elif k == "playlist":
            if not isinstance(v, list):
                _bad("the playlist must be a list of songs")
            if len(v) > PLAYLIST_MAX:
                _bad(f"a playlist can have {PLAYLIST_MAX} songs at most")
            seen = set()
            for sid in v:
                if not isinstance(sid, str) or not _ID.match(sid):
                    _bad("the playlist has a song that isn't saved here")
                if sid in seen:
                    _bad("that song is already in the playlist")
                if not song_exists(sid):
                    _bad("the playlist has a song that isn't saved here any more")
                seen.add(sid)
            out[k] = list(v)
        elif k in ("shuffle", "loop"):
            if not isinstance(v, bool):
                _bad(f"{k} must be on or off")
            out[k] = v
        elif k == "gap_s":
            out[k] = round(_number(v, "the gap between songs", 0.0, GAP_MAX), 1)
        elif k == "volume":
            out[k] = round(_number(v, "the volume", 0.0, 1.0), 3)
        elif k == "offset_ms":
            out[k] = int(round(_number(v, "Lights early / late", OFFSET_MIN_MS, OFFSET_MAX_MS)))
        elif k == "output":
            if not isinstance(v, str) or not v.strip() or len(v) > 120 or any(ord(c) < 32 for c in v):
                _bad("pick a sound output from the list")
            v = v.strip()
            if v != "default" and outputs is not None and v not in outputs:
                _bad("that sound output isn't on this computer (unplugged?)")
            out[k] = v
        elif k == "look":
            if not isinstance(v, str) or not v or not look_exists(v):
                _bad("pick a look that is saved here")
            out[k] = v
        elif k == "schedule":
            if not isinstance(v, dict):
                _bad("On air must be off, from sunset, or between two times")
            s = dict(out.get("schedule") or DEFAULTS["schedule"])
            for sk, sv in v.items():
                if sk == "mode":
                    if sv not in ("off", "sunset", "times"):
                        _bad("On air must be off, from sunset, or between two times")
                    s[sk] = sv
                elif sk == "start":
                    s[sk] = check_hm(sv, "the start time")
                elif sk == "end":
                    s[sk] = check_hm(sv, "the end time")
                elif sk == "days":
                    if not isinstance(sv, list) or any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6
                                                       for d in sv):
                        _bad("days must be weekdays (Monday 0 to Sunday 6)")
                    s[sk] = sorted(set(sv))
                else:
                    _bad(f"unknown On air setting {sk!r}")
            if s.get("mode") == "times" and s.get("start") == s.get("end"):
                _bad("the start and end times are the same")
            out[k] = s
        else:
            _bad(f"unknown station setting {k!r}")
    return out


def settings_of(saved) -> dict:
    """The saved settings with the defaults filled in (and anything damaged put back)."""
    out = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    if not isinstance(saved, dict):
        return out
    for k, v in saved.items():
        if k not in DEFAULTS:
            continue
        try:
            out = validate({k: v}, out)
        except ValueError:
            log.warning("station: the saved %s was damaged; using the default", k)
    return out


# --------------------------------------------------------------------------- WAV files
def parse_wav(head: bytes, size: int | None = None) -> dict:
    """The format of a WAV file from its first bytes: {rate, channels, offset (of the
    sound), bytes (of sound), block}. size: the whole file's size (a "data" chunk that
    says it is longer, or a streaming writer's 0 / 0xFFFFFFFF, is taken as the rest of
    the file). Only 16-bit PCM at WAV_RATES, mono or stereo."""
    if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        _bad(BAD_WAV)
    i, fmt = 12, None
    while i + 8 <= len(head):
        cid, n = head[i:i + 4], int.from_bytes(head[i + 4:i + 8], "little")
        body = i + 8
        if cid == b"fmt ":
            if n < 16 or body + 16 > len(head):
                _bad(BAD_WAV)
            tag, ch, rate, _avg, align, bits = struct.unpack_from("<HHIIHH", head, body)
            if tag == 0xFFFE and n >= 40 and body + 26 <= len(head):      # WAVE_FORMAT_EXTENSIBLE
                tag = int.from_bytes(head[body + 24:body + 26], "little")
            if tag != 1 or bits != 16 or ch not in (1, 2) or rate not in WAV_RATES or align != ch * 2:
                _bad(BAD_WAV)
            fmt = (rate, ch)
        elif cid == b"data":
            if fmt is None:
                _bad(BAD_WAV)
            rate, ch = fmt
            avail = (size - body) if size is not None else n
            if n in (0, 0xFFFFFFFF) or n > avail:
                n = max(0, avail)
            block = ch * 2
            n -= n % block
            if n <= 0:
                _bad("That sound file has no sound in it. Pick the song's file again.")
            return {"rate": rate, "channels": ch, "offset": body, "bytes": n, "block": block}
        i = body + n + (n & 1)
    _bad(BAD_WAV)


class Wav:
    """A WAV file on disk, read in pieces from any position."""

    def __init__(self, path):
        self.path = Path(path)
        try:
            size = self.path.stat().st_size
            with open(self.path, "rb") as f:
                head = f.read(HEADER_MAX)
        except OSError:
            raise ValueError("the song's sound isn't on this computer") from None
        info = parse_wav(head, size)
        self.rate, self.channels, self.offset = info["rate"], info["channels"], info["offset"]
        self.block = info["block"]
        self.frames = info["bytes"] // self.block
        self.duration = self.frames / self.rate

    def open_at(self, pos: float):
        """(open file at the frame for pos seconds, that frame)."""
        fr = max(0, min(self.frames, int(round(pos * self.rate))))
        f = open(self.path, "rb")
        f.seek(self.offset + fr * self.block)
        return f, fr


def scale(data: bytes, volume: float) -> bytes:
    """16-bit little-endian PCM at a volume (0..1), in plain Python (no numpy)."""
    if volume >= 0.999:
        return data
    import array
    a = array.array("h")
    a.frombytes(data[:len(data) - len(data) % 2])
    if sys.byteorder == "big":
        a.byteswap()
    if volume <= 0.001:
        return bytes(len(data))
    g = int(volume * 32768)
    a = array.array("h", [(x * g) >> 15 for x in a])
    if sys.byteorder == "big":
        a.byteswap()
    return a.tobytes()


# --------------------------------------------------------------------------- uploads
class AudioUploads:
    """PUT /api/song/audio?id=<song id>[&part=n&parts=N]: a song's sound, as a 16-bit
    WAV, in one request or in parts sent one after another (part counts from 0; a first
    part numbered 1 is taken as counting from 1). Kept as user_songs/<id>.wav once the
    last part is in (written to a temporary file, checked, then moved into place)."""

    def __init__(self, songs, cap: int = UPLOAD_CAP, clock=time.monotonic):
        self.songs = songs
        self.cap = cap
        self.clock = clock
        self.lock = threading.Lock()
        self.busy: dict = {}           # id -> {"next", "parts", "base", "size", "t", "tmp"}
        self._clear_leftovers()

    def _clear_leftovers(self):
        """Half-sent uploads from before the app started (nothing is half-way now): gone."""
        try:
            for f in self.songs.dir.glob(".upload-*.part"):
                try:
                    f.unlink()
                except OSError:
                    pass
        except OSError:
            pass

    def sweep(self):
        """Forget uploads left half-way for UPLOAD_STALE_S (their part files too)."""
        now = self.clock()
        with self.lock:
            for k, st in list(self.busy.items()):
                if now - st["t"] > UPLOAD_STALE_S:
                    self._drop(k)

    def forget(self, sid: str):
        """A song was deleted: its half-sent sound too."""
        with self.lock:
            self._drop(sid)

    def _tmp(self, sid: str) -> Path:
        return self.songs.dir / f".upload-{sid}.part"

    def _drop(self, sid: str):
        st = self.busy.pop(sid, None)
        try:
            self._tmp(sid).unlink()
        except OSError:
            pass
        return st

    def put(self, sid, stream, length: int, part=None, parts=None) -> dict:
        """Take one part (length bytes from stream). Returns {"id", "done", "received"}.
        ValueError (plain words) for a bad id, a song without a map, parts out of order,
        too much sound, or a file that isn't a WAV the station can play."""
        if not isinstance(sid, str) or not _ID.match(sid):
            _bad("unknown song")
        if not self.songs.exists(sid):
            _bad("That song isn't saved here: add the song (it is analysed first), then its sound.")
        try:
            part = 0 if part in (None, "") else int(part)
            parts = 1 if parts in (None, "") else int(parts)
        except (TypeError, ValueError):
            raise ValueError("part and parts must be whole numbers") from None
        if not 1 <= parts <= 10000 or not 0 <= part <= parts:
            _bad("part must be between 0 and parts")
        if not isinstance(length, int) or length < 0:
            _bad("Content-Length required")
        self.sweep()
        now = self.clock()
        with self.lock:
            st = self.busy.get(sid)
            if st is None or part != st["next"] or parts != st["parts"]:
                if part not in (0, 1):                  # only a first part starts an upload
                    self._drop(sid)
                    _bad("That upload lost its place: send the song's sound again from the start.")
                self._drop(sid)
                st = self.busy[sid] = {"next": part, "parts": parts, "base": part, "size": 0, "t": now}
            if st["size"] + length > self.cap:
                self._drop(sid)
                _bad(f"That song's sound is too big (over {self.cap // (1024 * 1024)} MB): "
                     f"use a shorter song, or one at 44.1 kHz.")
            self.songs.dir.mkdir(parents=True, exist_ok=True)
            tmp = self._tmp(sid)
            try:
                with open(tmp, "r+b" if st["size"] else "wb") as f:
                    f.seek(st["size"])
                    left = length
                    while left > 0:
                        chunk = stream.read(min(1 << 20, left))
                        if not chunk:
                            break
                        f.write(chunk)
                        left -= len(chunk)
                    if left:
                        raise EOFError
                    f.truncate()
                if st["size"] == 0:
                    with open(tmp, "rb") as f:
                        head = f.read(12)
                    if len(head) >= 12 and (head[:4] != b"RIFF" or head[8:12] != b"WAVE"):
                        raise ValueError(BAD_WAV)
            except EOFError:
                self._drop(sid)
                _bad("The upload was cut off: try again.")
            except ValueError:
                self._drop(sid)
                raise
            except OSError as e:
                self._drop(sid)
                _bad(f"Couldn't save the song's sound ({e.strerror or e}).")
            st["size"] += length
            st["next"] += 1
            st["t"] = now
            last = st["next"] - st["base"] >= parts
            if not last:
                return {"id": sid, "done": False, "received": st["size"]}
            self.busy.pop(sid, None)
            try:
                Wav(tmp)                                  # the whole file: a WAV the station can play
                os.replace(tmp, self.songs.audio_path(sid))
            except ValueError:
                self._drop(sid)
                raise
            except PermissionError:                       # Windows: the old one is playing right now
                self._drop(sid)
                _bad("That song is playing on the radio right now: try again after it.")
            except OSError as e:
                self._drop(sid)
                _bad(f"Couldn't save the song's sound ({e.strerror or e}).")
            return {"id": sid, "done": True, "received": st["size"]}


def parse_range(header: str | None, size: int):
    """A Range header -> (start, end inclusive) | None (the whole file) | "bad" (416)."""
    if not header:
        return None
    m = re.fullmatch(r"\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*(,.*)?", header)
    if not m or (m.group(1) == "" and m.group(2) == ""):
        return None                    # a range we don't do: the whole file (allowed by RFC 9110)
    if m.group(1) == "":
        n = int(m.group(2))
        if n == 0 or size == 0:
            return "bad"
        return max(0, size - n), size - 1
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else size - 1
    if a >= size or b < a:
        return "bad"
    return a, min(b, size - 1)


# --------------------------------------------------------------------------- players
class PlayerError(Exception):
    """A player couldn't play: the message is in plain words."""


class Player:
    """Plays one WAV at a time and says where it really is. Every method returns
    quickly (no call waits on the sound); errors are PlayerError in plain words."""
    kind = "none"
    precise = False

    def __init__(self):
        self.ok = True
        self.error = ""

    def outputs(self) -> list:
        return []

    def start(self, wav: Wav, pos: float = 0.0, volume: float = 1.0, device: str = "default"):
        raise NotImplementedError

    def pause(self):
        raise NotImplementedError

    def resume(self):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def position(self) -> float:
        raise NotImplementedError

    def done(self) -> bool:
        raise NotImplementedError

    def failed(self) -> str | None:
        """A problem while playing (the sound stopped), or None."""
        return None

    def set_volume(self, v: float):
        raise NotImplementedError

    def check(self):
        """Look again whether the computer has a sound output (one plugged in after the app
        started). Quick; the players that can't tell do nothing."""

    def info(self) -> dict:
        self.check()
        return {"kind": self.kind, "ok": self.ok, "error": self.error or None}


class NullPlayer(Player):
    """No sound: a clock running at the song's pace. For a computer with no sound output
    (the lights still follow the playlist) and for the tests."""
    kind = "none"

    def __init__(self, clock=time.monotonic, message: str = NO_OUTPUT):
        super().__init__()
        self.clock = clock
        self.ok = not message
        self.error = message
        self.wav: Wav | None = None
        self.base = 0.0
        self.t0: float | None = None
        self.volume = 1.0
        self.device = "default"
        self.starts = 0

    def start(self, wav, pos=0.0, volume=1.0, device="default"):
        self.starts += 1
        self.wav, self.base, self.volume, self.device = wav, max(0.0, min(wav.duration, pos)), volume, device
        self.t0 = self.clock()

    def pause(self):
        if self.t0 is not None:
            self.base, self.t0 = self.position(), None

    def resume(self):
        if self.wav is not None and self.t0 is None:
            self.t0 = self.clock()

    def stop(self):
        self.wav, self.t0, self.base = None, None, 0.0

    def position(self) -> float:
        if self.wav is None:
            return 0.0
        p = self.base + (self.clock() - self.t0 if self.t0 is not None else 0.0)
        return min(p, self.wav.duration)

    def done(self) -> bool:
        return self.wav is not None and self.position() >= self.wav.duration

    def set_volume(self, v):
        self.volume = v


# ---------------------------------------------------------------- Windows: waveOut (winmm)
# The structures as the Windows SDK lays them out (mmsystem.h: byte packing throughout).
# Fixed-size integer types, not ctypes.wintypes (whose DWORD is 8 bytes off Windows), so
# their sizes can be checked on any computer (tests/test_station.py).
WORD, DWORD, UINT = ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32
DWORD_PTR = UINT_PTR = ctypes.c_size_t
MMRESULT = ctypes.c_uint32
HWAVEOUT = ctypes.c_void_p


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", WORD), ("nChannels", WORD), ("nSamplesPerSec", DWORD), ("nAvgBytesPerSec", DWORD),
                ("nBlockAlign", WORD), ("wBitsPerSample", WORD), ("cbSize", WORD)]


class WAVEHDR(ctypes.Structure):
    _pack_ = 1


WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", DWORD), ("dwBytesRecorded", DWORD),
                    ("dwUser", DWORD_PTR), ("dwFlags", DWORD), ("dwLoops", DWORD),
                    ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", DWORD_PTR)]


class _SMPTE(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("hour", ctypes.c_ubyte), ("min", ctypes.c_ubyte), ("sec", ctypes.c_ubyte), ("frame", ctypes.c_ubyte),
                ("fps", ctypes.c_ubyte), ("dummy", ctypes.c_ubyte), ("pad", ctypes.c_ubyte * 2)]


class _MMTIME_U(ctypes.Union):
    _pack_ = 1
    _fields_ = [("ms", DWORD), ("sample", DWORD), ("cb", DWORD), ("ticks", DWORD), ("smpte", _SMPTE),
                ("songptrpos", DWORD)]


class MMTIME(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wType", UINT), ("u", _MMTIME_U)]


class WAVEOUTCAPSW(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wMid", WORD), ("wPid", WORD), ("vDriverVersion", UINT), ("szPname", WORD * 32),
                ("dwFormats", DWORD), ("wChannels", WORD), ("wReserved1", WORD), ("dwSupport", DWORD)]


WAVE_FORMAT_PCM = 1
WAVE_MAPPER = 0xFFFFFFFF
CALLBACK_NULL = 0
WHDR_DONE, WHDR_PREPARED, WHDR_INQUEUE = 0x1, 0x2, 0x10
TIME_MS, TIME_SAMPLES, TIME_BYTES = 0x1, 0x2, 0x4
MMSYSERR_NOERROR = 0
MMSYSERR_NOTSUPPORTED = 8
WAVERR_STILLPLAYING = 33
MM_ERRORS = {
    1: "the sound output reported an error",
    2: "that sound output isn't there any more (unplugged?)",
    3: "the sound output isn't working right now",
    4: "the sound output is busy with another program",
    5: "the sound output stopped answering",
    6: "there's no sound driver for that output",
    7: "the computer ran short of memory for the sound",
    8: "the sound output can't do that",
    11: "the sound output was given something it doesn't understand",
    32: "the sound output can't play this kind of sound (try 44.1 kHz)",
    33: "the sound is still playing",
    34: "the sound output was handed sound it wasn't ready for",
}


def _winmm():
    """winmm.dll with every function's argument types set (Windows only)."""
    dll = ctypes.WinDLL("winmm")                     # noqa: only reached on Windows
    P = ctypes.POINTER
    sig = {
        "waveOutGetNumDevs": ([], UINT),
        "waveOutGetDevCapsW": ([UINT_PTR, P(WAVEOUTCAPSW), UINT], MMRESULT),
        "waveOutOpen": ([P(HWAVEOUT), UINT, P(WAVEFORMATEX), DWORD_PTR, DWORD_PTR, DWORD], MMRESULT),
        "waveOutPrepareHeader": ([HWAVEOUT, P(WAVEHDR), UINT], MMRESULT),
        "waveOutUnprepareHeader": ([HWAVEOUT, P(WAVEHDR), UINT], MMRESULT),
        "waveOutWrite": ([HWAVEOUT, P(WAVEHDR), UINT], MMRESULT),
        "waveOutGetPosition": ([HWAVEOUT, P(MMTIME), UINT], MMRESULT),
        "waveOutSetVolume": ([HWAVEOUT, DWORD], MMRESULT),
        "waveOutPause": ([HWAVEOUT], MMRESULT),
        "waveOutRestart": ([HWAVEOUT], MMRESULT),
        "waveOutReset": ([HWAVEOUT], MMRESULT),
        "waveOutClose": ([HWAVEOUT], MMRESULT),
        "waveOutGetErrorTextW": ([MMRESULT, ctypes.c_void_p, UINT], MMRESULT),
    }
    for name, (args, res) in sig.items():
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = args, res
    return dll


def mm_text(code: int, what: str, dll=None) -> str:
    """A plain message for an MMRESULT: what we were doing, and why it failed."""
    why = MM_ERRORS.get(code)
    if why is None and dll is not None:
        try:
            buf = ctypes.create_unicode_buffer(256)
            if dll.waveOutGetErrorTextW(code, ctypes.cast(buf, ctypes.c_void_p), 256) == 0 and buf.value:
                why = buf.value.strip().rstrip(".")
        except Exception:                            # noqa: BLE001 - the message is a nicety
            why = None
    return f"Couldn't {what}: {why or 'the sound output said no'} (code {code})"


_HELD: list = []        # buffers a driver never gave back: kept (never freed under it) for the app's life


class _Slot:
    """One buffer handed to waveOut: the header and the bytes it points at, kept alive
    (and prepared) until the sound card is done with them."""

    def __init__(self):
        self.hdr = WAVEHDR()
        self.buf = None
        self.queued = False


class WaveOutPlayer(Player):
    """Windows: plays through winmm's waveOut, ~100 ms buffers a few ahead, and reads
    the sound card's own sample count (waveOutGetPosition) for the lights. Every
    MMRESULT is checked; a feeder thread keeps the buffers full and never blocks
    (it polls each buffer's done flag); stop() resets, unprepares and closes."""
    kind = "windows"
    precise = True
    BUF_S = 0.1
    NBUF = 5

    def __init__(self, dll=None):
        super().__init__()
        self.mm = dll if dll is not None else _winmm()
        self.lock = threading.RLock()
        self.h = None
        self.wav: Wav | None = None
        self.file = None
        self.slots: list[_Slot] = []
        self.thread: threading.Thread | None = None
        self.halt = threading.Event()
        self.base = 0                    # the frame the device's position 0 is
        self.written = 0                 # frames handed to the device
        self.eof = False
        self.finished = False
        self.err: str | None = None
        self.paused = False
        self.volume = 1.0
        self.soft = False                # waveOutSetVolume not supported: scale the samples
        self.last_pos = 0.0
        self._checked = float("-inf")
        self.check()

    CHECK_S = 5.0

    def check(self, force: bool = False):
        """Count the sound outputs again (at most every CHECK_S): an output plugged in, or
        Windows' sound ready, after the app started clears "No sound output found"."""
        now = time.monotonic()
        if not force and now - self._checked < self.CHECK_S:
            return
        self._checked = now
        try:
            n = int(self.mm.waveOutGetNumDevs())
        except OSError:
            n = 0
        with self.lock:
            if n > 0:
                if self.error == NO_OUTPUT:
                    self.ok, self.error = True, ""
            elif self.h is None:                       # (one playing now says otherwise)
                self.ok, self.error = False, NO_OUTPUT

    def devices(self) -> list:
        """[(waveOut device ID, name)] for every output, each name different: Windows
        shortens names to 31 letters, so two outputs can look alike; the second gets " (2)"."""
        out: list = []
        seen: dict = {}
        try:
            n = int(self.mm.waveOutGetNumDevs())
            for i in range(min(n, 32)):
                caps = WAVEOUTCAPSW()
                if self.mm.waveOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
                    continue
                name = bytes(caps.szPname).decode("utf-16-le", "replace").split("\x00")[0].strip()
                name = name or f"Sound output {i + 1}"
                seen[name] = seen.get(name, 0) + 1
                if seen[name] > 1:
                    name = f"{name} ({seen[name]})"
                out.append((i, name))
        except OSError:
            return []
        return out

    def outputs(self) -> list:
        return [name for _, name in self.devices()]

    def _device_id(self, device: str) -> int:
        """The waveOut device ID of the output with this name, asked now (IDs move when
        outputs are plugged in or out)."""
        if device and device != "default":
            for i, name in self.devices():
                if name == device:
                    return i
            log.warning("station: sound output %r isn't there; using the default", device)
        return WAVE_MAPPER

    def _check(self, r: int, what: str):
        if r != MMSYSERR_NOERROR:
            raise PlayerError(mm_text(int(r), what, self.mm))

    def start(self, wav, pos=0.0, volume=1.0, device="default"):
        self.stop()
        fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, wav.channels, wav.rate, wav.rate * wav.block, wav.block, 16, 0)
        h = HWAVEOUT()
        r = self.mm.waveOutOpen(ctypes.byref(h), self._device_id(device), ctypes.byref(fmt), 0, 0, CALLBACK_NULL)
        self._check(r, "open the sound output")
        with self.lock:
            self.ok, self.error = True, ""                # it opened: there is a sound output
        try:
            f, fr = wav.open_at(pos)
        except OSError as e:
            self.mm.waveOutClose(h)
            raise PlayerError(f"Couldn't read the song's sound ({e.strerror or e})") from None
        with self.lock:
            self.h, self.wav, self.file = h, wav, f
            self.base = self.written = fr
            self.eof = self.finished = self.paused = False
            self.err = None
            self.last_pos = fr / wav.rate
            self.slots = [_Slot() for _ in range(self.NBUF)]
            self.soft = False
            self.set_volume(volume)
            self.halt = threading.Event()
            self._fill()                                # the first buffers before the thread starts
            if self.err:
                msg = self.err
                self._close()
                raise PlayerError(msg)
        self.thread = threading.Thread(target=self._feed, args=(self.halt,), name="station-waveout", daemon=True)
        self.thread.start()

    def _fill(self):
        """Take back the buffers the card has played and hand it new ones (lock held)."""
        wav = self.wav
        for s in self.slots:
            if s.queued and s.hdr.dwFlags & WHDR_DONE:
                r = self.mm.waveOutUnprepareHeader(self.h, ctypes.byref(s.hdr), ctypes.sizeof(WAVEHDR))
                if r == WAVERR_STILLPLAYING:
                    continue
                s.queued, s.buf = False, None
                if r != MMSYSERR_NOERROR:
                    self.err = mm_text(int(r), "hand the sound card the next piece", self.mm)
                    return
        if self.eof:
            if not any(s.queued for s in self.slots):
                self.finished = True
            return
        nbytes = max(wav.block, int(self.BUF_S * wav.rate) * wav.block)
        for s in self.slots:
            if s.queued:
                continue
            try:
                data = self.file.read(nbytes)
            except OSError as e:
                self.err = f"Couldn't read the song's sound ({e.strerror or e})"
                return
            data = data[:len(data) - len(data) % wav.block]
            if not data:
                self.eof = True
                if not any(x.queued for x in self.slots):
                    self.finished = True
                return
            if self.soft:
                data = scale(data, self.volume)
            s.buf = ctypes.create_string_buffer(data, len(data))
            s.hdr = WAVEHDR()
            s.hdr.lpData = ctypes.addressof(s.buf)
            s.hdr.dwBufferLength = len(data)
            r = self.mm.waveOutPrepareHeader(self.h, ctypes.byref(s.hdr), ctypes.sizeof(WAVEHDR))
            if r != MMSYSERR_NOERROR:
                s.buf = None
                self.err = mm_text(int(r), "get the next piece of sound ready", self.mm)
                return
            r = self.mm.waveOutWrite(self.h, ctypes.byref(s.hdr), ctypes.sizeof(WAVEHDR))
            if r != MMSYSERR_NOERROR:
                self.mm.waveOutUnprepareHeader(self.h, ctypes.byref(s.hdr), ctypes.sizeof(WAVEHDR))
                s.buf = None
                self.err = mm_text(int(r), "hand the sound card the next piece", self.mm)
                return
            s.queued = True
            self.written += len(data) // wav.block

    def _feed(self, halt: threading.Event):
        while not halt.wait(0.02):
            with self.lock:
                if self.h is None or halt.is_set():
                    return
                try:
                    self._fill()
                except Exception as e:                 # noqa: BLE001 - never leave the sound half-open silently
                    self.err = f"The sound stopped ({type(e).__name__})"
                if self.err or self.finished:
                    return

    def _close(self):
        """Stop the sound card, take every buffer back, close (lock held). Never waits
        more than about a second, whatever the driver does."""
        h = self.h
        if h is None:
            return
        self.h = None
        try:
            r = self.mm.waveOutReset(h)                # marks every buffer done
            if r != MMSYSERR_NOERROR:
                log.warning("station: %s", mm_text(int(r), "stop the sound", self.mm))
            until = time.monotonic() + 1.0
            for s in self.slots:
                if not s.queued:
                    continue
                while True:
                    r = self.mm.waveOutUnprepareHeader(h, ctypes.byref(s.hdr), ctypes.sizeof(WAVEHDR))
                    if r != WAVERR_STILLPLAYING or time.monotonic() > until:
                        break
                    time.sleep(0.01)
                if r == MMSYSERR_NOERROR:
                    s.queued, s.buf = False, None
                else:
                    log.warning("station: %s", mm_text(int(r), "take back a piece of sound", self.mm))
            r = self.mm.waveOutClose(h)
            if r != MMSYSERR_NOERROR:
                log.warning("station: %s", mm_text(int(r), "close the sound output", self.mm))
        finally:
            held = [s for s in self.slots if s.queued]
            if held:
                _HELD.extend(held)                     # the driver may still read them: never free them
            self.slots = []
            if self.file is not None:
                try:
                    self.file.close()
                except OSError:
                    pass
                self.file = None

    def stop(self):
        self.halt.set()
        t = self.thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=2.0)
        self.thread = None
        with self.lock:
            if self.h is not None:
                self.last_pos = self._position()
            self._close()
            self.wav = None

    def pause(self):
        with self.lock:
            if self.h is None or self.paused:
                return
            self._check(self.mm.waveOutPause(self.h), "pause the sound")
            self.paused = True

    def resume(self):
        with self.lock:
            if self.h is None or not self.paused:
                return
            self._check(self.mm.waveOutRestart(self.h), "start the sound again")
            self.paused = False

    def _position(self) -> float:
        wav = self.wav
        if self.h is None or wav is None:
            return self.last_pos
        t = MMTIME()
        t.wType = TIME_SAMPLES
        r = self.mm.waveOutGetPosition(self.h, ctypes.byref(t), ctypes.sizeof(MMTIME))
        if r != MMSYSERR_NOERROR:
            return self.last_pos
        if t.wType == TIME_SAMPLES:
            fr = t.u.sample
        elif t.wType == TIME_BYTES:
            fr = t.u.cb // wav.block
        elif t.wType == TIME_MS:
            fr = t.u.ms * wav.rate // 1000
        else:
            return self.last_pos
        fr = min(self.base + fr, self.written)
        self.last_pos = fr / wav.rate
        return self.last_pos

    def position(self) -> float:
        with self.lock:
            return self._position()

    def done(self) -> bool:
        with self.lock:
            return self.finished

    def failed(self) -> str | None:
        with self.lock:
            return self.err

    def set_volume(self, v):
        with self.lock:
            self.volume = max(0.0, min(1.0, float(v)))
            if self.h is None or self.soft:
                return
            lvl = int(round(self.volume * 0xFFFF))
            r = self.mm.waveOutSetVolume(self.h, lvl | (lvl << 16))
            if r != MMSYSERR_NOERROR:
                self.soft = True                     # scale the samples instead (from the next buffer)
                if r != MMSYSERR_NOTSUPPORTED:
                    log.info("station: %s; setting the volume in the sound itself", mm_text(int(r), "set the volume"))


# ---------------------------------------------------------------- Linux: aplay / paplay
class PipePlayer(Player):
    """Linux: the sound piped to ``aplay`` (ALSA) or ``paplay`` (PulseAudio / PipeWire),
    written in step with the clock a little ahead (LEAD). The position is the time since
    the sound started, minus a start-up estimate (STARTUP), never past what was written.
    Pausing stops the program; carrying on starts it again where it paused."""
    kind = "linux"
    LEAD = 0.4
    CHUNK = 0.05
    STARTUP = 0.05

    def __init__(self, program: str, clock=time.monotonic):
        super().__init__()
        self.program = program
        self.clock = clock
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.wav: Wav | None = None
        self.thread: threading.Thread | None = None
        self.halt = threading.Event()
        self.base = 0.0                  # song position at t0
        self.t0: float | None = None     # clock at the first sample (None: paused / stopped)
        self.paused_at = 0.0
        self.written = 0.0               # s of the song handed over (from 0)
        self.eof = False
        self.err: str | None = None
        self.volume = 1.0
        self.device = "default"

    def outputs(self) -> list:
        if os.path.basename(self.program) != "aplay":
            return []
        try:
            r = subprocess.run([self.program, "-L"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return []
        return [ln.strip() for ln in r.stdout.splitlines()
                if ln and not ln[0].isspace() and ln.startswith(("plughw:", "sysdefault:"))][:32]

    def _cmd(self, wav: Wav) -> list:
        if os.path.basename(self.program) == "aplay":
            cmd = [self.program, "-q", "-t", "raw", "-f", "S16_LE", "-c", str(wav.channels), "-r", str(wav.rate),
                   "--buffer-time=200000"]
            if self.device and self.device != "default":
                cmd += ["-D", self.device]
            return cmd + ["-"]
        cmd = [self.program, "--raw", "--format=s16le", f"--channels={wav.channels}", f"--rate={wav.rate}"]
        if self.device and self.device != "default":
            cmd.append(f"--device={self.device}")
        return cmd

    def start(self, wav, pos=0.0, volume=1.0, device="default"):
        self.stop()
        self.wav, self.volume, self.device = wav, volume, device
        self._spawn(max(0.0, min(wav.duration, pos)))

    def _spawn(self, pos: float):
        wav = self.wav
        try:
            f, fr = wav.open_at(pos)
        except OSError as e:
            raise PlayerError(f"Couldn't read the song's sound ({e.strerror or e})") from None
        try:
            errf = tempfile.TemporaryFile()           # (a pipe could fill up and stall the program)
            proc = subprocess.Popen(self._cmd(wav), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errf)
            proc.errf = errf
        except OSError as e:
            f.close()
            raise PlayerError(f"Couldn't start the sound program {os.path.basename(self.program)} "
                              f"({e.strerror or e})") from None
        with self.lock:
            self.proc, self.err, self.eof = proc, None, False
            self.base = self.written = fr / wav.rate
            self.t0 = self.clock() + self.STARTUP
            self.halt = threading.Event()
        self.thread = threading.Thread(target=self._feed, args=(proc, f, self.halt), name="station-pipe", daemon=True)
        self.thread.start()

    def _feed(self, proc, f, halt):
        wav = self.wav
        n = max(wav.block, int(self.CHUNK * wav.rate) * wav.block)
        try:
            while not halt.is_set():
                with self.lock:
                    ahead = self.written - self._pos()
                if ahead >= self.LEAD:
                    halt.wait(self.CHUNK / 2)
                    continue
                data = f.read(n)
                data = data[:len(data) - len(data) % wav.block]
                if not data:
                    with self.lock:
                        self.eof = True
                    break
                proc.stdin.write(scale(data, self.volume))
                proc.stdin.flush()
                with self.lock:
                    self.written += len(data) / wav.block / wav.rate
            if not halt.is_set():
                proc.stdin.close()
        except (OSError, ValueError):
            if not halt.is_set():
                with self.lock:
                    self.err = self._why(proc)
        finally:
            f.close()

    def _why(self, proc) -> str:
        tail = ""
        try:
            errf = getattr(proc, "errf", None)
            if proc.poll() is not None and errf is not None:
                errf.seek(0)
                tail = errf.read()[-400:].decode("utf-8", "replace").strip().splitlines()[-1:]
                tail = tail[0] if tail else ""
        except (OSError, ValueError):
            tail = ""
        name = os.path.basename(self.program)
        return f"The sound stopped ({name}{': ' + tail if tail else ' quit'})"

    def _kill(self):
        self.halt.set()
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.kill()
            except OSError:
                pass
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                log.warning("station: the sound program didn't stop")
            for s in (p.stdin, getattr(p, "errf", None)):
                try:
                    s and s.close()
                except OSError:
                    pass
        t = self.thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=2.0)
        self.thread = None

    def _pos(self) -> float:
        if self.wav is None:
            return 0.0
        if self.t0 is None:
            return self.paused_at
        return max(self.base, min(self.written, self.base + self.clock() - self.t0, self.wav.duration))

    def position(self) -> float:
        with self.lock:
            return self._pos()

    def pause(self):
        with self.lock:
            if self.t0 is None or self.wav is None:
                return
            self.paused_at = self._pos()
            self.t0 = None
        self._kill()

    def resume(self):
        if self.wav is None or self.proc is not None:
            return
        self._spawn(self.paused_at)

    def stop(self):
        self._kill()
        with self.lock:
            self.wav, self.t0, self.paused_at = None, None, 0.0

    def done(self) -> bool:
        with self.lock:
            return self.wav is not None and self.eof and self.t0 is not None and self._pos() >= self.written - 1e-6

    def failed(self) -> str | None:
        with self.lock:
            if self.err:
                return self.err
            p = self.proc
        if p is not None and self.t0 is not None and p.poll() not in (None, 0):
            return self._why(p)
        return None

    def set_volume(self, v):
        self.volume = max(0.0, min(1.0, float(v)))      # from the next piece written (~0.4 s)


# ---------------------------------------------------------------- macOS: afplay
class AfplayPlayer(Player):
    """macOS: ``afplay`` plays each song; the position is the wall clock since it started
    (less exact than Windows: the station's "Lights early / late" evens it out). Pause
    and carry on stop and continue the program; starting part-way plays a copy of the
    rest of the song. A volume change reaches the next song."""
    kind = "mac"
    STARTUP = 0.08

    def __init__(self, program: str = "afplay", clock=time.monotonic):
        super().__init__()
        self.program = program
        self.clock = clock
        self.proc = None
        self.wav: Wav | None = None
        self.base = 0.0
        self.t0: float | None = None
        self.paused_at = 0.0
        self.tmp: str | None = None
        self.volume = 1.0

    def start(self, wav, pos=0.0, volume=1.0, device="default"):
        self.stop()
        pos = max(0.0, min(wav.duration, pos))
        path = str(wav.path)
        if pos > 0.05:
            path = self.tmp = self._rest(wav, pos)
        self.volume = volume
        try:
            self.proc = subprocess.Popen([self.program, "-v", f"{max(0.0, min(1.0, volume)):.3f}", path],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise PlayerError(f"Couldn't start afplay ({e.strerror or e})") from None
        self.wav, self.base, self.t0 = wav, pos, self.clock() + self.STARTUP

    @staticmethod
    def _rest(wav: Wav, pos: float) -> str:
        """A WAV of the song from pos on (afplay can't start part-way)."""
        f, fr = wav.open_at(pos)
        n = (wav.frames - fr) * wav.block
        fd, name = tempfile.mkstemp(prefix="station-", suffix=".wav")
        try:
            with os.fdopen(fd, "wb") as out, f:
                out.write(b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " + struct.pack(
                    "<IHHIIHH", 16, 1, wav.channels, wav.rate, wav.rate * wav.block, wav.block, 16) + b"data"
                    + struct.pack("<I", n))
                shutil.copyfileobj(f, out, 1 << 20)
        except OSError as e:
            raise PlayerError(f"Couldn't read the song's sound ({e.strerror or e})") from None
        return name

    def pause(self):
        if self.proc is not None and self.t0 is not None:
            self.paused_at = self.position()
            self.t0 = None
            try:
                self.proc.send_signal(signal.SIGSTOP)
            except (OSError, AttributeError):
                pass

    def resume(self):
        if self.proc is not None and self.t0 is None and self.wav is not None:
            try:
                self.proc.send_signal(signal.SIGCONT)
            except (OSError, AttributeError):
                pass
            self.base, self.t0 = self.paused_at, self.clock()

    def stop(self):
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.kill()
                p.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if self.tmp:
            try:
                os.unlink(self.tmp)
            except OSError:
                pass
            self.tmp = None
        self.wav, self.t0 = None, None

    def position(self) -> float:
        if self.wav is None:
            return 0.0
        if self.t0 is None:
            return self.paused_at
        return max(self.base, min(self.wav.duration, self.base + self.clock() - self.t0))

    def done(self) -> bool:
        return self.proc is not None and self.proc.poll() == 0

    def failed(self) -> str | None:
        p = self.proc
        if p is not None and p.poll() not in (None, 0):
            return "The sound stopped (afplay quit)"
        return None

    def set_volume(self, v):
        self.volume = max(0.0, min(1.0, float(v)))


def make_player() -> Player:
    """The best player this computer has (NullPlayer, with a plain message, if none)."""
    force = os.environ.get("GOVEE_STATION_PLAYER", "").strip().lower()
    if force == "null":
        return NullPlayer()
    if sys.platform == "win32":
        try:
            return WaveOutPlayer()
        except (OSError, AttributeError) as e:
            log.warning("station: the Windows sound output can't be used: %s", e)
            return NullPlayer(message=f"{NO_OUTPUT} (Windows sound didn't start)")
    if sys.platform == "darwin":
        p = shutil.which("afplay")
        return AfplayPlayer(p) if p else NullPlayer()
    for prog in ("aplay", "paplay"):
        p = shutil.which(prog)
        if p:
            return PipePlayer(p)
    return NullPlayer(message=f"{NO_OUTPUT} (install alsa-utils for aplay)")


# --------------------------------------------------------------------------- times
def clock_text(dt: datetime) -> str:
    """4:52 pm (no leading zero, on every computer)."""
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d} {'am' if dt.hour < 12 else 'pm'}"


def mmss(s: float) -> str:
    s = max(0, int(s))
    return f"{s // 60}:{s % 60:02d}"


def _at(d: date, hm: str) -> datetime:
    h, m = hm.split(":")
    return datetime.combine(d, dtime(int(h), int(m))).astimezone()


def window_on(d: date, sch: dict, where) -> tuple[datetime, datetime] | None:
    """(start, end) of the station's on-air time that starts on date d, or None (not that
    day, or off). From sunset: the sunset at the house (5 pm without a location) until
    the end time (after midnight if it is earlier than noon); between times: start to
    end (past midnight if end is earlier)."""
    mode = sch.get("mode", "off")
    if mode == "off" or d.weekday() not in (sch.get("days") or []):
        return None
    end_hm = sch.get("end", "22:00")
    if mode == "sunset":
        start = None
        if where is not None:
            start = sched.sun_times(d, *where)[1]
        start = start.astimezone() if start is not None else _at(d, "17:00")
        start = start.replace(second=0, microsecond=0)
        end = _at(d, end_hm)
        if end <= start:
            if int(end_hm.split(":")[0]) >= 12:
                return None                       # the end time is before sunset that day
            end = _at(d + timedelta(days=1), end_hm)
    else:
        start = _at(d, sch.get("start", "17:00"))
        end = _at(d, end_hm)
        if end <= start:
            end = _at(d + timedelta(days=1), end_hm)
    return start, end


def window_now(now: datetime, sch: dict, where):
    """(current window or None, next window start or None)."""
    today = now.date()
    for d in (today - timedelta(days=1), today):
        w = window_on(d, sch, where)
        if w and w[0] <= now < w[1]:
            return w, None
    for k in range(0, 8):
        w = window_on(today + timedelta(days=k), sch, where)
        if w and w[0] > now:
            return None, w
    return None, None


# --------------------------------------------------------------------------- the station
class Station:
    """The playlist, when it is on air, and the player (thread-safe; tick() does the work,
    from the station's own thread or from a test with a fake clock).

    hooks (called outside the station's lock): on_air(look) when it goes on air (the
    house shows the station's look), hand_back() when it goes off air (the house goes
    back to what the normal schedule says), song(songmap) when a song starts."""

    def __init__(self, songs, audio, player: Player | None = None, save=None, clock=time.monotonic,
                 local_now=None, wall=None, location=lambda: None, hooks=None, rng=None, settings=None,
                 look_exists=lambda pid: True):
        self.songs = songs
        self.audio = audio                  # a callable -> the AudioState to feed
        self.player = player if player is not None else NullPlayer(clock)
        self._save = save or (lambda d: None)
        self.clock = clock
        self.local_now = local_now or (lambda: datetime.now().astimezone())
        self.wall = wall or time.time
        self.location = location
        self.hooks = hooks or {}
        self.rng = rng or random.Random()
        self.look_exists = look_exists
        self.lock = threading.RLock()
        self.cfg = settings_of(settings)
        self.on_air = False
        self.by_window = False
        self.phase = "off"                  # off | playing | paused | gap
        self.order: list[str] = []
        self.idx = 0
        self.cur: dict | None = None        # {"id", "name", "duration"}
        self.song = None                    # its SongMap
        self.wav: Wav | None = None
        self.held = False                   # the player holds the paused song (else start it again)
        self.pause_pos = 0.0
        self.gap_until = 0.0
        self.ending = False
        self.fade: tuple[float, float] | None = None
        self.retried = False
        self.message: str | None = None     # why it paused / stopped (plain words)
        self.warning: str | None = None     # a song skipped, a setting that couldn't be followed
        # the on-air time already dealt with (played, stopped by hand, or finished): kept in
        # the saved settings while the station is off, so a restart doesn't start it again
        self.done_window: str | None = settings.get("done_window") if isinstance(settings, dict) and \
            isinstance(settings.get("done_window"), str) else None
        self.end_by: float | None = None    # after the on-air time: off air by then, whatever the player says
        self.hand_end: float | None = None  # started by hand outside the on-air time: ends then
        self._moved: tuple | None = None    # (the position, when it last moved, when last looked)
        self.win: tuple | None = None       # (start, end) on air now
        self.win_end: datetime | None = None   # the end of the last on-air time seen
        self.next_win: tuple | None = None
        self._win_at = float("-inf")
        self._fed = False
        self._stop = threading.Event()
        self._outputs: tuple[float, list] = (float("-inf"), [])
        self._rows: tuple[float, dict] = (float("-inf"), {})
        self._apply_offset()

    # ------------------------------------------------------------ settings
    def settings(self) -> dict:
        with self.lock:
            return settings_of(self.cfg)

    def outputs(self) -> list:
        """The computer's sound outputs (asked at most once a minute: it can be slow)."""
        t, names = self._outputs
        if self.clock() - t > 60:
            try:
                names = list(self.player.outputs())
            except Exception:                    # noqa: BLE001 - a list is a nicety
                names = []
            self._outputs = (self.clock(), names)
        return names

    def update(self, b: dict) -> dict:
        """POST /api/station: change some settings (checked, saved); returns the view."""
        outs = self.outputs() if isinstance(b, dict) and "output" in b else None
        events = []
        with self.lock:
            new = validate(b, self.cfg, self.songs.exists, self.look_exists, outs)
            old, self.cfg = self.cfg, new
            self._persist()
            self._apply_offset()
            if new["volume"] != old["volume"] and self.phase in ("playing", "paused") and not self.fade:
                try:
                    self.player.set_volume(new["volume"])
                except PlayerError as e:
                    self.warning = str(e)
            self._rows = (float("-inf"), {})
            if new["playlist"] != old["playlist"] or new["shuffle"] != old["shuffle"]:
                self._reorder()
            if new["schedule"] != old["schedule"]:
                self._win_at = float("-inf")       # look at the on-air time again now
                if new["schedule"].get("mode") == "off":
                    self.by_window = False         # playing now carries on until stopped
            if new["output"] != old["output"] and self.phase == "playing":
                self._restart_here(events)
            if new["look"] != old["look"] and self.on_air:
                events.append(("on_air", new["look"]))
        self._run(events)
        return self.view()

    def _persist(self):
        """Save the settings (and the on-air time already dealt with, while off air)."""
        d = settings_of(self.cfg)
        if not self.on_air and self.done_window:
            d["done_window"] = self.done_window
        self._save(d)

    def _apply_offset(self):
        try:
            from .audio import OFFSET_MS
            self.audio().offsets["station"] = (OFFSET_MS + float(self.cfg["offset_ms"])) / 1000.0
        except Exception:                         # noqa: BLE001 - no engine yet
            pass

    # ------------------------------------------------------------ the playlist
    def _new_order(self, avoid_first: str | None = None) -> list:
        ids = list(self.cfg["playlist"])
        if self.cfg["shuffle"] and len(ids) > 1:
            self.rng.shuffle(ids)
            if avoid_first is not None and ids[0] == avoid_first:
                ids[0], ids[-1] = ids[-1], ids[0]
        return ids

    def _reorder(self):
        """The playlist changed while it plays: the song playing carries on, the next one
        follows the new list."""
        if not self.on_air:
            self.order, self.idx = [], 0
            return
        cur = self.cur["id"] if self.cur and self.phase in ("playing", "paused") else None
        pl = list(self.cfg["playlist"])
        if self.cfg["shuffle"]:
            rest = [s for s in pl if s != cur]
            self.rng.shuffle(rest)
            self.order = ([cur] if cur else []) + rest
            self.idx = 0 if cur else -1
            if not cur and self.phase == "gap":
                self.idx = 0
            return
        if cur in pl:
            self.order, self.idx = pl, pl.index(cur)
        elif self.phase == "gap":
            self.order, self.idx = pl, min(self.idx, len(pl))      # the song at that place plays next
        else:
            self.order, self.idx = pl, min(self.idx, len(pl)) - 1

    def _upcoming(self) -> str | None:
        """The id of the song after the one playing (in a gap: the one about to play)."""
        if not self.on_air or not self.order:
            return self.cfg["playlist"][0] if self.cfg["playlist"] and not self.on_air else None
        if self.ending:
            return None
        k = self.idx if self.phase == "gap" else self.idx + 1
        if 0 <= k < len(self.order):
            return self.order[k]
        if self.cfg["loop"] and not self.cfg["shuffle"] and self.order:
            return self.order[0]
        return None

    # ------------------------------------------------------------ commands
    def command(self, b) -> dict:
        """POST /api/station/cmd: {cmd: play | pause | stop | next | prev | play_id, id?}."""
        if not isinstance(b, dict):
            _bad("a command must be an object")
        cmd = b.get("cmd")
        events = []
        with self.lock:
            now = self.clock()
            if cmd == "play":
                if self.phase == "paused":
                    self._resume(now, events)
                elif not self.on_air:
                    self._go_on_air(now, events, by_window=self.win is not None)
                elif self.phase == "gap":
                    self.gap_until = now
                    self._play_tick(now, events)
            elif cmd == "pause":
                if self.phase == "playing":
                    self._pause()
            elif cmd == "stop":
                if self.on_air:
                    self._off_air(events, None)
            elif cmd == "next":
                if self.on_air:
                    self._skip(now, events, +1)
                else:
                    self._go_on_air(now, events, by_window=self.win is not None)
            elif cmd == "prev":
                if self.on_air:
                    if self.phase in ("playing", "paused") and self._pos() > PREV_RESTART_S:
                        self._start_at(self.idx, now, events)
                    else:
                        self._skip(now, events, -1)
            elif cmd == "play_id":
                sid = b.get("id")
                if not isinstance(sid, str) or sid not in self.cfg["playlist"]:
                    _bad("add that song to the playlist first")
                if not self.on_air:
                    self._on_air(now, events, by_window=self.win is not None)
                if sid not in self.order:
                    self.order = self._new_order()
                self._stop_song()
                self._start_at(self.order.index(sid), now, events)
            else:
                _bad("unknown command: use play, pause, stop, next, prev or play_id")
            self._feed(now)
        self._run(events)
        return self.view()

    def _pos(self) -> float:
        if self.phase == "paused":
            return self.pause_pos
        try:
            return float(self.player.position())
        except Exception:                          # noqa: BLE001
            return 0.0

    def _go_on_air(self, now, events, by_window: bool):
        if not self.cfg["playlist"]:
            self.message = "The playlist is empty: add some songs first."
            return
        self.warning = None
        self._on_air(now, events, by_window)
        self._start_at(0, now, events)

    def _on_air(self, now, events, by_window: bool):
        was_done = self.done_window
        self.on_air, self.by_window = True, by_window
        self.ending, self.fade, self.message, self.end_by = False, None, None, None
        self.hand_end = None if by_window else now + HAND_MAX_S
        if by_window and self.win is not None:
            self.done_window = self.win[0].isoformat()
        if was_done:
            self._persist()                       # on air: a restart now carries on
        self.order = self._new_order()
        events.append(("on_air", self.cfg["look"]))
        log.info("station: on air (%s)", "on its schedule" if by_window else "started by hand")

    def _off_air(self, events, message: str | None):
        self._stop_song()
        was = self.on_air
        self.on_air, self.by_window, self.ending, self.fade = False, False, False, None
        self.end_by = self.hand_end = None
        self.phase, self.cur, self.song, self.wav = "off", None, None, None
        self.order, self.idx = [], 0
        self.message = message
        if self.win is not None:
            self.done_window = self.win[0].isoformat()    # stopped or finished in the on-air time: not again tonight
        if was:
            log.info("station: off air%s", f" ({message})" if message else "")
            events.append(("hand_back", None))
            if self.done_window:
                self._persist()

    def _stop_song(self):
        try:
            self.player.stop()
        except Exception as e:                    # noqa: BLE001 - stopping never fails the station
            log.warning("station: stopping the sound: %s", e)
        self.held = False
        if self.fade is not None:
            self.fade = None
            try:
                self.player.set_volume(self.cfg["volume"])
            except Exception:                     # noqa: BLE001
                pass

    def _pause(self):
        self.pause_pos = self._pos()
        try:
            self.player.pause()
            self.held = True
        except PlayerError as e:
            self.message = str(e)
            self._stop_song()
        self.phase = "paused"

    def _resume(self, now, events):
        self.message = None
        if self.held:
            try:
                self.player.resume()
                self.phase, self._moved = "playing", None
                return
            except PlayerError as e:
                log.warning("station: %s", e)
        self.retried = False
        self._start_at(self.idx, now, events, pos=self.pause_pos)

    def _skip(self, now, events, step: int):
        self._stop_song()
        k = self.idx + step if self.phase != "gap" or step < 0 else self.idx
        if k >= len(self.order):
            if not self.cfg["loop"]:
                return self._off_air(events, "The playlist has finished.")
            self.order = self._new_order(avoid_first=self.order[-1] if self.order else None)
            k = 0
        elif k < 0:
            k = len(self.order) - 1 if self.cfg["loop"] else 0
        self._start_at(k, now, events)

    def _start_at(self, k: int, now, events, pos: float = 0.0):
        """Play the song at order[k] (pos s in), skipping songs whose map or sound is
        missing; off air when none can play."""
        self._stop_song()
        tried = 0
        while self.order and tried < len(self.order):
            if k >= len(self.order):
                if not self.cfg["loop"]:
                    return self._off_air(events, "The playlist has finished.")
                self.order = self._new_order(avoid_first=self.order[-1])
                k = 0
            sid = self.order[k]
            try:
                song = self.songs.get(sid)
                wav = Wav(self.songs.audio_path(sid))
            except ValueError as e:
                name = self.songs.name(sid)
                log.warning("station: skipping %s: %s", name, e)
                self.warning = f"Skipped {name}: its sound isn't on this computer (tap “Add the audio”)."
                k, tried, pos = k + 1, tried + 1, 0.0
                continue
            self.idx, self.song, self.wav = k, song, wav
            self.cur = {"id": sid, "name": song.name, "duration": round(wav.duration, 3)}
            try:
                self.player.start(wav, pos, self._volume(), self.cfg["output"])
            except PlayerError as e:
                self.phase = "playing"
                self._player_error(str(e), now, events, pos)
                if self.phase == "playing":
                    events.append(("song", song))
                return
            self.phase, self.held, self._moved = "playing", False, None
            if pos == 0.0:
                self.retried = False
            events.append(("song", song))
            log.info("station: playing %s", song.name)
            return
        self._off_air(events, "None of the playlist's songs have their sound on this computer: "
                              "tap “Add the audio” next to each.")

    def _restart_here(self, events):
        pos = self._pos()
        self._start_at(self.idx, self.clock(), events, pos=pos)

    def _volume(self) -> float:
        return self.cfg["volume"]

    def _player_error(self, msg: str, now, events, pos: float | None = None):
        """The sound failed: try once more from where it was, then pause with the reason."""
        pos = self._pos() if pos is None else pos
        log.warning("station: %s", msg)
        if not self.retried:
            self.retried = True
            try:
                self.player.stop()
            except Exception:                     # noqa: BLE001
                pass
            try:
                self.player.start(self.wav, pos, self._volume(), self.cfg["output"])
                self.phase, self.held, self._moved = "playing", False, None
                return
            except PlayerError as e:
                msg = str(e)
                log.warning("station: trying again: %s", msg)
        self._stop_song()
        self.phase, self.pause_pos = "paused", pos
        self.message = f"The sound stopped: {msg.rstrip('.')}. Tap Play to try again."

    # ------------------------------------------------------------ the work
    def tick(self, now: float | None = None):
        """One step: the on-air time (once a second), the song ending, gaps, fades, the
        lights' position."""
        events = []
        with self.lock:
            now = self.clock() if now is None else now
            if now - self._win_at >= 1.0 or now < self._win_at:
                self._win_at = now
                self._window_tick(now, events)
            if self.on_air and self.ending and self.end_by is not None and now >= self.end_by:
                log.warning("station: the on-air time is over and the sound didn't finish: off air")
                self._off_air(events, None)
            elif self.on_air and not self.by_window and not self.ending and self.hand_end is not None \
                    and now >= self.hand_end:
                log.info("station: started by hand %d hours ago: finishing", HAND_MAX_S // 3600)
                self._begin_end(now, events, over=0.0)
            self._play_tick(now, events)
            self._feed(now)
        self._run(events)

    def _window_tick(self, now, events):
        sch = self.cfg["schedule"]
        if sch.get("mode", "off") == "off":
            self.win = self.next_win = None
            return
        try:
            cur, nxt = window_now(self.local_now(), sch, self.location())
        except (ValueError, OverflowError, TypeError) as e:
            log.warning("station: on-air time: %s", e)
            return
        self.win, self.next_win = cur, nxt
        if cur is not None:
            self.win_end = cur[1]
            key = cur[0].isoformat()
            if not self.on_air:
                if key != self.done_window:
                    self.done_window = key
                    self._go_on_air(now, events, by_window=True)
            elif not self.ending:
                self.by_window, self.hand_end = True, None
                self.done_window = key
        elif self.on_air and self.by_window and not self.ending:
            self._begin_end(now, events)

    def end_soon(self, why: str = ""):
        """End a station started by hand the way the on-air time ends (the song finishes,
        or fades): the normal schedule turned the lights off."""
        events = []
        with self.lock:
            if self.on_air and not self.by_window and not self.ending:
                log.info("station: %s: finishing", why or "ending")
                self._begin_end(self.clock(), events, over=0.0)
            self._feed(self.clock())
        self._run(events)

    def _begin_end(self, now, events, over: float | None = None):
        """The on-air time is over: finish the song playing, or fade out within FADE_S
        when it would run on by more than a song. Off air by end_by whatever the sound
        output says (one that stopped moving never says the song is done)."""
        self.ending = True
        if self.phase != "playing":
            return self._off_air(events, None)
        left = max(0.0, (self.wav.duration if self.wav else 0.0) - self._pos())
        if over is None:
            over = 0.0
            if self.win_end is not None:
                try:
                    over = max(0.0, (self.local_now() - self.win_end).total_seconds())
                except (TypeError, ValueError):
                    over = 0.0
        if over + left > MAX_SONG_S:
            self.fade = (now, self.cfg["volume"])
            self.end_by = now + FADE_S + END_GRACE_S
            log.info("station: on-air time over: fading out")
        else:
            self.end_by = now + left + END_GRACE_S
            log.info("station: on-air time over: finishing this song")

    def _play_tick(self, now, events):
        if self.phase == "playing":
            err = None
            try:
                err = self.player.failed()
            except Exception as e:                # noqa: BLE001
                err = f"The sound stopped ({type(e).__name__})"
            if err:
                return self._player_error(err, now, events)
            if self.fade is not None:
                t0, v0 = self.fade
                f = (now - t0) / FADE_S
                if f >= 1.0:
                    return self._off_air(events, None)
                try:
                    self.player.set_volume(v0 * (1.0 - f))
                except PlayerError:
                    pass
            try:
                finished = self.player.done()
            except Exception:                     # noqa: BLE001
                finished = False
            if finished:
                return self._song_ended(now, events)
            if self._stalled(now):
                return self._player_error("the sound output stopped moving", now, events)
        elif self.phase == "gap" and now >= self.gap_until:
            self._start_at(self.idx, now, events)

    def _stalled(self, now) -> bool:
        """The sound's position hasn't moved for STALL_S while playing (a sound card
        unplugged, a dead output after sleep: the player says neither done nor failed)."""
        pos = self._pos()
        m = self._moved
        if m is None or pos > m[0] + 1e-4 or pos < m[0] - 1e-4 or now - m[2] > 1.0 or now < m[2]:
            self._moved = (pos, now, now)            # moved (or not looked at lately: start counting now)
            return False
        self._moved = (m[0], m[1], now)
        if now - m[1] < STALL_S:
            return False
        if self.wav is not None and pos >= self.wav.duration - 0.05:
            return False                             # at its very end: done() comes next
        self._moved = None
        return True

    def _song_ended(self, now, events):
        self._stop_song()
        if self.ending:
            return self._off_air(events, None)
        k = self.idx + 1
        if k >= len(self.order):
            if not self.cfg["loop"]:
                return self._off_air(events, "The playlist has finished.")
            self.order = self._new_order(avoid_first=self.order[-1] if self.order else None)
            k = 0
        self.idx, self.cur, self.song = k, None, None
        self.retried = False
        if self.cfg["gap_s"] <= 0:
            return self._start_at(k, now, events)
        self.phase, self.gap_until = "gap", now + self.cfg["gap_s"]

    def _feed(self, now):
        """The lights' song clock: the player's own position, straight into AudioState."""
        try:
            a = self.audio()
        except Exception:                         # noqa: BLE001
            return
        if a is None:
            return
        if self.phase == "playing" and self.song is not None:
            a.station_feed(self.song, self._pos(), True, now=self.wall())
            self._fed = True
        elif self.phase == "paused" and self.song is not None:
            a.station_feed(self.song, self.pause_pos, False, now=self.wall())
            self._fed = True
        elif self._fed:
            a.station_stop()
            self._fed = False

    def _run(self, events):
        for kind, arg in events:
            fn = self.hooks.get(kind)
            if fn is None:
                continue
            try:
                fn(arg) if kind != "hand_back" else fn()
            except Exception:                     # noqa: BLE001 - the house's trouble isn't the station's
                log.exception("station: %s failed", kind)

    # ------------------------------------------------------------ the thread
    def run(self):
        last_err = 0.0
        while not self._stop.wait(TICK_S):
            try:
                self.tick()
            except Exception:                     # noqa: BLE001 - never let the station's thread die
                if time.monotonic() - last_err > 30:
                    last_err = time.monotonic()
                    log.exception("station tick failed")

    def shutdown(self):
        self._stop.set()
        with self.lock:
            self._stop_song()

    def forget_song(self, sid: str):
        """A song was deleted (the owner's tap): out of the playlist, and stopped if playing."""
        events = []
        with self.lock:
            self._rows = (float("-inf"), {})
            if self.cur and self.cur["id"] == sid and self.phase in ("playing", "paused"):
                self._skip(self.clock(), events, +1) if len(self.cfg["playlist"]) > 1 else self._off_air(events, None)
            if sid in self.cfg["playlist"]:
                self.cfg = dict(self.cfg, playlist=[s for s in self.cfg["playlist"] if s != sid])
                self._persist()
                self._reorder()
            self._feed(self.clock())
        self._run(events)

    # ------------------------------------------------------------ what the app shows
    def _song_row(self, sid: str | None):
        if not sid:
            return None
        t, rows = self._rows
        if self.clock() - t > 2.0 or self.clock() < t:            # the song list, looked at every 2 s at most
            rows = {m["id"]: m for m in self.songs.list()}
            self._rows = (self.clock(), rows)
        meta = rows.get(sid)
        if meta is None:
            return None
        return {"id": sid, "name": meta["name"], "duration": meta["duration"], "audio": meta.get("audio", False)}

    def brief(self) -> dict:
        """{on_air, now, next} for /api/status and the visitor page."""
        with self.lock:
            now = None
            if self.on_air and self.cur and self.phase in ("playing", "paused"):
                now = {**self.cur, "pos": round(self._pos(), 2), "playing": self.phase == "playing"}
            return {"on_air": self.on_air, "now": now, "next": self._song_row(self._upcoming()),
                    "frequency": self.cfg["frequency"], "set_up": bool(self.cfg["playlist"])}

    def status_line(self) -> str:
        with self.lock:
            p = self.player
            quiet = "" if p.ok else " (no sound)"
            if self.on_air:
                if self.phase in ("playing", "paused") and self.cur:
                    pos = self._pos()
                    where = f"{self.cur['name']}, {mmss(pos)} of {mmss(self.cur['duration'])}"
                    if self.phase == "paused":
                        return self.message or f"Paused: {where}"
                    if self.ending:
                        return f"On air{quiet}: {where} (the last song tonight)"
                    return f"On air{quiet}: {where}"
                if self.phase == "gap":
                    nxt = self._song_row(self._upcoming())
                    return f"On air{quiet}: {nxt['name'] if nxt else 'the next song'} in a moment"
                return f"On air{quiet}"
            if self.message:
                return self.message
            if not p.ok:
                return p.error or NO_OUTPUT
            if not self.cfg["playlist"]:
                return "Off air: add songs to the playlist"
            sch = self.cfg["schedule"]
            if sch.get("mode", "off") == "off":
                return "Off air (tap Play to start)"
            if not sch.get("days"):
                return "Off air: no days are ticked"
            nw = self.next_win
            if nw is None:
                try:
                    _, nw = window_now(self.local_now(), sch, self.location())
                except (ValueError, TypeError):
                    nw = None
            if nw is None:
                return "Off air"
            start = nw[0]
            today = self.local_now().date()
            day = "" if start.date() == today else (" tomorrow" if start.date() == today + timedelta(days=1)
                                                     else f" {DAY_NAMES[start.weekday()]}")
            if sch["mode"] == "sunset":
                return f"Off air until sunset{day} ({clock_text(start)})"
            return f"Off air until{day}{' at' if day else ''} {clock_text(start)}"

    def _hand_until(self) -> str | None:
        """Started by hand: the latest it plays until (the house's clock), else None."""
        if not self.on_air or self.by_window or self.ending or self.hand_end is None:
            return None
        try:
            t = self.local_now() + timedelta(seconds=max(0.0, self.hand_end - self.clock()))
        except (TypeError, ValueError, OverflowError):
            return None
        return t.isoformat(timespec="minutes")

    def view(self) -> dict:
        """GET /api/station."""
        with self.lock:
            out = settings_of(self.cfg)
            b = self.brief()
            win = self.win or self.next_win
            out.update(b)
            out.update({
                "phase": self.phase, "paused": self.phase == "paused", "by_schedule": self.by_window,
                "ending": self.ending,
                "player": self.player.info(), "precise": self.player.precise,
                "status": self.status_line(), "message": self.message, "warning": self.warning,
                "window": {"start": win[0].isoformat(timespec="minutes"), "end": win[1].isoformat(timespec="minutes"),
                           "now": self.win is not None} if win else None,
                "no_location": self.cfg["schedule"].get("mode") == "sunset" and self.location() is None,
                "hand_until": self._hand_until(),
            })
        out["outputs"] = self.outputs()
        return out
